"""Paths, errors and small helpers shared by the whole engine."""
import ctypes
import hashlib
import json
import os
import stat
import subprocess

RUN = "/run/stunttux"
LIB = "/var/lib/stunttux"
SOCK = RUN + "/keeper.sock"
STATUS = RUN + "/status.json"
REVIEW = RUN + "/review.json"
CHANGES = LIB + "/changes"
HISTORY = LIB + "/history.json"

CLEAN_ENV = {
    "PATH": "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin",
    "LC_ALL": "C.UTF-8",
    "HOME": "/root",
}


class Fail(Exception):
    """An error with a stable code that callers can act on."""

    def __init__(self, code, message, **extra):
        super().__init__(message)
        self.code = code
        self.message = message
        self.extra = extra

    def as_dict(self):
        return {"code": self.code, "message": self.message, **self.extra}


def sh(argv, check=False, timeout=600, env=None, cwd="/", **kw):
    """Run a host command and return the CompletedProcess with text output."""
    done = subprocess.run(
        argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        text=True, errors="replace", timeout=timeout, cwd=cwd, env={**CLEAN_ENV, **(env or {})}, **kw)
    if check and done.returncode:
        tail = "\n".join((done.stderr or done.stdout).strip().splitlines()[-12:])
        raise Fail("command_failed", f"{' '.join(argv[:4])}: {tail}")
    return done


def which(name):
    for folder in CLEAN_ENV["PATH"].split(":"):
        path = os.path.join(folder, name)
        if os.access(path, os.X_OK) and os.path.isfile(path):
            return path
    return None


def write_json(path, data, uid=None, mode=0o600):
    tmp = f"{path}.{os.getpid()}.tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode)
    with os.fdopen(fd, "w") as out:
        json.dump(data, out, ensure_ascii=False)
        if uid is not None:
            os.fchown(out.fileno(), uid, -1)
    os.replace(tmp, path)


def read_json(path, default=None):
    try:
        with open(path) as src:
            return json.load(src)
    except (FileNotFoundError, ValueError, PermissionError):
        return default


_libc = ctypes.CDLL(None, use_errno=True)


def _checked(result, what):
    if result != 0:
        err = ctypes.get_errno()
        raise OSError(err, f"{what}: {os.strerror(err)}")


def unshare_mounts():
    _checked(_libc.unshare(0x00020000), "unshare")
    mount(None, "/", None, 0x4000 | 0x80000)  # MS_REC | MS_SLAVE


def mount(source, target, fstype, flags=0, data=None):
    enc = lambda v: None if v is None else os.fsencode(v)  # noqa: E731
    _checked(_libc.mount(enc(source), enc(target), enc(fstype), ctypes.c_ulong(flags), enc(data)),
             f"mount {target}")


def describe(path):
    """What is at this path, without following links. None when nothing is there."""
    try:
        st = os.lstat(path)
    except (FileNotFoundError, NotADirectoryError):
        return None
    out = {"mode": stat.S_IMODE(st.st_mode), "uid": st.st_uid, "gid": st.st_gid}
    if stat.S_ISREG(st.st_mode):
        out["type"], out["sum"], out["size"] = "file", file_sum(path), st.st_size
    elif stat.S_ISLNK(st.st_mode):
        out["type"], out["sum"], out["mode"] = "link", os.readlink(path), 0o777
    elif stat.S_ISDIR(st.st_mode):
        out["type"], out["sum"] = "dir", ""
    else:
        out["type"], out["sum"] = "special", ""
    return out


def file_sum(path):
    digest = hashlib.sha256()
    with open(path, "rb") as src:
        while chunk := src.read(1 << 20):
            digest.update(chunk)
    return digest.hexdigest()


def digest_of(data):
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()[:24]
