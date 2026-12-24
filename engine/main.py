"""The command line, for people and for programs."""
import array
import base64
import fcntl
import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import time

from . import VERSION, box, keeper, net, plan, say, transfer
from .util import (CHANGES, HISTORY, LIB, REVIEW, RUN, SOCK, STATUS, Fail, read_json, sh, which,
                   write_json)

COMMANDS = {"start", "run", "put", "status", "review", "apply", "discard", "undo", "history", "doctor", "try",
            "install", "uninstall", "help", "version"}
PROGRAM = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "cli", "stunttux")
HOME = "/usr/local/lib/stunttux"
KEEP = 10


class Options:
    """Options may stand anywhere before the first plain word, or before --."""

    def __init__(self, argv, flags=(), values=(), stop=False):
        self.flags, self.values, self.rest = set(), {}, []
        argv = list(argv)
        while argv:
            word = argv.pop(0)
            name, eq, value = word.partition("=")
            if word == "--":
                self.rest += argv
                break
            if name in values:
                if not eq and not argv:
                    raise Fail("usage", f"{name} needs a value")
                self.values.setdefault(name, []).append(value if eq else argv.pop(0))
            elif word in flags or word == "--json":
                self.flags.add(word)
            elif word.startswith("--") and not stop:
                raise Fail("usage", f"Unknown option: {word}")
            else:
                self.rest.append(word)
                if stop:
                    self.rest += argv
                    break


def main(argv):
    if argv[:1] == ["_enter"]:
        return box.enter(argv[1], argv[2])
    if argv[:1] == ["_keeper"]:
        return keeper.main(int(argv[1]), json.loads(base64.b64decode(argv[2])))
    if argv[:1] == ["_start"]:
        argv = ["start", *argv[1:]]
    as_json = "--json" in argv[:argv.index("--")] if "--" in argv else "--json" in argv
    name = argv[0] if argv else ""
    if name in ("-h", "--help"):
        name = "help"
    if name == "--version":
        name = "version"
    raw_error = name == "run"
    try:
        if name in COMMANDS:
            return globals()["cmd_" + name](argv[1:]) or 0
        if name.startswith("-"):
            raise Fail("usage", f"Unknown option: {name}")
        return try_out(argv)
    except Exception as err:
        if isinstance(err, BrokenPipeError):
            sys.stdout = open(os.devnull, "w")
            return 1
        if not isinstance(err, Fail):
            if os.environ.get("STUNTTUX_DEBUG"):
                raise
            err = Fail("internal", f"{type(err).__name__}: {err}")
        if as_json:
            print(json.dumps({"ok": False, "error": err.as_dict()}, ensure_ascii=False),
                  file=sys.stderr if raw_error else sys.stdout)
        else:
            print(say.color("31", f"stunttux: {say.sentence(err.message)}", sys.stderr), file=sys.stderr)
            for item in err.extra.get("conflicts", []):
                print(f"  {say.label(item['path'])}: {say.sentence(item['why'])}", file=sys.stderr)
            for item in err.extra.get("still_wrong", []):
                print(f"  {say.sentence(item)}", file=sys.stderr)
        return 125 if raw_error else 2 if err.code == "usage" else 1
    except KeyboardInterrupt:
        return 130


def show(data, as_json, text=None):
    if as_json:
        print(json.dumps({"ok": True, **data}, ensure_ascii=False))
    elif text:
        print(text)


# Talking to the keeper

def connect():
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        sock.connect(SOCK)
        return sock
    except PermissionError:
        raise Fail("not_yours", "Another user of this computer has a copy open.") from None
    except OSError:
        return None


def ask(request, fds=(), sock=None):
    sock = sock or connect()
    if not sock:
        raise Fail("no_copy", say.t("closed"))
    with sock:
        payload = json.dumps(request).encode() + b"\n"
        extra = [(socket.SOL_SOCKET, socket.SCM_RIGHTS, array.array("i", fds))] if fds else []
        sent = sock.sendmsg([payload], extra)
        sock.sendall(payload[sent:])
        if request.get("tty"):
            signal.signal(signal.SIGWINCH, lambda *_: sock.send(b"w"))
        data = b""
        while not data.endswith(b"\n"):
            piece = sock.recv(1 << 20)
            if not piece:
                raise Fail("copy_died", "The copy stopped working. Throw it away with: stunttux discard")
            data += piece
    answer = json.loads(data)
    if not answer.pop("ok"):
        error = answer["error"]
        raise Fail(error.pop("code"), error.pop("message"), **error)
    return answer


def as_root(argv, shown=None):
    """Run this program again with admin rights. Never returns when rights are missing."""
    inner = [sys.executable, "-I", PROGRAM, *argv]
    if which("sudo"):
        if subprocess.run(["sudo", "-n", "true"], stdin=subprocess.DEVNULL, capture_output=True).returncode == 0:
            return subprocess.run(["sudo", "-n", *inner]).returncode
        if sys.stdin.isatty():
            return subprocess.run(["sudo", *inner]).returncode
    if which("pkexec") and (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
        code = subprocess.run(["pkexec", *inner]).returncode
        if code not in (126, 127):
            return code
        raise Fail("needs_root", "The password window was closed or could not be shown.")
    raise Fail("needs_root", "Admin rights are needed. Type this in a terminal: "
               f"sudo {PROGRAM} {shown or ' '.join(a for a in argv if a != '--json')}")


def in_background(name, argv):
    """Work on the real system in a unit of its own, so closing this window can't leave it half done."""
    keep = [f"--setenv={k}={os.environ[k]}" for k in ("LANG", "LC_ALL", "NO_COLOR", "SUDO_UID", "PKEXEC_UID")
            if k in os.environ]
    sys.stdout.flush()
    return subprocess.run(["systemd-run", "--quiet", "--pipe", "--wait", "--collect",
                           f"--unit=stunttux-move-{os.getpid()}-{int(time.time())}", "--setenv=STUNTTUX_MOVING=1",
                           *keep, "--", sys.executable, "-I", PROGRAM, name, *argv]).returncode


def caller():
    for name in ("SUDO_UID", "PKEXEC_UID"):
        if os.environ.get(name, "").isdigit():
            return int(os.environ[name])
    return os.getuid()


def ensure_open(quiet=True):
    sock = connect()
    if sock:
        sock.close()
        return False
    started = time.monotonic()
    if not quiet:
        say.info(say.t("opening"))
    proxies = base64.b64encode(json.dumps(net.host_proxies(os.environ)).encode()).decode()
    if os.geteuid() == 0:
        open_copy(proxies)
    else:
        problems = [p for p in examine() if p["code"] != "missing_tool"]
        if problems:
            raise Fail(problems[0]["code"], problems[0]["message"])
        if as_root(["_start", "--quiet", f"--proxies={proxies}"], "start") != 0:
            why = read_json(RUN + "/failed.json") or {"code": "needs_root", "message": "The copy could not be started."}
            raise Fail(why.pop("code"), why.pop("message"), **why)
    if not quiet:
        say.info(say.t("opened", s=time.monotonic() - started))
    return True


def examine():
    """Reasons why this computer can't do it."""
    out = []

    def bad(code, message):
        out.append({"code": code, "message": message})

    if sys.platform != "linux" or not which("dpkg") or not which("apt-get"):
        bad("unsupported_system", "stunttux works on Ubuntu, Debian and systems built on them.")
        return out
    if not os.path.isdir("/run/systemd/system"):
        bad("no_systemd", "This system does not run systemd.")
    if not (which("dbus-daemon") or which("dbus-broker")):
        bad("no_dbus", "The dbus package is missing. Install it with: sudo apt install dbus")
    if not which("diff3"):
        bad("no_diff3", "The diffutils package is missing. Install it with: sudo apt install diffutils")
    with open("/proc/filesystems") as src:
        if "overlay" not in src.read() and sh(["modinfo", "overlay"]).returncode:
            bad("no_overlay", "This kernel has no overlay file system.")
    kind = sh(["stat", "-f", "-c", "%T", "/var/lib"]).stdout.strip()
    if kind in ("overlayfs", "nfs", "fuseblk"):
        bad("bad_disk", f"/var/lib is on {kind}, where layers can't be kept.")
    if transfer.free_bytes("/var/lib") < 1 << 30:
        bad("disk_full", "Less than 1 GB of free space is left on the disk.")
    if not box.find_nspawn():
        bad("missing_tool", "systemd-nspawn is missing. stunttux downloads it on first use, without installing it.")
    return out


def open_copy(proxies):
    problems = [p for p in examine() if p["code"] != "missing_tool"]
    if problems:
        raise Fail(problems[0]["code"], problems[0]["message"])
    if interrupted():
        raise Fail("interrupted", "The last move was cut off in the middle. Put everything back first: stunttux undo")
    os.makedirs(LIB, 0o711, exist_ok=True)
    os.chmod(LIB, 0o711)
    os.makedirs(RUN, 0o755, exist_ok=True)
    os.environ.update({f"{k}_proxy": v for k, v in json.loads(base64.b64decode(proxies)).items() if v})
    box.find_nspawn(download=True)
    failed = RUN + "/failed.json"
    if os.path.exists(failed):
        os.unlink(failed)
    sh(["systemctl", "stop", "stunttux-keeper-*", "stunttux-copy-*"])
    sh(["systemd-run", "--quiet", "--collect", f"--unit=stunttux-keeper-{os.getpid()}-{int(time.time())}", "--description=stunttux keeper", "--",
        sys.executable, "-I", PROGRAM, "_keeper", str(caller()), proxies], check=True)
    end = time.monotonic() + 150
    while time.monotonic() < end:
        if os.path.exists(SOCK) and connect():
            return
        why = read_json(failed)
        if why:
            raise Fail(why.pop("code"), why.pop("message"), **why)
        time.sleep(0.05)
    raise Fail("boot_failed", "The copy did not start in time.")


# Commands

def cmd_help(argv):
    print(say.help_text())


def cmd_version(argv):
    print(VERSION)


def cmd_doctor(argv):
    opt = Options(argv)
    problems = examine()
    able = all(p["code"] == "missing_tool" for p in problems)
    if "--json" in opt.flags:
        data = {"ok": able, "problems": problems, "version": VERSION}
        if not able:
            data["error"] = {"code": problems[0]["code"], "message": problems[0]["message"]}
        print(json.dumps(data, ensure_ascii=False))
    else:
        for p in problems:
            print(say.sentence(p["message"]))
        if able:
            print(say.t("ready"))
    return 0 if able else 1


def cmd_start(argv):
    opt = Options(argv, flags=["--quiet"], values=["--proxies"])
    if "--proxies" in opt.values:
        try:
            open_copy(opt.values["--proxies"][0])
        except Fail as err:
            os.makedirs(RUN, 0o755, exist_ok=True)
            write_json(RUN + "/failed.json", err.as_dict(), mode=0o644)
            return 1
        return 0
    ensure_open(quiet="--json" in opt.flags)
    return cmd_status(["--json"] if "--json" in opt.flags else [])


def cmd_status(argv):
    opt = Options(argv)
    data = read_json(STATUS)
    if data and not os.path.exists(SOCK):
        data = None
    if "--json" in opt.flags:
        print(json.dumps(data or {"ok": True, "open": False, "changed": False}))
    elif data:
        print(say.t("open", t=time.strftime("%H:%M", time.localtime(data["started_at"])), n=data["commands"]))
    else:
        print(say.t("closed"))


def run_in_copy(argv, cwd=None):
    tty = sys.stdin.isatty() and sys.stdout.isatty()
    env = {k: os.environ[k] for k in ("TERM", "COLORTERM", "EDITOR") if k in os.environ}
    env.update({"LANG": "C.UTF-8", "HOME": "/root", "USER": "root", "STUNTTUX": "copy",
                "PATH": "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"})
    if not tty:
        env["DEBIAN_FRONTEND"] = "noninteractive"
    sys.stdout.flush()
    if not cwd:
        try:
            cwd = os.getcwd()
        except FileNotFoundError:
            cwd = "/root"
    return ask({"do": "run", "argv": argv, "cwd": cwd, "tty": tty, "env": env}, (0, 1, 2))["exit"]


def cmd_run(argv):
    opt = Options(argv, values=["--cwd"], stop=True)
    if not opt.rest:
        raise Fail("usage", "stunttux run -- COMMAND")
    ensure_open()
    return run_in_copy(opt.rest, opt.values.get("--cwd", [None])[0])


def cmd_put(argv):
    opt = Options(argv)
    if len(opt.rest) != 2:
        raise Fail("usage", "stunttux put FILE PLACE")
    source, target = os.path.abspath(opt.rest[0]), opt.rest[1]
    if not target.startswith("/"):
        raise Fail("usage", "The place in the copy must start with /")
    if not os.access(source, os.R_OK):
        raise Fail("unreadable", f"Can't read {source}")
    ensure_open()
    name = os.path.basename(source)
    tar = subprocess.Popen(["tar", "-C", os.path.dirname(source), "-cf", "-", "--", name], stdout=subprocess.PIPE)
    try:
        ask({"do": "put", "dst": target, "name": name}, (tar.stdout.fileno(),))
    finally:
        tar.stdout.close()
        tar.wait()
    show({"path": target}, "--json" in opt.flags)


def cmd_review(argv, quiet=False):
    opt = Options(argv, flags=["--cached", "--no-reboot"], values=["--http", "--port", "--command"])
    as_json = "--json" in opt.flags
    if "--cached" in opt.flags:
        data = read_json(REVIEW)
        if not data or not (read_json(STATUS) or {}).get("reviewed"):
            raise Fail("not_reviewed", "The copy has changed since it was last checked. Run: stunttux review")
        data.pop("ok")
    else:
        if not as_json:
            say.info(say.t("reviewing"))
        try:
            ports = [int(p) for p in opt.values.get("--port", [])]
        except ValueError:
            raise Fail("usage", "--port needs a number") from None
        data = ask({"do": "review", "no_reboot": "--no-reboot" in opt.flags, "ports": ports,
                    "urls": opt.values.get("--http", []), "commands": opt.values.get("--command", [])})
    if as_json:
        show(data, True)
    else:
        say.review(data)
    return data if quiet else 0 if data["passed"] else 1


def cmd_apply(argv):
    opt = Options(argv, values=["--expect"])
    as_json = "--json" in opt.flags
    if os.geteuid() != 0:
        sock = connect()
        if not sock:
            raise Fail("no_copy", say.t("closed"))
        sock.close()
        return as_root(["apply", *argv])
    if not os.environ.get("STUNTTUX_MOVING"):
        return in_background("apply", argv)
    lock = only_one()  # noqa: F841
    frozen = ask({"do": "freeze"})
    folder = frozen["folder"]
    state = read_json(f"{folder}/state.json")
    change = plan.build(folder, state)
    expected = opt.values.get("--expect", [None])[0]
    if expected and expected != change["fingerprint"]:
        raise Fail("changed", "The copy is different from what was shown. Check it again before moving it.")
    if not expected and not frozen["reviewed"]:
        raise Fail("not_reviewed", "The copy has changed since it was last checked. Run: stunttux review")
    if plan.empty(change):
        raise Fail("nothing", say.t("nothing"))
    os.makedirs(CHANGES, 0o700, exist_ok=True)
    step = (lambda name: None) if as_json else (lambda name: say.info(say.t("step_" + name)))
    record = None
    try:
        record = transfer.apply(folder, change, frozen["since"], step)
    finally:
        remember(change)
    ask({"do": "discard"})
    show({"change_id": record["id"]}, as_json, say.t("applied"))


def only_one():
    os.makedirs(RUN, 0o755, exist_ok=True)
    lock = open(RUN + "/move.lock", "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        raise Fail("busy", "Another change is being moved right now.") from None
    return lock


def interrupted():
    """A move that was cut off in the middle, for example by a power failure."""
    for name in os.listdir(CHANGES) if os.path.isdir(CHANGES) else []:
        if (read_json(f"{CHANGES}/{name}/record.json") or {}).get("state") == "applying":
            return name
    return None


def tidy(summary):
    """Saved data is only needed while a change can still be taken back: the newest 10."""
    applied = sorted(n for n, h in summary.items() if h["state"] == "applied")
    for name in applied[:-KEEP]:
        summary[name]["state"] = "expired"
    for name, entry in summary.items():
        if entry["state"] in ("undone", "rolled_back", "expired"):
            shutil.rmtree(f"{CHANGES}/{name}", ignore_errors=True)


def remember(change=None):
    """Rebuild the short public history from the private records."""
    summary = {h["change_id"]: h for h in read_json(HISTORY, [])}
    for name in sorted(os.listdir(CHANGES)) if os.path.isdir(CHANGES) else []:
        record = read_json(f"{CHANGES}/{name}/record.json")
        if not record:
            continue
        if name not in summary:
            files = [f for f in (change or {"files": {}})["files"]
                     if not f.startswith("/var/lib/dpkg/")]
            summary[name] = {"change_id": name, "applied_at": record["at"],
                             "packages": sorted(({"name": p["name"].split(":")[0], "manual": p["name"] in record["asked"]}
                                                 for p in record["packages"]), key=lambda p: not p["manual"]),
                             "files": [{"path": f} for f in files[:200]]}
        summary[name]["state"] = record["state"]
    tidy(summary)
    if not os.path.isdir(LIB):
        return
    write_json(HISTORY, sorted(summary.values(), key=lambda h: h["change_id"]), uid=caller())


def cmd_discard(argv):
    opt = Options(argv)
    sock = connect()
    if sock:
        ask({"do": "discard"}, sock=sock)
    show({"discarded": bool(sock)}, "--json" in opt.flags, say.t("discarded" if sock else "closed"))


def cmd_history(argv):
    opt = Options(argv)
    rows = read_json(HISTORY, [])
    if "--json" in opt.flags:
        return show({"changes": rows}, True)
    if not rows:
        print(say.t("no_history"))
    for h in rows:
        when = time.strftime("%Y-%m-%d %H:%M", time.localtime(h["applied_at"]))
        names = [p["name"] for p in h["packages"] if p["manual"]] or [p["name"] for p in h["packages"]] or \
            [f["path"] for f in h["files"]]
        what = ", ".join(names[:4]) + (f" +{len(names) - 4}" if len(names) > 4 else "")
        print(f"{h['change_id']}  {when}  {say.STATE[h['state']][say.PL]:<14} {what}")


def cmd_undo(argv):
    opt = Options(argv)
    as_json = "--json" in opt.flags
    if os.geteuid() != 0:
        return as_root(["undo", *argv])
    if not os.environ.get("STUNTTUX_MOVING"):
        return in_background("undo", argv)
    step = (lambda name: None) if as_json else (lambda name: say.info(say.t("step_" + name)))
    lock = only_one()  # noqa: F841
    remember()
    try:
        record, left = transfer.undo(opt.rest[0] if opt.rest else None, step)
    finally:
        remember()
    text = say.t("undone")
    if left:
        text += "\n" + say.t("kept") + ":\n" + "\n".join(f"  {say.sentence(line)}" for line in left)
    show({"change_id": record["id"], "kept": left}, as_json, text)


def cmd_try(argv):
    return try_out(argv[1:] if argv[:1] == ["--"] else argv)


def try_out(argv):
    """The way people use it: do something in the copy, look at the result, decide."""
    ensure_open(quiet=False)
    if argv:
        code = run_in_copy(argv)
    else:
        say.info(say.t("shell"))
        rc = "PS1='\\[\\e[33m\\][stunttux]\\[\\e[0m\\] \\w# '"
        code = run_in_copy(["/bin/bash", "-c", f"exec bash --rcfile <(cat /etc/bash.bashrc 2>/dev/null; echo {shell_quote(rc)})"], "/")
    data = cmd_review([], quiet=True)
    if data["empty"]:
        ask({"do": "discard"})
        return code
    if not sys.stdin.isatty():
        print(say.t("later"))
        return code
    choice = input(say.t("ask" if data["passed"] else "ask_bad")).strip().lower()
    if choice in ("y", "yes", "t", "tak"):
        return cmd_apply(["--expect", data["fingerprint"]])
    if choice in ("n", "no", "nie"):
        return cmd_discard([])
    print(say.t("later"))
    return 0


def shell_quote(text):
    return "'" + text.replace("'", "'\\''") + "'"


def cmd_install(argv):
    if os.geteuid() != 0:
        return as_root(["install"])
    here = os.path.dirname(os.path.dirname(PROGRAM))
    if here != HOME:
        shutil.rmtree(HOME, ignore_errors=True)
        for name in ("cli", "engine"):
            shutil.copytree(f"{here}/{name}", f"{HOME}/{name}", ignore=shutil.ignore_patterns("__pycache__"))
        for folder, dirs, files in os.walk(HOME):
            for path in [folder, *(os.path.join(folder, f) for f in files)]:
                os.chown(path, 0, 0)
                os.chmod(path, 0o755 if path == folder or path.endswith("cli/stunttux") else 0o644)
    link = "/usr/local/bin/stunttux"
    if os.path.lexists(link):
        os.unlink(link)
    os.symlink(f"{HOME}/cli/stunttux", link)
    print(say.t("installed"))


def cmd_uninstall(argv):
    """Removes the program. Saved changes stay, so a later install can still undo them."""
    if os.geteuid() != 0:
        return as_root(["uninstall"])
    if connect():
        ask({"do": "discard"})
    if os.path.islink("/usr/local/bin/stunttux"):
        os.unlink("/usr/local/bin/stunttux")
    shutil.rmtree(HOME, ignore_errors=True)
    shutil.rmtree(f"{LIB}/tools", ignore_errors=True)
    print(say.t("removed"))
