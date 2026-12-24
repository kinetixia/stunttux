"""Reading and changing Debian packages."""
import os
import re
import shutil

from .util import Fail, describe, sh

STATUS_FILE = "/var/lib/dpkg/status"
AUTO_FILE = "/var/lib/apt/extended_states"
APT_ENV = {"DEBIAN_FRONTEND": "noninteractive", "APT_LISTCHANGES_FRONTEND": "none",
           "NEEDRESTART_MODE": "l", "NEEDRESTART_SUSPEND": "1"}
KERNEL = re.compile(r"^(linux-(image|modules|headers|generic|firmware)|grub|shim|initramfs-tools|dracut|"
                    r"nvidia-|xserver-xorg-video|mesa-|dkms)|-dkms$")


def _records(path):
    try:
        with open(path, errors="replace") as src:
            text = src.read()
    except FileNotFoundError:
        return
    for block in text.split("\n\n"):
        fields = {}
        for line in block.splitlines():
            if line[:1] not in (" ", "\t") and ":" in line:
                key, value = line.split(":", 1)
                fields[key] = value.strip()
        if fields:
            yield fields


def installed(status=STATUS_FILE):
    """Installed packages as {"name:arch": version}."""
    return {f"{r['Package']}:{r['Architecture']}": r["Version"] for r in _records(status)
            if r.get("Status", "").endswith(" installed") and "Version" in r}


def present(status=STATUS_FILE):
    """Like installed, but half-installed packages count too, with None as their version."""
    out = {}
    for r in _records(status):
        state = r.get("Status", "").split(" ")[-1]
        if state not in ("not-installed", "config-files", ""):
            out[f"{r['Package']}:{r.get('Architecture', '')}"] = r.get("Version") if state == "installed" else None
    return out


def automatic(known, states=AUTO_FILE):
    """Packages that came only because others needed them, named as in `known`.

    apt files packages for every architecture under the computer's own one, dpkg under "all".
    """
    out = set()
    for r in _records(states):
        if r.get("Auto-Installed") == "1":
            name = f"{r['Package']}:{r.get('Architecture', '')}"
            out.add(name if name in known else f"{r['Package']}:all")
    return out & known.keys()


def newer(a, b):
    return sh(["dpkg", "--compare-versions", a, "gt", b]).returncode == 0


def compare(old, new):
    out = []
    for name in sorted(old.keys() | new.keys()):
        a, b = old.get(name), new.get(name)
        if a == b:
            continue
        action = "install" if a is None else "remove" if b is None else \
            "upgrade" if newer(b, a) else "downgrade"
        out.append({"name": name, "action": action, "from": a, "to": b})
    return out


def deb_name(name, version):
    package, arch = name.split(":")
    return f"{package}_{version.replace(':', '%3a')}_{arch}.deb"


def find_debs(changes, folders):
    """Match every new package to the file it was installed from in the copy."""
    have = {}
    for folder in folders:
        if os.path.isdir(folder):
            for entry in os.listdir(folder):
                if entry.endswith(".deb"):
                    have[entry.lower()] = os.path.join(folder, entry)
    found, missing = {}, []
    for change in changes:
        if change["to"] is None:
            continue
        path = have.get(deb_name(change["name"], change["to"]).lower())
        if path:
            found[change["name"]] = path
        else:
            missing.append(change["name"])
    return found, missing


def repack(name, folder, root="/"):
    """Rebuild a .deb from an installed package, so undo works offline."""
    package, arch = name.split(":")
    info = os.path.join(root, "var/lib/dpkg/info")
    stem = package if os.path.exists(f"{info}/{package}.list") else f"{package}:{arch}"
    if not os.path.exists(f"{info}/{stem}.list"):
        raise Fail("repack_failed", f"No file list for {name}")
    build = os.path.join(folder, "build")
    shutil.rmtree(build, ignore_errors=True)
    os.makedirs(build + "/DEBIAN", 0o755)
    control = sh(["dpkg-query", "--admindir", f"{root}/var/lib/dpkg", "-s", name], check=True).stdout
    keep, skip = [], False
    for line in control.splitlines():
        if line[:1] not in (" ", "\t"):
            skip = line.split(":")[0] in ("Status", "Conffiles", "Config-Version")
        if not skip and line.strip():
            keep.append(line)
    with open(build + "/DEBIAN/control", "w") as out:
        out.write("\n".join(keep) + "\n")
    for script in ("preinst", "postinst", "prerm", "postrm", "config", "templates", "triggers",
                   "shlibs", "symbols", "conffiles"):
        if os.path.exists(f"{info}/{stem}.{script}"):
            shutil.copy2(f"{info}/{stem}.{script}", f"{build}/DEBIAN/{script}")
    with open(f"{info}/{stem}.list") as src:
        paths = [line.rstrip("\n") for line in src]
    parents = {os.path.dirname(p) for p in paths}
    wanted = []
    for path in paths:
        if path in ("", "/."):
            continue
        what = describe_light(os.path.join(root, path.lstrip("/")))
        if what == "link" and path in parents:
            what = "dir"  # /lib is a link to /usr/lib today, but the package ships it as a folder
        if what:
            wanted.append((path, what))
    conffiles = f"{build}/DEBIAN/conffiles"
    if os.path.exists(conffiles):
        there = {p for p, _ in wanted}
        with open(conffiles) as src:
            left = [line for line in src if line.strip() in there]
        with open(conffiles, "w") as out:
            out.writelines(left)
    for path, kind in wanted:
        source, target = os.path.join(root, path.lstrip("/")), build + path
        os.makedirs(os.path.dirname(target), exist_ok=True)
        if kind == "dir":
            os.makedirs(target, exist_ok=True)
            st = os.stat(source)
            os.chown(target, st.st_uid, st.st_gid)
            os.chmod(target, st.st_mode & 0o7777)
        elif not os.path.lexists(target):
            shutil.copy2(source, target, follow_symlinks=False)
            st = os.lstat(source)
            os.lchown(target, st.st_uid, st.st_gid)
            if kind == "file":
                os.chmod(target, st.st_mode & 0o7777)
    version = next(line.split(":", 1)[1].strip() for line in keep if line.startswith("Version:"))
    result = os.path.join(folder, deb_name(name, version))
    sh(["dpkg-deb", "-Znone", "--build", build, result], check=True)
    shutil.rmtree(build)
    return result


def describe_light(path):
    if os.path.islink(path):
        return "link"
    if os.path.isdir(path):
        return "dir"
    return "file" if os.path.isfile(path) else None


def change(install=(), remove=(), purge=()):
    """Install exactly these files and remove exactly these packages in one step."""
    if not install and not remove and not purge:
        return
    argv = ["apt-get", "-y", "-q", "--allow-downgrades", "--allow-remove-essential",
            "--allow-change-held-packages", "--no-install-recommends",
            "-o", "Dpkg::Options::=--force-confold", "-o", "Dpkg::Options::=--force-confdef",
            "-o", "Dpkg::Use-Pty=0", "-o", "DPkg::Lock::Timeout=120",
            "-o", "APT::Get::AutomaticRemove=false",
            "-o", "APT::Sandbox::User=root", "install"]
    argv += list(install) + [f"{name}-" for name in [*remove, *purge]]
    done = sh(argv, env=APT_ENV, timeout=3600)
    if done.returncode == 0 and purge:
        done = sh(["dpkg", "--purge", *purge], env=APT_ENV, timeout=3600)
    if done.returncode:
        tail = "\n".join((done.stdout + done.stderr).strip().splitlines()[-15:])
        raise Fail("packages_failed", tail)


def force(install=(), remove=(), purge=()):
    """After an interruption apt refuses to work, so dpkg puts the exact old state back."""
    flags = ["--force-confold", "--force-confdef", "--force-downgrade", "--force-depends", "--force-remove-reinstreq",
             "--force-hold", "--force-remove-essential", "--force-overwrite"]
    out = ""
    for argv in (["-i", *install] if install else None, ["--purge", *purge] if purge else None,
                 ["--remove", *remove] if remove else None, ["--configure", "-a"]):
        if argv:
            done = sh(["dpkg", *flags, *argv], env=APT_ENV, timeout=3600)
            out += done.stdout + done.stderr if done.returncode else ""
    if sh(["dpkg", "--audit"]).stdout.strip() or sh(["apt-get", "check", "-qq"]).returncode:
        raise Fail("packages_failed", "\n".join(out.strip().splitlines()[-15:]))


def set_marks(auto=(), manual=()):
    if auto:
        sh(["apt-mark", "auto", *auto])
    if manual:
        sh(["apt-mark", "manual", *manual])


def purge_is_safe(name, root="/"):
    """Purging runs the package's own clean-up. Refuse when that would delete real data."""
    package, arch = name.split(":")
    for stem in (package, f"{package}:{arch}"):
        try:
            with open(os.path.join(root, f"var/lib/dpkg/info/{stem}.postrm"), errors="replace") as src:
                script = src.read()
        except FileNotFoundError:
            continue
        if re.search(r"dropcluster|purge.data|/home\b", script):
            return False
        for place in re.findall(r"/(?:var/(?:lib|www|mail|spool)|srv)\b[^\s;\"')]*", script):
            if len(place.strip("/").split("/")) < 3 and not place.startswith("/srv/") or "$" in place:
                return False
            for folder, _, files in os.walk(os.path.join(root, place.lstrip("/").rstrip("/*"))):
                if any(os.path.getsize(os.path.join(folder, f)) for f in files
                       if not os.path.islink(os.path.join(folder, f))):
                    return False
    return True


def owned_paths(info_dirs):
    """Every path that a package puts on disk, before or after the change, with /bin and friends spelled as /usr/bin."""
    owned = {}
    for folder in info_dirs:
        if not os.path.isdir(folder):
            continue
        for entry in os.listdir(folder):
            if not entry.endswith(".list"):
                continue
            if describe(os.path.join(folder, entry))["type"] != "file":
                continue
            package = entry[:-5].split(":")[0]
            with open(os.path.join(folder, entry), errors="replace") as src:
                for line in src:
                    owned[usr_merged(line.rstrip("\n"))] = package
    return owned


def config_folders(info_dirs, package):
    """Names of the folders in /etc that a package brings, like nginx for nginx-common."""
    out = set()
    for folder in info_dirs:
        if os.path.isdir(folder):
            for entry in os.listdir(folder):
                if entry.endswith(".list") and entry[:-5].split(":")[0] == package:
                    with open(os.path.join(folder, entry), errors="replace") as src:
                        out |= {line.split("/")[2] for line in src.read().splitlines() if line.count("/") > 2
                                and line.startswith("/etc/")}
    return out


def usr_merged(path):
    first = path.split("/", 2)[1] if path.startswith("/") and len(path) > 1 else ""
    if first in ("bin", "sbin", "lib", "lib32", "lib64", "libx32"):
        return "/usr" + path
    return path
