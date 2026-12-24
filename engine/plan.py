"""Works out what happened in the copy and what can move to the real system."""
import difflib
import fnmatch
import os
import re
import stat

from . import box as boxes
from . import packages, services
from .util import describe, digest_of

IGNORED = ("/var/cache", "/var/log", "/var/tmp", "/tmp", "/run", "/dev", "/proc", "/sys", "/home", "/root",
           "/var/lib/dpkg", "/var/lib/apt", "/var/lib/systemd", "/var/lib/stunttux", "/var/run", "/var/lock",
           "/lost+found", "/bin.usr-is-merged", "/sbin.usr-is-merged", "/lib.usr-is-merged", "/var/backups", "/var/lib/ucf", "/media", "/mnt")
IGNORED_ETC = ("/etc/ld.so.cache", "/etc/mtab", "/etc/resolv.conf", "/etc/machine-id", "/etc/hostname",
               "/etc/.pwd.lock", "/etc/.updated", "/var/.updated", "/etc/*-",
               "/etc/adjtime", "/etc/cups/subscriptions.conf*", "/etc/systemd/system.control*")
LEFTOVERS = ("/etc/*.dpkg-*", "/etc/*.ucf-*")  # backups that packages leave, not worth moving
ACCOUNTS = ("passwd", "group", "shadow", "gshadow", "subuid", "subgid")
ADMIN_GROUPS = {"root", "sudo", "admin", "wheel", "docker", "lxd", "disk", "shadow", "libvirt", "adm"}
GENERATED = ("*/__pycache__*", "*.pyc", "*/icon-theme.cache", "*/mimeinfo.cache", "/usr/share/mime/*",
             "/usr/share/info/dir*", "/usr/lib/locale/*", "*/gconv-modules.cache", "*/gschemas.compiled",
             "*/giomodule.cache", "*/loaders.cache", "/usr/lib/udev/hwdb.bin", "*/fonts/*/.uuid",
             "*/immodules.cache", "/usr/share/vim/*/doc/tags", "/usr/local/share/fonts/.uuid",
             "/usr/lib/systemd/catalog/*", "/usr/share/applications/*.cache")
KNOWN_STATE = {"systemd", "dbus", "logrotate", "private", "misc", "polkit-1", "python", "man-db", "pam",
               "command-not-found", "update-notifier", "shells.state", "swcatalog", "app-info", "snapd",
               "NetworkManager", "urandom", "initramfs-tools", "doc-base", "sgml-base", "xml-core",
               "emacsen-common", "vim", "ubuntu-advantage", "ubuntu-release-upgrader", "update-manager",
               "PackageKit", "fwupd", "AccountsService", "gdm3", "plymouth", "sudo", "apport", "usbutils",
               "boltd", "colord", "upower", "udisks2", "bluetooth", "alsa", "grub", "os-prober", "dhcp",
               "chrony", "fail2ban.state", "locales", "aspell", "ispell", "dictionaries-common", "ghostscript"}


def ignored(path, undoing=False):
    if any(path == top or path.startswith(top + "/") for top in IGNORED):
        return not path.startswith("/var/lib/dpkg/alternatives/")
    if any(path == own or path.startswith(own + "/") for own in boxes.OUR_FILES) or path == boxes.DEBS:
        return True
    if path.startswith("/etc/") and path[5:] in ACCOUNTS:
        return True
    return any(fnmatch.fnmatchcase(path, rule) and (rule != "/etc/*-" or path.count("/") == 2)
               for rule in (IGNORED_ETC if undoing else IGNORED_ETC + LEFTOVERS))


def walk(upper, place):
    """Yield (path, full, deleted) for all that one layer changed."""
    root = "" if place == "/" else place
    stack = [""]
    while stack:
        folder = stack.pop()
        with os.scandir(upper + folder) as entries:
            for entry in entries:
                inner = f"{folder}/{entry.name}"
                path = root + inner
                st = entry.stat(follow_symlinks=False)
                gone = stat.S_ISCHR(st.st_mode) and st.st_rdev == 0
                if gone:
                    yield path, entry.path, True
                    continue
                if stat.S_ISDIR(st.st_mode):
                    if ignored(path) and path not in ("/var/lib/dpkg", "/etc/apt"):
                        continue
                    if _opaque(entry.path):
                        below = path if os.path.isdir(path) and not os.path.islink(path) else None
                        for name in os.listdir(below) if below else ():
                            if not os.path.lexists(f"{entry.path}/{name}"):
                                yield f"{path}/{name}", f"{entry.path}/{name}", True
                    stack.append(inner)
                yield path, entry.path, False


def _opaque(path):
    try:
        return os.getxattr(path, "trusted.overlay.opaque", follow_symlinks=False) == b"y"
    except OSError:
        return False


def base_path(folder, path):
    """Where the content from before the change is kept, or None when only the live file has it."""
    if path == "/etc" or path.startswith("/etc/"):
        return f"{folder}/base{path}"
    if path.startswith("/var/lib/dpkg/alternatives"):
        return f"{folder}/base/dpkg-alternatives{path[len('/var/lib/dpkg/alternatives'):]}"
    return None


def raw_changes(folder, seen=None):
    """{path: {before, after, full}} for everything that differs, before any judgement.

    `seen` collects the content of the copy alone, no matter what the real system holds now.
    """
    out = {}
    for place, upper in boxes.layers(folder):
        for path, full, gone in walk(upper, place):
            if ignored(path):
                continue
            before = describe(base_path(folder, path) or path)
            after = None if gone else describe(full)
            if seen is not None:
                seen[path] = after
            if before == after or (before is None and after is None):
                continue
            if after and before and after["type"] == before["type"] == "dir" and \
                    all(after[k] == before[k] for k in ("mode", "uid", "gid")):
                continue
            out[path] = {"before": before, "after": after, "full": full}
            if gone and before and before["type"] == "dir":
                below = base_path(folder, path) or path
                for top, names, files in os.walk(below):
                    for name in names + files:
                        inner = path + os.path.join(top, name)[len(below):]
                        out[inner] = {"before": describe(os.path.join(top, name)), "after": None, "full": None}
    return out


def noise(folder):
    """What booting alone changed, so it is not mistaken for the user's change."""
    return {path: change["after"] for path, change in raw_changes(folder).items()}


def accounts(folder):
    """Users, groups and memberships added in the copy."""
    upper = dict(boxes.layers(folder))["/"] if "/etc" not in dict(boxes.layers(folder)) else \
        dict(boxes.layers(folder))["/etc"].rstrip("/")

    def table(base, name):
        source = f"{folder}/base/etc/{name}" if base else \
            (f"{upper}/{name}" if upper.endswith("/etc") else f"{upper}/etc/{name}")
        if not base and not os.path.exists(source):
            source = f"{folder}/base/etc/{name}"
        rows = {}
        try:
            with open(source, errors="replace") as src:
                for line in src:
                    cols = line.rstrip("\n").split(":")
                    if len(cols) > 2:
                        rows[cols[0]] = cols
        except FileNotFoundError:
            pass
        return rows

    old, new = {n: table(True, n) for n in ACCOUNTS}, {n: table(False, n) for n in ACCOUNTS}
    out = {"users": [], "groups": [], "members": [], "changed": [], "removed": []}
    for name, cols in new["group"].items():
        before = old["group"].get(name)
        if before is None:
            out["groups"].append({"name": name, "gid": int(cols[2])})
        had = set(filter(None, before[3].split(","))) if before else set()
        for user in set(filter(None, cols[3].split(","))) - had:
            out["members"].append([user, name])
    groups = {cols[2]: name for name, cols in new["group"].items()}
    for name, cols in new["passwd"].items():
        before = old["passwd"].get(name)
        secret = new["shadow"].get(name, [name, "!"])[1]
        if before is None:
            out["users"].append({"name": name, "uid": int(cols[2]), "group": groups.get(cols[3], cols[3]),
                                 "comment": cols[4], "home": cols[5], "shell": cols[6], "secret": secret})
        elif before != cols or old["shadow"].get(name, [name, "!"])[1] != secret:
            out["changed"].append(name)
    out["removed"] = [n for n in old["passwd"] if n not in new["passwd"]]
    out["members"].sort()
    out["ids"] = {"users": {c[2]: n for n, c in new["passwd"].items()}, "groups": groups}
    return out


def build(folder, state):
    """The complete plan. `state` carries boot noise, service actions and lost files."""
    old = packages.installed(f"{folder}/base/status")
    status = _merged(folder, "/var/lib/dpkg/status")
    new = packages.installed(status) if status else old
    changed = packages.compare(old, new)
    names = {c["name"].split(":")[0] for c in changed}
    debs, missing = packages.find_debs(changed, [_merged(folder, boxes.DEBS) or "", _merged(folder, "/var/cache/apt/archives") or ""])

    info = [p for place, upper in boxes.layers(folder)
            if place in ("/", "/var", "/var/lib") for p in [upper + "/var/lib/dpkg/info"[len(place.rstrip("/")):]]]
    seen = {}
    raw = raw_changes(folder, seen)
    info.append("/var/lib/dpkg/info")
    owned = packages.owned_paths(info) if raw else {}
    changes, left, state_dirs, warnings = {}, [], set(), []
    for path in sorted(raw):
        change = raw[path]
        if path in state["noise"] and state["noise"][path] == change["after"]:
            continue
        kind = (change["after"] or change["before"])["type"]
        owner = owned.get(packages.usr_merged(path))
        config = path.startswith("/etc/") or path.startswith("/var/lib/dpkg/alternatives")
        if path.startswith("/var/lib/") and not config:
            top = path.split("/")[3]
            if top not in KNOWN_STATE and kind == "file" and (change["after"] or change["before"])["size"]:
                state_dirs.add("/var/lib/" + top)
            continue
        if path == "/boot" or path.startswith("/boot/"):
            state["boot"] = True
            continue
        if path == "/etc" or path == "/var" or path == "/usr" or path == "/":
            continue
        if not config:
            if owner:
                if owner not in names and kind != "dir":
                    left.append({"what": path, "why": f"This file belongs to the package {owner} and was edited by hand. "
                                                      "The next update of the package would overwrite it."})
                continue
            if any(fnmatch.fnmatchcase(path, rule) for rule in GENERATED):
                continue
        if kind == "special":
            left.append({"what": path, "why": "Sockets, pipes and devices are not carried over."})
            continue
        changes[path] = change
    if missing:
        left.append({"what": ", ".join(n.split(":")[0] for n in missing),
                     "why": "The installation file was not kept, so exactly this version can't be installed again."})
    for place in sorted(state_dirs):
        left.append({"what": place, "why": "Data made in the copy stays in the copy. On the real system the program "
                                           "starts with its own fresh data, and existing data is left alone."})
    for path in state.get("lost", []):
        left.append({"what": path, "why": "Home folders are not part of the copy, so files saved there are not carried over."})
    people = accounts(folder)
    for name in people["changed"]:
        left.append({"what": f"account {name}", "why": "Changes to an existing account are not carried over."})
    for name in people["removed"]:
        left.append({"what": f"account {name}", "why": "Removing accounts is not carried over."})
    risky = sorted(c["name"].split(":")[0] for c in changed if packages.KERNEL.search(c["name"].split(":")[0]))
    if risky or state.get("boot"):
        warnings.append("Kernel, boot and graphics changes can't be tested in the copy, because it runs on the kernel "
                        "you use now" + (": " + ", ".join(risky[:8]) if risky else "."))
    if any(p.startswith(("/etc/sysctl", "/etc/modprobe", "/etc/modules", "/etc/udev", "/etc/default/grub", "/etc/fstab"))
           for p in changes):
        warnings.append("Settings of the kernel, devices or disks were changed. They can't be tested in the copy "
                        "and may need a restart of the computer.")
    marks_old = packages.automatic(old, f"{folder}/base/extended_states")
    states = _merged(folder, "/var/lib/apt/extended_states")
    marks_new = packages.automatic(new, states or f"{folder}/base/extended_states")
    todo, because = dict(state["actions"]), {}
    for name, unit in sorted(state.get("units", {}).items()):
        # Only the settings were changed. The copy was restarted, so it runs with them. The real service must too.
        if name in todo:
            continue
        folders = packages.config_folders(info, owned.get(packages.usr_merged(unit["file"]))) if changes else ()
        cause = next((p for p, c in changes.items() if (c["after"] or c["before"])["type"] != "dir"
                      and services.reads(name, unit, folders, p)), None)
        if cause:
            todo[name], because[name] = "restart", cause
    plan = {
        "packages": changed, "debs": debs, "missing": missing,
        "auto": sorted((marks_new - marks_old) & new.keys()),
        "manual": sorted(n for n in (marks_old - marks_new) & new.keys()),
        "asked": sorted(c["name"] for c in changed if c["to"] and c["name"] not in marks_new),
        "purged": sorted(c["name"] for c in changed if c["action"] == "remove"
                         and not _known(status, c["name"].split(":")[0])),
        "files": changes, "accounts": people, "services": dict(sorted(todo.items())), "because": because,
        "left_behind": left, "warnings": warnings,
    }
    plan["fingerprint"] = digest_of([
        plan["packages"], plan["auto"], plan["manual"], plan["purged"], plan["services"], missing,
        {p: a for p, a in seen.items() if not p.startswith("/var/lib/") and state["noise"].get(p, "") != a},
        {k: v for k, v in people.items() if k != "ids"}])
    return plan


def _known(status, package):
    if not status:
        return True
    with open(status, errors="replace") as src:
        return re.search(rf"^Package: {re.escape(package)}$", src.read(), re.M) is not None


def _merged(folder, path):
    """Path of a file as the copy changed it, or None when it did not touch it."""
    best = None
    for place, upper in boxes.layers(folder):
        prefix = place.rstrip("/")
        if path.startswith(prefix + "/"):
            best = upper + path[len(prefix):]
    return best if best and os.path.exists(best) else None


def empty(plan):
    people = plan["accounts"]
    return not (plan["packages"] or plan["files"] or plan["services"] or plan["auto"] or plan["manual"]
                or people["users"] or people["groups"] or people["members"])


def file_diff(folder, path, change, limit=160):
    """A readable diff, or a short note when the content is binary or private."""
    before, after = change["before"], change["after"]
    if (after or before)["type"] == "link":
        return f"{before['sum'] if before else '(none)'} -> {after['sum'] if after else '(none)'}"
    if after and after["type"] == "dir":
        return ""
    private = any(d and d["type"] == "file" and not d["mode"] & 0o004 for d in (before, after))
    if private and not path.startswith("/etc/sudoers"):  # who may become root is exactly what people must see
        return "(private file, content not shown)"
    texts = []
    for info, where in ((before, base_path(folder, path) or path), (after, change["full"])):
        if not info or info["type"] != "file":
            texts.append([])
            continue
        if info["size"] > 256 * 1024:
            return f"({info['size']} bytes, too big to show)"
        with open(where, "rb") as src:
            data = src.read()
        if b"\0" in data:
            return f"(binary file, {info['size']} bytes)"
        texts.append(data.decode(errors="replace").splitlines())
    lines = list(difflib.unified_diff(*texts, "before", "after", lineterm="", n=2))
    if len(lines) > limit:
        lines = lines[:limit] + [f"... {len(lines) - limit} more lines"]
    return "\n".join(lines)


def rights(change, ids):
    """Unusual owner or mode of a new or changed file, in words like `mode 4755, owner robot`."""
    before, after = change["before"], change["after"]
    if not after or after["type"] == "link":
        return ""
    out = []
    usual = before["mode"] if before else {"file": 0o644, "dir": 0o755}.get(after["type"])
    if after["mode"] != usual and not (not before and after["mode"] in (0o755, 0o664, 0o775)):
        out.append(f"mode {usual:o} -> {after['mode']:o}" if before else f"mode {after['mode']:o}")
    for key, table, word in (("uid", "users", "owner"), ("gid", "groups", "group")):
        if after[key] != (before[key] if before else 0):
            out.append(f"{word} {ids[table].get(str(after[key]), after[key])}")
    return ", ".join(out)


def shown_files(folder, plan):
    """Every file that will be written, except exact copies of what a listed package brings itself."""
    out = []
    packaged = _package_conffiles(folder)
    files, busy = plan["files"], bool(plan["packages"])
    certs = busy or any(p.startswith("/usr/local/share/ca-certificates/") for p in files)
    for path, change in files.items():
        info = change["after"] or change["before"]
        action = "add" if change["before"] is None else "delete" if change["after"] is None else "change"
        note = rights(change, plan["accounts"]["ids"])
        if info["type"] == "dir" and not (note or action == "delete" and not _has_inside(path, files)
                                          or action == "add" and not _has_inside(path, files)):
            continue
        if busy and path.startswith("/var/lib/dpkg/alternatives/") or \
                path.startswith("/var/lib/dpkg/alternatives/") and f"/etc/alternatives/{path.split('/')[-1]}" in files:
            continue
        if busy and action == "add" and path.startswith("/etc/alternatives/") or \
                busy and re.match(r"/etc/rc[0-9S]\.d/", path):
            continue
        if certs and path.startswith("/etc/ssl/certs/") and (path.endswith("/ca-certificates.crt") or
                info["type"] == "link" and re.match(r"(/usr(/local)?/share/ca-certificates/|[^/]+\.pem$)", info["sum"])):
            continue  # rebuilt from the certificates, which are listed themselves
        if action == "add" and packaged.get(path) == change["after"]["sum"]:
            continue
        out.append({"path": path, "action": action, "rights": note, "diff": file_diff(folder, path, change)})
    return out


def _has_inside(path, files):
    return any(p.startswith(path + "/") for p in files)


def _package_conffiles(folder):
    """Settings that arrived untouched with a new package are not worth showing one by one."""
    import hashlib
    status = _merged(folder, "/var/lib/dpkg/status")
    sums, out = {}, {}
    if status:
        with open(status, errors="replace") as src:
            for path, md5 in re.findall(r"^ (/\S+) ([0-9a-f]{32})$", src.read(), re.M):
                sums[path] = md5
    for path, md5 in sums.items():
        full = _merged(folder, path)
        if full and os.path.isfile(full) and not os.path.islink(full):
            with open(full, "rb") as src:
                data = src.read()
            if hashlib.md5(data).hexdigest() == md5:
                out[path] = hashlib.sha256(data).hexdigest()
    return out


def public(folder, plan):
    """Everything the plan will do. What is not in here must not happen on the real system."""
    purged, asked = set(plan["purged"]), set(plan["asked"])
    clean = [{**p, "name": p["name"].split(":")[0], "manual": p["name"] in asked, "purge": p["name"] in purged}
             for p in plan["packages"]]
    clean.sort(key=lambda p: not p["manual"])  # what was asked for comes before what it needs
    changed = {p["name"] for p in plan["packages"]}
    people = plan["accounts"]
    warnings = list(plan["warnings"])
    for user, group in people["members"]:
        if group in ADMIN_GROUPS:
            warnings.append(f"{user} joins the group {group}, which gives full control of the computer.")
    for user in people["users"]:
        if user["group"] in ADMIN_GROUPS:
            warnings.append(f"The new account {user['name']} belongs to {user['group']}, which gives full control "
                            "of the computer.")
    files = shown_files(folder, plan)
    for path, change in plan["files"].items():
        after = change["after"]
        if after and after["type"] == "file" and after["mode"] & 0o6000 and \
                (not change["before"] or change["before"]["sum"] != after["sum"] or change["before"]["mode"] != after["mode"]):
            warnings.append(f"{path} will run with the rights of its owner, no matter who starts it.")
        if path.startswith("/etc/sudoers"):
            warnings.append(f"{path} decides who may act as administrator.")
    return {"packages": clean, "files": files,
            "services": [{"name": n, "action": a, "because": plan["because"].get(n)}
                         for n, a in plan["services"].items()],
            "users": [u["name"] for u in people["users"]], "groups": [g["name"] for g in people["groups"]],
            "members": [{"user": u, "group": g} for u, g in people["members"]],
            "marks": [{"name": n.split(":")[0], "manual": manual} for key, manual in (("manual", True), ("auto", False))
                      for n in plan[key] if n not in changed],
            "left_behind": plan["left_behind"], "warnings": warnings}
