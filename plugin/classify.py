"""Decides where a command from Claude should run: on the real system or in the copy."""
import os
import re

import programs
from programs import HOST, LOOK, READ, REAL, SYSTEM
from shell import Unclear, parse

NEUTRAL, OTHER, OWN = "neutral", "other", "stunttux"
NAME = "stunttux"

# If the command cannot be read, these words mean it may touch the system.
SUSPICIOUS = re.compile(r"(^|[\s;&|(`/'\"])(sudo|doas|pkexec|su|apt|apt-get|dpkg|systemctl|useradd|usermod|update-alternatives|stunttux)\s"
                        r"|>\s*/(etc|usr|lib|opt|boot|srv)/|\btee\s+(-a\s+)?/(etc|usr|lib|opt|boot|srv)/")
WHOAMI = re.compile(r"\$\(\s*(?:whoami|id\s+-un|logname)\s*\)|`\s*(?:whoami|id\s+-un|logname)\s*`")
MAX_SCRIPT = 256 * 1024
MAX_DEPTH = 5


class Context:
    def __init__(self, cwd, home=None, uid=None, user=None, project=None, is_open=lambda: False, brought=()):
        self.cwd = os.path.abspath(cwd or "/")
        self.home = os.path.abspath(home or os.path.expanduser("~"))
        self.uid = os.getuid() if uid is None else uid
        self.user = user or os.environ.get("USER") or "root"
        self.project = os.path.abspath(project or cwd or "/")
        self.is_open = is_open
        self.brought = set(brought)

    def hidden(self, path):
        """True when the copy does not have this path, because it is personal."""
        return any(inside(path, top) for top in ("/home", "/root", self.home))

    def zone(self, path):
        """home, tmp, own (the user's or project's files), device, or system."""
        if inside(path, "/dev") or inside(path, "/proc") or inside(path, "/sys"):
            harmless = ("/dev/null", "/dev/stdout", "/dev/stderr", "/dev/stdin", "/dev/tty", "/dev/fd", "/dev/shm", "/proc/self")
            return "none" if any(inside(path, h) for h in harmless) else "device"
        if self.hidden(path):
            return "home"
        if inside(path, "/tmp") or inside(path, "/var/tmp"):
            return "tmp"
        if inside(path, "/mnt") or inside(path, "/media") or inside(path, "/run/user"):
            return "own"
        if self.project not in ("/", "/etc", "/usr", "/var", "/opt", "/srv", "/boot", "/lib") and inside(path, self.project) \
                and not inside(self.project, "/etc") and not inside(self.project, "/usr"):
            return "own"
        if self.uid:
            parent = path
            while not os.path.lexists(parent) and parent != "/":
                parent = os.path.dirname(parent)
            if os.access(parent, os.W_OK):
                return "own"
        return "system"


def inside(path, top):
    return path == top or path.startswith(top.rstrip("/") + "/")


class Step:
    """What one simple command does."""

    def __init__(self, kind, name="", argv=(), elevated=False, needs=(), why="", command=None, safe=False):
        self.kind, self.name, self.argv, self.elevated = kind, name, list(argv), elevated
        self.needs, self.why, self.command, self.safe = list(needs), why, command, safe


class Decision:
    """where: host, copy, real, split, bring, unclear or own (stunttux itself)."""

    def __init__(self, where, script="", cwd="", steps=(), needs=(), changes=False, auto=False, note="", bypass=False):
        self.where, self.script, self.cwd, self.steps = where, script, cwd, list(steps)
        self.needs, self.changes, self.auto, self.note, self.bypass = list(needs), changes, auto, note, bypass


def resolve(word, cwd, context):
    """The absolute path a word names, or None when it depends on a variable."""
    value = word.value
    raw = word.raw
    if raw == "~" or raw.startswith("~/"):
        value = context.home + value[1:]
    else:
        for name, target in (("$HOME", context.home), ("${HOME}", context.home), ("$PWD", cwd), ("${PWD}", cwd)):
            if value == name or value.startswith(name + "/"):
                value = target + value[len(name):]
                break
    if "$" in value or "`" in value or "<(" in value:
        return None
    return os.path.normpath(os.path.join(cwd, value))


WRAPPERS = {
    # name: options that take a value
    "sudo": {"-u", "-g", "-h", "-p", "-C", "-D", "-R", "-T", "-U", "-r", "-t", "--user", "--group", "--host", "--prompt", "--chdir"},
    "doas": {"-u", "-C"},
    "pkexec": {"--user"},
    "env": {"-u", "-C", "-S", "--unset", "--chdir"},
    "nohup": set(), "time": {"-f", "-o"}, "nice": {"-n"}, "ionice": {"-c", "-n", "-p"}, "stdbuf": {"-i", "-o", "-e"},
    "timeout": {"-s", "-k", "--signal", "--kill-after"}, "setsid": set(), "exec": {"-a"}, "builtin": set(), "watch": {"-n", "--interval"},
    "xargs": {"-I", "-n", "-P", "-L", "-d", "-a", "-s", "-E", "--max-args", "--max-procs", "--delimiter", "--arg-file"},
    "command": set(),
}
ELEVATORS = {"sudo", "doas", "pkexec"}


def unwrap(words):
    """Takes sudo, env, timeout and similar off the front."""
    elevated, other_user, plain = False, False, True
    while words:
        name = os.path.basename(words[0].value)
        if name not in WRAPPERS or words[0].dynamic:
            break
        if name == "command" and any(w.value in ("-v", "-V") for w in words[1:2]):
            break
        rest = words[1:]
        options = []
        while rest:
            value = rest[0].value
            if value == "--":
                rest = rest[1:]
                break
            if value.startswith("-") and value != "-":
                options.append(value)
                takes = value in WRAPPERS[name]
                if takes and value in ("-u", "--user") and len(rest) > 1 and name in ELEVATORS and rest[1].value != "root":
                    other_user = True
                if value.startswith("--user=") and value != "--user=root":
                    other_user = True
                rest = rest[2 if takes else 1:]
            elif name in ("env", "sudo", "doas") and "=" in value and value.split("=", 1)[0].isidentifier():
                rest = rest[1:]
                plain = False
            else:
                break
        if name == "timeout" and rest:
            rest = rest[1:]
        if name in ELEVATORS:
            elevated = True
            plain = plain and set(options) <= {"-n", "-E", "-H", "--non-interactive"}
            if not rest:  # sudo -v, sudo -l, sudo -i
                return [], elevated, other_user, plain, options
        else:
            plain = False
        words = rest
    return words, elevated, other_user, plain, []


def write_targets(name, words):
    """Words that name what a WRITER changes."""
    plain = [w for w in words if not (w.value.startswith("-") and len(w.value) > 1)]
    options = [w.value for w in words if w.value.startswith("-")]
    if name in ("cp", "ln", "install", "rsync"):
        for at, word in enumerate(words):
            if word.value in ("-t", "--target-directory") and at + 1 < len(words):
                return [words[at + 1]]
        if name == "install" and "-d" in options:
            return plain
        return plain[-1:]
    if name in ("chmod", "chown", "chgrp", "setfacl", "chattr"):
        return plain[1:]
    if name == "dd":
        return []
    if name == "unzip":
        return [words[at + 1] for at, w in enumerate(words) if w.value == "-d" and at + 1 < len(words)]
    return plain


def sed_files(words):
    """The files of a sed command, without its script."""
    plain, script_given, at = [], False, 0
    while at < len(words):
        value = words[at].value
        if value in ("-e", "-f", "--expression", "--file"):
            script_given = True
            at += 1
        elif value.startswith(("--expression=", "--file=")):
            script_given = True
        elif not value.startswith("-") or value == "-":
            plain.append(words[at])
        at += 1
    return plain if script_given else plain[1:]


def sources(name, words):
    """Words that name files a command has to be able to read."""
    plain = [w for w in words if not w.value.startswith("-")]
    if name in ("cp", "mv", "install", "rsync", "ln"):
        if any(w.value in ("-t", "--target-directory") for w in words):
            return plain[1:]
        return [] if name == "install" and any(w.value == "-d" for w in words) else plain[:-1]
    if name in ("dpkg", "gdebi", "tar", "unzip", "patch", "crontab", "visudo", "psql", "mysql", "mariadb"):
        return plain
    if name in ("python", "python3", "node", "perl", "ruby", "php"):
        return plain[:1]
    return []


def script_file(name, words, cwd, context):
    """The script a command runs, when it is a file, and None otherwise."""
    if name in programs.SHELLS or name in ("source", "."):
        for word in words[1:]:
            if word.value.startswith("-"):
                if "c" in word.value and not word.value.startswith("--") and name not in ("source", "."):
                    return None
                continue
            return resolve(word, cwd, context)
        return None
    if "/" in words[0].value:
        return resolve(words[0], cwd, context)
    return None


def script_effect(path, context, depth):
    """Reads a shell script and says whether it changes the system."""
    try:
        if os.path.getsize(path) > MAX_SCRIPT:
            return None
        with open(path, "rb") as handle:
            raw = handle.read()
    except OSError:
        return None
    if b"\0" in raw[:1024]:
        return None
    text = raw.decode("utf-8", "replace")
    first = text.split("\n", 1)[0]
    if first.startswith("#!") and not re.search(r"\b(ba|da|z|k)?sh\b", first):
        return None
    try:
        steps, _ = read_steps(text, os.path.dirname(path), context, depth + 1)
    except Unclear:
        return SYSTEM if SUSPICIOUS.search(text) else None
    kinds = {step.kind for step in steps}
    return REAL if REAL in kinds else SYSTEM if SYSTEM in kinds else None


def missing(words, name, cwd, context, elevated):
    """Files the command needs that the copy cannot see."""
    found = []
    must = sources(name, words[1:])
    for word in words[1:]:
        value = word.value
        if value.startswith("-") and "=" in value and value.split("=", 1)[1][:1] in "/~.":
            continue
        looks_like_path = value.startswith(("/", "./", "../", "$HOME", "${HOME}", "$PWD", "${PWD}")) or word.raw.startswith("~") or value in (".", "..")
        if not looks_like_path and not any(word is m for m in must):
            continue
        path = resolve(word, cwd, context)
        if path is None:
            continue
        if context.hidden(path) or (inside(path, "/tmp") and os.path.lexists(path)):
            if not looks_like_path and not os.path.lexists(path):
                continue
            if path not in context.brought:
                found.append(path)
    return found


def describe(command, cwd, context, depth):
    """Returns the Steps of one simple command."""
    steps = []
    for operator, target in command.redirects:
        if operator in (">&", "<&") and re.fullmatch(r"\d+|-|\d+-", target.value):
            continue
        path = resolve(target, cwd, context)
        zone = context.zone(path) if path else "unknown"
        if operator in ("<", "<<<"):
            if operator == "<" and zone == "home":
                steps.append(Step(HOST, "<", needs=[path]))
            continue
        if zone == "system":
            steps.append(Step(SYSTEM, ">", why=path))
        elif zone == "device":
            steps.append(Step(REAL, ">", why=path))
        elif zone in ("home", "own"):
            steps.append(Step(HOST, ">", why=path))
        elif zone == "tmp" or zone == "unknown":
            steps.append(Step(NEUTRAL, ">"))
    words, elevated, other_user, plain, options = unwrap(command.words)
    harmless_assigns = all(name in ("DEBIAN_FRONTEND", "LC_ALL", "LANG", "STUNTTUX") for name, _ in command.assigns)
    if not words:
        if elevated:
            shell = any(o in ("-i", "-s", "--login", "--shell") for o in options)
            steps.append(Step(SYSTEM if shell else HOST, "sudo", elevated=True, command=command))
        else:
            steps.append(Step(NEUTRAL, command=command, safe=not command.assigns))
        return steps
    first = words[0]
    name = os.path.basename(first.value)
    args = [w.value for w in words[1:]]
    root = elevated or context.uid == 0

    def step(kind, needs=(), why=""):
        safe = plain and harmless_assigns and not other_user and is_safe(name, words, cwd, context, kind)
        steps.append(Step(kind, name, [first.value] + args, elevated, needs, why, command, safe))
        return steps

    if name == NAME or (re.fullmatch(r"python[\d.]*|(ba|da)?sh", name) and
                        os.path.basename(next((a for a in args if not a.startswith("-")), "")) == NAME):
        return step(OWN)
    if first.dynamic:
        return step(SYSTEM if elevated else OTHER)
    # A shell given its commands as text.
    inner = None
    if name in programs.SHELLS:
        for at, value in enumerate(args):
            if re.fullmatch(r"-[a-z]*c", value) and at + 1 < len(args):
                inner = words[at + 2]
                break
            if not value.startswith("-"):
                break
    elif name == "eval":
        inner = words[1] if len(words) == 2 else None
    elif name == "su":
        elevated = root = True
        for at, value in enumerate(args):
            if value in ("-c", "--command") and at + 1 < len(args):
                inner = words[at + 2]
    if inner is not None and depth < MAX_DEPTH:
        nested, _ = read_steps(inner.value, cwd, context, depth + 1, elevated)
        for one in nested:
            one.safe = False
        return steps + nested
    if name == "su" or name == "eval":
        return step(SYSTEM if name == "su" or programs.SHELLS & set(args) or SUSPICIOUS.search(" ".join(args) + " ") else OTHER)

    script = script_file(name, words, cwd, context)
    if script and os.path.isfile(script) and context.zone(script) in ("home", "own", "tmp"):
        kind = SYSTEM if elevated else script_effect(script, context, depth) if depth < MAX_DEPTH else None
        if kind:
            top = os.path.dirname(script)
            visible = context.zone(script) == "own" and not context.hidden(script)
            needs = [] if visible or script in context.brought or top in context.brought else [script]
            return step(kind, needs, why=script)
        return step(HOST)
    if name in programs.SHELLS and elevated:
        return step(SYSTEM, missing(words, name, cwd, context, elevated))

    kind = programs.effect(name, args)
    if name in programs.WRITERS or (name == "sed" and any(re.match(r"-[a-zA-Z]*i|--in-place", a) for a in args)) \
            or (name == "tar" and args and re.match(r"-?[a-zA-Z]*[xc]|--extract|--create", args[0])):
        if name == "dd":
            targets = [resolve_text(a[3:], cwd, context) for a in args if a.startswith("of=")]
        elif name == "sed":
            targets = [resolve(w, cwd, context) for w in sed_files(words[1:])]
        elif name == "tar":
            at = next((i for i, a in enumerate(args) if a in ("-C", "--directory")), None)
            targets = [resolve(words[at + 2], cwd, context)] if at is not None and at + 1 < len(args) else [cwd]
        else:
            targets = [resolve(w, cwd, context) for w in write_targets(name, words[1:])]
            if name == "mv":
                targets = [resolve(w, cwd, context) for w in words[1:] if not w.value.startswith("-")]
        zones = {context.zone(t) if t else "unknown" for t in targets}
        if "device" in zones:
            return step(REAL)
        if "system" in zones or (elevated and "unknown" in zones and not zones & {"home", "own"}):
            return step(SYSTEM, missing(words, name, cwd, context, elevated))
        if zones & {"home", "own"}:
            return step(HOST)
        return step(NEUTRAL)
    if name in ("npm", "gem") and root and (name == "gem" or {"-g", "--global"} & set(args)) \
            and {"install", "i", "add", "uninstall", "remove", "rm", "update"} & set(args):
        return step(SYSTEM, missing(words, name, cwd, context, elevated))
    if re.fullmatch(r"pip3?|python3?", name) and root and "/" not in first.value and ("pip" in args or name.startswith("pip")) \
            and {"install", "uninstall"} & set(args) and not os.environ.get("VIRTUAL_ENV") and "--user" not in args:
        needs = missing(words, name, cwd, context, elevated)
        if not elevated and needs:
            return step(HOST)
        return step(SYSTEM, needs)
    if kind == SYSTEM:
        return step(SYSTEM, missing(words, name, cwd, context, elevated))
    if name == "git" and any(w.value.startswith("/") and context.zone(resolve(w, cwd, context) or "/tmp") == "system" for w in words[1:]):
        return step(SYSTEM)
    if name in programs.WEB_CLIENTS and kind == READ and programs.own_server(args, context.uid):
        return step(HOST)
    if name in programs.PORT_READERS and programs.own_server(args, context.uid, bare=True):
        return step(HOST)
    if kind in (REAL, HOST, READ):
        return step(kind)
    if kind == LOOK:
        return step(NEUTRAL)
    if name == "find" and any(a in ("-delete", "-exec", "-execdir", "-ok") for a in args):
        tops = []
        for word in words[1:]:
            if word.value.startswith(("-", "(", "!")):
                break
            tops.append(resolve(word, cwd, context))
        zones = {context.zone(t) if t else "unknown" for t in tops or [cwd]}
        return step(SYSTEM if "system" in zones else HOST)
    if name in programs.READERS and name not in ("test", "[", "[["):
        paths = [resolve(w, cwd, context) for w in words[1:]
                 if w.value.startswith(("/", "./", "../")) or w.raw.startswith(("~", "$HOME", "${HOME}"))
                 or (not w.value.startswith("-") and os.path.lexists(os.path.join(cwd, w.value)))]
        zones = {context.zone(p) for p in paths if p}
        if zones & {"home", "own"}:
            return step(HOST)
        if "system" in zones or elevated or (name in ("ls", "find", "tree", "du") and not paths and context.zone(cwd) == "system"):
            return step(READ)
        return step(NEUTRAL)
    if name in programs.NEUTRAL or name.startswith("-") or name.endswith("]]"):
        if name in ("test", "[", "[[") and any(context.zone(resolve(w, cwd, context) or "/tmp") == "system" for w in words[1:] if w.value.startswith("/")):
            return step(READ)
        return step(READ if name in ("id", "whoami") and elevated else NEUTRAL)
    if name in programs.BUILDERS:
        if not elevated:
            return step(HOST)
        needs = missing(words, name, cwd, context, elevated)
        if name in ("make", "gmake", "ninja", "cmake", "meson") and context.hidden(cwd) and cwd not in context.brought:
            needs = [cwd]
        return step(SYSTEM, needs)
    if elevated:
        needs = missing(words, name, cwd, context, elevated)
        if needs and set(needs) == {resolve(w, cwd, context) for w in words[1:] if not w.value.startswith("-")}:
            return step(HOST)
        return step(SYSTEM, needs)
    if any((lambda p: p and context.zone(p) in ("home", "own"))(resolve(w, cwd, context)) for w in words[1:]
           if w.value.startswith(("/", "./", "../")) or w.raw.startswith(("~", "$HOME", "${HOME}"))):
        return step(HOST)
    return step(OTHER if on_path(first.value, cwd) else READ if context.is_open() else OTHER)


def resolve_text(value, cwd, context):
    class Plain:
        raw = value
    Plain.value = value
    return resolve(Plain, cwd, context)


def on_path(name, cwd):
    if "/" in name:
        return os.path.exists(os.path.join(cwd, os.path.expanduser(name)))
    folders = os.environ.get("PATH", "").split(":") + ["/usr/sbin", "/sbin", "/usr/local/sbin"]
    return any(os.access(os.path.join(folder, name), os.X_OK) for folder in folders if folder)


PACKAGE = re.compile(r"[a-z0-9][a-z0-9+.:~=*_-]*")
UNIT = re.compile(r"[A-Za-z0-9][A-Za-z0-9@._:-]*")
SAFE_APT = {"install", "reinstall", "update", "upgrade", "full-upgrade", "dist-upgrade", "remove", "purge", "autoremove", "autopurge",
            "clean", "autoclean", "list", "show", "search", "policy", "depends", "rdepends", "showpkg"}
SAFE_APT_OPTIONS = {"-y", "--yes", "--assume-yes", "-q", "-qq", "--quiet", "--no-install-recommends", "--install-recommends", "-f",
                    "--fix-broken", "--purge", "--only-upgrade", "-s", "--simulate", "--dry-run", "--installed", "--upgradable",
                    "--no-upgrade", "--reinstall", "-a", "--autoremove", "--auto-remove", "-V"}
SAFE_UNIT_VERBS = {"start", "stop", "restart", "reload", "reload-or-restart", "try-restart", "enable", "disable", "status", "show", "cat",
                   "is-active", "is-enabled", "is-failed", "list-units", "list-unit-files", "list-timers", "daemon-reload", "reset-failed"}
SAFE_UNIT_OPTIONS = {"--now", "--no-pager", "-l", "--full", "-q", "--quiet", "--all", "-a", "--failed", "--plain", "--no-legend"}
SAFE_CURL_OPTIONS = {"-s", "-S", "-f", "-i", "-I", "-v", "-L", "-sS", "-fsS", "-sf", "-sI", "-si", "-fsSL", "-sSf", "-sL", "-sSI", "-k",
                     "--silent", "--fail", "--head", "--include", "--show-error", "--verbose"}


def is_safe(name, words, cwd, context, kind):
    """Commands that may run in the copy without a separate question.

    They cannot send data out or read a private file. The copy runs as root, so
    a plain `cat` counts only when the user could read the same file anyway.
    """
    args = [w.value for w in words[1:]]
    if any(w.dynamic for w in words) or "/" in words[0].value:
        return False
    options = [a for a in args if a.startswith("-")]
    plain = [a for a in args if not a.startswith("-")]
    if name in ("apt", "apt-get", "apt-cache"):
        return bool(plain) and plain[0] in SAFE_APT and set(options) <= SAFE_APT_OPTIONS and all(PACKAGE.fullmatch(p) for p in plain[1:])
    if name == "systemctl":
        return bool(plain) and plain[0] in SAFE_UNIT_VERBS and set(options) <= SAFE_UNIT_OPTIONS and all(UNIT.fullmatch(p) for p in plain[1:])
    if name == "service":
        return not options and len(plain) == 2 and all(UNIT.fullmatch(p) for p in plain)
    if name == "dpkg":
        return kind == READ and bool(options) and options[0] in ("-l", "-L", "-s", "-S") and all(PACKAGE.fullmatch(p) or p.startswith("/") for p in plain)
    if name == "nginx":
        return args in (["-t"], ["-v"], ["-V"], ["-T"])
    if name in ("ss", "ps", "pgrep", "pidof", "which", "getent", "id", "whoami", "uname", "lsb_release"):
        return name != "getent" or "shadow" not in args and "gshadow" not in args
    if name == "command":
        return args[:1] in (["-v"], ["-V"])
    if name == "curl":
        at, urls = 0, []
        while at < len(args):
            if args[at] in ("-o", "--output") and args[at + 1:at + 2] == ["/dev/null"]:
                at += 2
            elif args[at] in ("-w", "--write-out", "-m", "--max-time", "--connect-timeout", "--retry", "--retry-delay") and not args[at + 1:at + 2][0:1] == []:
                if args[at + 1].startswith("@"):
                    return False
                at += 2
            elif args[at] in SAFE_CURL_OPTIONS:
                at += 1
            elif not args[at].startswith("-"):
                urls.append(args[at])
                at += 1
            else:
                return False
        return bool(urls) and all(re.fullmatch(r"(https?://)?(localhost|127\.0\.0\.1|\[::1\])(:\d+)?(/[^\s]*)?", u) for u in urls)
    if name in ("cat", "head", "tail", "ls", "stat", "wc", "grep"):
        if name == "grep" and any(re.match(r"-[a-zA-Z]*[rRf]|--recursive|--file|--include", o) for o in options):
            return False
        if any("*" in p or "?" in p or "[" in p for p in plain) and name != "grep":
            return False
        if name == "tail" and any(o.startswith(("-f", "-F", "--follow")) for o in options):
            return False
        for at, value in enumerate(plain):
            if name == "grep" and at == 0:
                continue
            if name in ("head", "tail") and value.isdigit():
                continue
            if not readable(os.path.normpath(os.path.join(cwd, value))):
                return False
        return True
    if name == "sleep":
        return len(args) == 1 and re.fullmatch(r"\d{1,2}(\.\d+)?s?", args[0]) is not None
    return name in ("echo", "true", "false", ":", "cd", "pwd", "sort", "uniq", "tr", "cut", "printf", "date") and \
        not any("/" in a for a in args if name in ("sort", "uniq", "cut", "date"))


def readable(path):
    """True when anyone may read the file, or it is new and exists only in the copy."""
    if any(part in path.lower() for part in ("shadow", "ssl/private", "/.ssh", "id_rsa", "id_ed25519", "secret", "password", "token", "sudoers", "credentials")):
        return False
    try:
        mode = os.stat(path).st_mode
    except FileNotFoundError:
        return True
    except OSError:
        return False
    return bool(mode & 0o004)


def read_steps(text, cwd, context, depth=0, elevated=False):
    """All Steps of a script, and the folder and offset it starts from after a leading `cd`."""
    commands = parse(text)
    steps, start, moved = [], 0, cwd
    ordered = sorted(commands, key=lambda c: c.nested)
    for at, command in enumerate(commands):
        words = command.words
        if not command.nested and words and words[0].value == "cd" and len(words) == 2 and command.after in ("&&", ";", "\n"):
            target = resolve(words[1], moved, context)
            if target:
                moved = target
                if command is ordered[0] and command.before == "":
                    start = command.end + len(command.after)
                    cwd = target
                    continue
                if context.hidden(target) and target not in context.brought:
                    steps.append(Step(HOST, "cd", why=target))
                continue
        found = describe(command, moved, context, depth)
        if elevated:
            for step in found:
                step.elevated = True
                if step.kind == OTHER:
                    step.kind = SYSTEM
        steps += found
    return steps, (cwd, start)


def decide(text, context):
    try:
        steps, (cwd, start) = read_steps(text, context.cwd, context)
    except Unclear as problem:
        if SUSPICIOUS.search(text):
            return Decision("unclear", note=str(problem))
        return Decision("host")
    except RecursionError:
        return Decision("unclear", note="too deeply nested")
    kinds = {step.kind for step in steps}
    bypass = any(name == "STUNTTUX" and word.value.split("=", 1)[1] in ("host", "off") for step in steps if step.command for name, word in step.command.assigns)
    if OWN in kinds:
        return Decision("own", steps=steps)
    if bypass:
        return Decision("real" if kinds & {SYSTEM, REAL} else "host", steps=steps, bypass=True, changes=True)
    if REAL in kinds:
        return Decision("split" if SYSTEM in kinds or HOST in kinds and len(kinds - {NEUTRAL}) > 2 else "real", steps=steps, changes=True)
    needs = sorted({path for step in steps for path in step.needs})
    if SYSTEM in kinds:
        if needs:
            return Decision("bring", steps=steps, needs=needs, changes=True)
        if HOST in kinds:
            return Decision("split", steps=steps, changes=True)
    elif not (READ in kinds and context.is_open()):
        return Decision("host", steps=steps)
    elif kinds & {HOST, OTHER}:
        return Decision("host", steps=steps, note="mixed")
    script = text[start:].strip()
    if context.uid:
        script = WHOAMI.sub(lambda _: context.user, script)
    auto = all(step.safe for step in steps if step.command) and not any(step.name == ">" for step in steps)
    return Decision("copy", script, cwd, steps, changes=SYSTEM in kinds, auto=auto)

