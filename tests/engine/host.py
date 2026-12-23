"""Stand-in computers for tests: a plain Ubuntu or Debian folder booted with its own systemd.

Make one once, as root:
  debootstrap --variant=minbase --components=main,universe \\
    --include=systemd,systemd-sysv,dbus,python3,sudo,diffutils,ca-certificates,curl,cron \\
    noble /srv/hosts/noble http://archive.ubuntu.com/ubuntu
"""
import json
import os
import shutil
import subprocess
import sys
import time

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, REPO)

from engine import net  # noqa: E402

PROXY = f"http://127.0.0.1:{net.PORT}"
WORK = os.environ.get("STUNTTUX_TEST_WORK", "/srv/stunttux-test")


class Host:
    def __init__(self, name, source, binds=()):
        self.name, self.root = name, f"{WORK}/{name}"
        self.binds = []
        os.makedirs(WORK, exist_ok=True)
        if os.path.isdir(self.root):
            shutil.rmtree(self.root)
        subprocess.run(["cp", "-a", "--reflink=auto", source, self.root], check=True)
        os.makedirs(self.root + "/opt/stunttux", exist_ok=True)
        for place in binds:  # looks like a separate partition from the inside
            side = f"{WORK}/{name}{place.replace('/', '-')}"
            shutil.rmtree(side, ignore_errors=True)
            subprocess.run(["cp", "-a", self.root + place, side], check=True)
            self.binds.append(f"--bind={side}:{place}")
        self.boot()
        self.sh('echo "127.0.1.1 $(hostname)" >> /etc/hosts')

    def boot(self):
        env = {**os.environ, "SYSTEMD_NSPAWN_UNIFIED_HIERARCHY": "1", "SYSTEMD_NSPAWN_API_VFS_WRITABLE": "yes"}
        self.log = open(f"{WORK}/{self.name}.log", "w")
        self.process = subprocess.Popen(
            ["systemd-nspawn", "--quiet", "--boot", "-D", self.root, "--register=no", "--keep-unit",
             f"--machine={self.name}", "--capability=all", "--system-call-filter=@mount @keyring bpf",
             "--resolv-conf=copy-host", "--timezone=off", "--link-journal=no", "--private-network", "--console=read-only",
             f"--bind-ro={REPO}:/opt/stunttux", *self.binds],
            env=env, stdin=subprocess.DEVNULL, stdout=self.log, stderr=self.log)
        end = time.monotonic() + 60
        while time.monotonic() < end:
            found = subprocess.run(["pgrep", "-P", str(self.process.pid), "-x", "systemd"], capture_output=True, text=True)
            if found.stdout.strip():
                self.pid = found.stdout.split()[0]
                if self.sh("systemctl is-system-running").out.strip() in ("running", "degraded"):
                    # Each stand-in has its own network and reaches the web through a proxy.
                    self.proxy = net.Proxy(self.pid, net.host_proxies(os.environ))
                    self.sh(f"echo 'Acquire::http::Proxy \"{PROXY}\";' > /etc/apt/apt.conf.d/00test")
                    return
            time.sleep(0.2)
        raise RuntimeError(f"{self.name} did not boot")

    def close(self):
        if getattr(self, "proxy", None):
            self.proxy.close()
        if getattr(self, "pid", None):
            subprocess.run(["kill", "-9", self.pid])  # ends everything inside, copies too
        self.process.kill()
        self.process.wait()
        self.log.close()
        for path in [self.root, *(b[7:].split(":")[0] for b in self.binds)]:
            shutil.rmtree(path, ignore_errors=True)

    def argv(self, argv, user=None):
        inner = ["sudo", "--preserve-env=http_proxy,https_proxy,no_proxy", "-u", user, *argv] if user else argv
        return ["nsenter", "-t", self.pid, "-m", "-u", "-i", "-n", "-p", "-C", f"-r/proc/{self.pid}/root",
                "env", "-i", "PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin",
                "HOME=/root", "LANG=C.UTF-8", f"http_proxy={PROXY}", f"https_proxy={PROXY}",
                "no_proxy=localhost,127.0.0.1", "sh", "-c", 'cd /tmp; exec "$@"', "sh", *inner]

    def exec(self, argv, user=None, stdin=None, timeout=170):
        done = subprocess.run(self.argv(argv, user), capture_output=True, text=True, input=stdin,
                              timeout=timeout, errors="replace")
        return Result(done.returncode, done.stdout, done.stderr)

    def sh(self, script, **kw):
        return self.exec(["bash", "-c", script], **kw)

    def tux(self, *argv, **kw):
        return self.exec(["/opt/stunttux/cli/stunttux", *argv], **kw)

    def ask(self, *argv, **kw):
        done = self.tux(*argv, "--json", **kw)
        try:
            return json.loads(done.out)
        except ValueError:
            raise AssertionError(f"no JSON from {argv}: {done}") from None

    def inside(self, script, **kw):
        return self.tux("run", "--", "bash", "-c", script, **kw)

    def picture(self):
        """Everything stunttux promises to put back."""
        return self.sh(
            "cd /; find etc usr opt srv var/www var/spool/cron -xdev \\( -path opt/stunttux -o -name __pycache__ "
            "-o -path etc/ld.so.cache -o -name '*-' -path 'etc/*' -o -path etc/.pwd.lock \\) -prune -o "
            "-printf '%p %y %m %U %G %l ' \\( -type f -exec md5sum {} \\; -o -printf '\\n' \\) 2>/dev/null | sort; "
            "dpkg-query -W; apt-mark showmanual").out


class Result:
    def __init__(self, code, out, err):
        self.code, self.out, self.err = code, out, err

    def __repr__(self):
        return f"code {self.code}\n{self.out[-3000:]}\n{self.err[-3000:]}"
