"""The copy itself: layers over the real system, booted as its own small computer."""
import base64
import json
import os
import shutil
import signal
import subprocess
import sys
import time

from . import net, services
from .util import CLEAN_ENV, LIB, Fail, mount, sh, unshare_mounts, which

REAL_DISKS = {"ext2", "ext3", "ext4", "xfs", "btrfs", "f2fs", "zfs", "jfs", "bcachefs", "overlay"}
PRIVATE = ("/home", "/root", "/media", "/mnt", "/run", "/tmp", "/proc", "/sys", "/dev", "/boot/efi",
           "/efi", "/snap", "/cdrom", LIB)
# Kept asleep in the copy: they need a screen, real hardware or the real network.
ASLEEP = ["display-manager", "gdm", "gdm3", "sddm", "lightdm", "greetd", "NetworkManager",
          "NetworkManager-wait-online", "NetworkManager-dispatcher", "systemd-networkd-wait-online",
          "systemd-networkd", "wpa_supplicant", "ModemManager", "bluetooth", "snapd", "snapd.seeded",
          "udisks2", "upower", "smartd", "smartmontools", "thermald", "power-profiles-daemon", "fwupd",
          "multipathd", "iscsid", "lvm2-monitor", "docker", "containerd", "libvirtd", "plymouth-quit-wait",
          "plymouth-quit", "e2scrub_reap", "grub-common", "grub-initrd-fallback", "secureboot-db",
          "systemd-resolved", "systemd-timesyncd", "chrony", "ntpsec", "nvidia-persistenced"]
OUR_FILES = ("/etc/apt/apt.conf.d/zz-stunttux", "/etc/sudoers.d/zz-stunttux", "/etc/systemd/system.control")
DEBS = "/var/cache/stunttux-debs"

APT_CONF = f"""// Only inside the stunttux copy.
Acquire::http::Proxy "http://127.0.0.1:{net.PORT}";
Acquire::https::Proxy "http://127.0.0.1:{net.PORT}";
APT::Keep-Downloaded-Packages "true";
Binary::apt::APT::Keep-Downloaded-Packages "true";
Dir::Cache::archives "{DEBS}";
"""

_EXEC = ("import sys,os,json,base64;"
         "a=json.loads(base64.b64decode(sys.argv[1]));"
         "os.environ.update(a[2]);"
         "os.chdir(a[1] if os.path.isdir(a[1]) else '/root');"
         "from shutil import which;"
         "p=which(a[0][0]);"
         "p or sys.exit(sys.stderr.write(a[0][0]+': command not found\\n') and 127);"
         "os.execv(p,a[0])")


def disks():
    """Mounted parts of the system that the copy needs, shortest path first."""
    found = {}
    with open("/proc/self/mountinfo") as src:
        for line in src:
            left, right = line.split(" - ", 1)
            path = left.split()[4].encode().decode("unicode_escape")
            kind = right.split()[0]
            if path == "/" or (kind in REAL_DISKS and os.path.isdir(path)
                               and not any(path == p or path.startswith(p + "/") for p in PRIVATE)):
                found[path] = kind
    return sorted(found)


def layers(folder):
    """[(place in the system, folder that holds its changes)]"""
    with open(f"{folder}/layers.json") as src:
        return [(place, f"{folder}/layer{i}/upper") for i, place in enumerate(json.load(src))]


def prepare(folder):
    os.makedirs(f"{folder}/root", 0o755)
    places = disks()
    with open(f"{folder}/layers.json", "w") as out:
        json.dump(places, out)
    for i, place in enumerate(places):
        st = os.stat(place)
        for name in ("upper", "work"):
            os.makedirs(f"{folder}/layer{i}/{name}")
        os.chown(f"{folder}/layer{i}/upper", st.st_uid, st.st_gid)
        os.chmod(f"{folder}/layer{i}/upper", st.st_mode & 0o7777)
    base = f"{folder}/base"
    os.makedirs(base)
    sh(["cp", "-a", "--reflink=auto", "/etc", f"{base}/etc"], check=True)
    sh(["cp", "-a", "/var/lib/dpkg/status", f"{base}/status"], check=True)
    sh(["cp", "-a", "/var/lib/dpkg/alternatives", f"{base}/dpkg-alternatives"], check=True)
    if os.path.exists("/var/lib/apt/extended_states"):
        shutil.copy2("/var/lib/apt/extended_states", f"{base}/extended_states")


def mount_layers(folder):
    root = f"{folder}/root"
    for i, (place, upper) in enumerate(layers(folder)):
        work = f"{folder}/layer{i}/work"
        # "volatile" skips disk flushes and leaves a marker that blocks the next mount.
        # The copy only ever restarts cleanly, so the marker carries no information here.
        shutil.rmtree(f"{work}/work/incompat", ignore_errors=True)
        lower = place.replace("\\", "\\\\").replace(":", "\\:").replace(",", "\\,")
        options = f"lowerdir={lower},upperdir={upper},workdir={work},redirect_dir=off,metacopy=off,index=off,xino=off"
        target = root + ("" if place == "/" else place)
        try:
            mount("overlay", target, "overlay", 0, options + ",volatile")
        except OSError:
            mount("overlay", target, "overlay", 0, options)


def write_own_files(folder):
    root = f"{folder}/root"

    def put(path, text, mode):
        os.makedirs(os.path.dirname(root + path), exist_ok=True)
        fd = os.open(root + path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, mode)
        with os.fdopen(fd, "w") as out:
            out.write(text)
        os.chmod(root + path, mode)

    os.makedirs(root + DEBS + "/partial", exist_ok=True)
    put(OUR_FILES[0], APT_CONF, 0o644)
    if os.path.isdir(root + "/etc/sudoers.d"):
        put(OUR_FILES[1], 'Defaults env_keep += "http_proxy https_proxy no_proxy HTTP_PROXY HTTPS_PROXY NO_PROXY '
                          'DEBIAN_FRONTEND"\n', 0o440)
    masks = root + OUR_FILES[2]
    os.makedirs(masks, exist_ok=True)
    for name in ASLEEP:
        if not os.path.lexists(f"{masks}/{name}.service"):
            os.symlink("/dev/null", f"{masks}/{name}.service")
    for name in ("snapd", "docker"):
        if not os.path.lexists(f"{masks}/{name}.socket"):
            os.symlink("/dev/null", f"{masks}/{name}.socket")


def enter(folder, nspawn):
    """Runs as its own unit: mount privately, then become systemd-nspawn."""
    unshare_mounts()
    mount_layers(folder)
    write_own_files(folder)
    argv = [nspawn, "--quiet", "--boot", "--settings=no", "--register=no", "--keep-unit",
            f"--directory={folder}/root", "--machine=stunttux", f"--hostname={os.uname().nodename}",
            "--private-network", "--resolv-conf=off", "--timezone=off", "--link-journal=no",
            "--console=read-only", "--tmpfs=/home:mode=755", "--tmpfs=/root:mode=700",
            f"--tmpfs={LIB}:mode=700"]
    os.execve(nspawn, argv, {**CLEAN_ENV, "SYSTEMD_NSPAWN_TMPFS_TMP": "1"})


def find_nspawn(download=False):
    """systemd-nspawn from the system, or unpacked next to us without installing anything."""
    path = which("systemd-nspawn")
    if path:
        return path
    path = f"{LIB}/tools/usr/bin/systemd-nspawn"
    if os.path.exists(path) and sh([path, "--version"]).returncode == 0:
        return path
    if not download:
        return None
    work = f"{LIB}/tools"
    shutil.rmtree(work, ignore_errors=True)
    os.makedirs(work, 0o755)
    version = sh(["dpkg-query", "-W", "-f=${Version}", "systemd"]).stdout
    got = sh(["apt-get", "-q", "-o", "APT::Sandbox::User=root", "download", f"systemd-container={version}"],
             cwd=work, env={k: v for k, v in os.environ.items() if k.lower().endswith("_proxy")})
    debs = [f for f in os.listdir(work) if f.endswith(".deb")]
    if got.returncode == 0 and debs:
        sh(["dpkg-deb", "-x", f"{work}/{debs[0]}", work], check=True)
        if sh([path, "--version"]).returncode == 0:
            return path
    raise Fail("missing_tool", "systemd-nspawn is missing and could not be downloaded. "
                               "Install it once with: sudo apt install systemd-container")


class Box:
    def __init__(self, folder, upstream=None):
        self.folder = folder
        self.upstream = upstream
        self.pid = None
        self.proxy = None
        self.counter = 0
        self.boots = 0
        self.unit = None

    def boot(self, limit=90):
        entry = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "cli", "stunttux")
        # A fresh name each time: systemd may still be forgetting the previous unit.
        self.boots += 1
        self.unit = f"stunttux-copy-{os.getpid()}-{self.boots}.service"
        sh(["systemd-run", "--quiet", "--collect", f"--unit={self.unit}", "--property=Delegate=yes",
            "--property=KillMode=mixed", "--property=TimeoutStopSec=20", "--property=TasksMax=16384",
            "--property=DevicePolicy=closed", "--property=DeviceAllow=/dev/net/tun rwm",
            "--property=DeviceAllow=char-pts rw", "--description=stunttux copy of this system", "--",
            sys.executable, "-I", entry, "_enter", self.folder, find_nspawn()], check=True)
        end = time.monotonic() + limit
        state = ""
        while time.monotonic() < end:
            self.pid = self.pid if self.pid and os.path.exists(f"/proc/{self.pid}") else self._find_init()
            if self.pid:
                state = self.quiet(["systemctl", "is-system-running"]).stdout.strip()
                if state in ("running", "degraded"):
                    break
            elif sh(["systemctl", "is-active", self.unit]).stdout.strip() in ("inactive", "failed"):
                raise Fail("boot_failed", "The copy did not start: " + self.log())
            time.sleep(0.1)
        if not self.pid:
            raise Fail("boot_failed", "The copy did not start: " + self.log())
        self.proxy = net.Proxy(self.pid, self.upstream)
        return state

    def log(self):
        done = sh(["journalctl", "-u", self.unit, "-n", "15", "-o", "cat", "--no-pager"])
        return done.stdout.strip()[-1500:]

    def _find_init(self):
        main = sh(["systemctl", "show", "-P", "MainPID", self.unit]).stdout.strip()
        queue = [main] if main not in ("", "0") else []
        while queue:
            pid = queue.pop()
            try:
                with open(f"/proc/{pid}/status") as src:
                    spaces = next(line for line in src if line.startswith("NSpid:")).split()[1:]
                with open(f"/proc/{pid}/comm") as src:
                    if len(spaces) > 1 and spaces[-1] == "1" and src.read().strip() in ("systemd", "init"):
                        return int(pid)
                with open(f"/proc/{pid}/task/{pid}/children") as src:
                    queue += src.read().split()
            except (OSError, StopIteration):
                pass
        return None

    def halt(self):
        if self.proxy:
            self.proxy.close()
            self.proxy = None
        sh(["systemctl", "stop", self.unit])
        self.pid = None

    def alive(self):
        return bool(self.pid) and os.path.exists(f"/proc/{self.pid}")

    def _inside(self, argv):
        return [which("nsenter"), "-t", str(self.pid), "-m", "-u", "-i", "-n", "-p",
                f"--root=/proc/{self.pid}/root", "--", *argv]

    def command(self, argv, cwd="/root", env=None, tty=False):
        """The command line that runs argv as a child of the copy's own systemd."""
        self.counter += 1
        unit = f"stunttux-run-{self.counter}"
        packed = base64.b64encode(json.dumps([argv, cwd, env or {}]).encode()).decode()
        return unit, self._inside([
            "systemd-run", "--quiet", "--wait", "--collect", "--pty" if tty else "--pipe", f"--unit={unit}",
            "--service-type=exec", "--property=KillMode=control-group", "--property=TimeoutStopSec=5",
            "--", "/usr/bin/python3", "-I", "-c", _EXEC, packed])

    def quiet(self, argv, timeout=60):
        """Ask something of the copy without counting it as a command."""
        try:
            return subprocess.run(self._inside(argv), stdin=subprocess.DEVNULL, capture_output=True, text=True,
                                  errors="replace", timeout=timeout, env=CLEAN_ENV, cwd="/")
        except subprocess.TimeoutExpired:
            return subprocess.CompletedProcess(argv, 124, "", "timed out")

    def stop_unit(self, unit):
        if self.alive():
            self.quiet(["systemctl", "stop", unit])

    def spawn(self, argv, fds):
        return subprocess.Popen(argv, stdin=fds[0], stdout=fds[1], stderr=fds[2],
                                env={**CLEAN_ENV, "TERM": "xterm-256color"}, cwd="/")

    @staticmethod
    def resize(process):
        process.send_signal(signal.SIGWINCH)

    def services(self):
        return services.parse(self.quiet(services.SHOW).stdout)

    def ports(self):
        return services.listening(self.pid) - {net.PORT}
