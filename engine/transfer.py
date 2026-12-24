"""Moves a checked change to the real system, and takes it back."""
import os
import shutil
import subprocess
import time

from . import packages, services
from . import plan as plans
from .util import CHANGES, HISTORY, RUN, Fail, describe, read_json, sh, which, write_json

POLICY = "/usr/sbin/policy-rc.d"
MOVING = RUN + "/moving"
# Holds only while the move is alive, so a crash can't leave the system unable to start services.
POLICY_TEXT = f"""#!/bin/sh
# stunttux: services are started once all files are in place
kill -0 "$(cat {MOVING} 2>/dev/null)" 2>/dev/null || exit 0
[ "$2" = stop ] && exit 0
exit 101
"""


def merge(current, base, new):
    """Three-way merge of small text files. None when the same lines were changed."""
    for path in (current, base, new):
        if os.path.getsize(path) > 4 << 20:
            return None
        with open(path, "rb") as src:
            if b"\0" in src.read():
                return None
    done = subprocess.run([which("diff3") or "diff3", "-m", current, base, new], stdin=subprocess.DEVNULL,
                          capture_output=True, timeout=60)
    return done.stdout if done.returncode == 0 else None


def same(a, b):
    keys = ("type", "sum", "mode", "uid", "gid")
    return a == b or bool(a and b and all(a[k] == b[k] for k in keys))


def file_steps(changes, before_of, content_of, owners, since=None):
    """Decide per file what to write. Returns (steps, conflicts) and touches nothing."""
    steps, conflicts = [], []
    for path, change in changes.items():
        now, before, after = describe(path), change["before"], change["after"]
        parent = os.path.dirname(path)
        if os.path.realpath(parent) != parent and os.path.exists(parent):
            conflicts.append({"path": path, "why": "its folder is now a link to another place"})
            continue
        uid, gid = owners.of(after) if after else (0, 0)
        if same(now, after and {**after, "uid": uid, "gid": gid}):
            continue
        base = before_of(path)
        if base is None and since and now and now["type"] != "dir" and os.lstat(path).st_ctime > since:
            conflicts.append({"path": path, "why": "it was changed on the real system in the meantime"})
            continue
        if same(now, before) or (before is None and now is None):
            steps.append({"path": path, "to": after, "source": content_of(path, change)})
            continue
        kinds = {d["type"] if d else None for d in (now, before, after)}
        if kinds == {"dir"}:
            steps.append({"path": path, "to": after, "source": None})
            continue
        if kinds == {"file"} and base:
            merged = merge(path, base, content_of(path, change))
            if merged is not None:
                mode = after["mode"] if after["mode"] != before["mode"] else now["mode"]
                steps.append({"path": path, "to": {**after, "mode": mode}, "text": merged, "merged": True})
                continue
        if after is None and now is None:
            continue
        conflicts.append({"path": path, "why": "the same lines were changed on the real system in the meantime"
                          if kinds == {"file"} else "it was changed on the real system in the meantime"})
    return steps, conflicts


class Owners:
    """Translates user and group numbers of the copy to the ones on this system."""

    def __init__(self, ids=None):
        self.ids = ids
        self.users = self._names("/etc/passwd")
        self.groups = self._names("/etc/group")

    @staticmethod
    def _names(path):
        with open(path, errors="replace") as src:
            return {c[0]: int(c[2]) for c in (line.split(":") for line in src) if len(c) > 2 and c[2].isdigit()}

    def of(self, info):
        if not self.ids:
            return info["uid"], info["gid"]
        user = self.ids["users"].get(str(info["uid"]))
        group = self.ids["groups"].get(str(info["gid"]))
        return self.users.get(user, info["uid"]), self.groups.get(group, info["gid"])


def write_files(steps, owners):
    removed = [s for s in steps if s["to"] is None]
    for step in sorted((s for s in steps if s["to"]), key=lambda s: s["path"]):
        path, info = step["path"], step["to"]
        uid, gid = owners.of(info)
        there = describe(path)
        if there and there["type"] == "dir" and info["type"] != "dir":
            shutil.rmtree(path)
        elif there and there["type"] != "dir" and info["type"] == "dir":
            os.unlink(path)
        if info["type"] == "dir":
            os.makedirs(path, exist_ok=True)
            os.chown(path, uid, gid)
            os.chmod(path, info["mode"])
            continue
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = f"{os.path.dirname(path)}/.stunttux-{os.getpid()}.tmp"
        if os.path.lexists(tmp):
            os.unlink(tmp)
        if info["type"] == "link":
            os.symlink(info["sum"], tmp)
            os.lchown(tmp, uid, gid)
        else:
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "wb") as out:
                if "text" in step:
                    out.write(step["text"])
                else:
                    with open(step["source"], "rb") as src:
                        shutil.copyfileobj(src, out)
                os.fchown(fd, uid, gid)
                os.fchmod(fd, info["mode"])
                out.flush()
                os.fsync(fd)
        os.replace(tmp, path)
    for step in sorted(removed, key=lambda s: s["path"], reverse=True):
        there = describe(step["path"])
        if there and there["type"] == "dir":
            try:
                os.rmdir(step["path"])
            except OSError:
                pass  # something else lives there now
        elif there:
            os.unlink(step["path"])


def add_accounts(people):
    made = {"users": [], "groups": [], "members": []}
    with open("/etc/group") as src:
        groups = {line.split(":")[0]: line.rstrip("\n").split(":") for line in src}
    with open("/etc/passwd") as src:
        users = {line.split(":")[0]: line.split(":")[2] for line in src}
    taken = {c[2] for c in groups.values()}
    for group in people["groups"]:
        if group["name"] not in groups:
            number = [] if str(group["gid"]) in taken else ["-g", str(group["gid"])]
            sh(["groupadd", *number, group["name"]], check=True)
            made["groups"].append(group["name"])
    for user in people["users"]:
        if user["name"] not in users:
            number = [] if str(user["uid"]) in users.values() else ["-u", str(user["uid"])]
            home = user["home"].startswith("/home/") and not os.path.exists(user["home"])
            sh(["useradd", *number, "-g", user["group"], "-c", user["comment"], "-d", user["home"],
                "-s", user["shell"], "-m" if home else "-M", user["name"]], check=True)
            subprocess.run([which("chpasswd"), "-e"], input=f"{user['name']}:{user['secret']}\n", text=True, check=True,
                           capture_output=True)
            made["users"].append(user["name"])
    for user, group in people["members"]:
        members = groups.get(group, ["", "", "", ""])[3].split(",")
        if user not in members:
            sh(["gpasswd", "-a", user, group], check=True)
            made["members"].append([user, group])
    return made


def drop_accounts(made):
    for user, group in made["members"]:
        sh(["gpasswd", "-d", user, group])
    for user in made["users"]:
        sh(["userdel", user])
    for group in made["groups"]:
        sh(["groupdel", group])


def live_services():
    return services.parse(sh(services.SHOW).stdout)


def run_services(todo):
    sh(["systemctl", "daemon-reload"])
    for action in ("stop", "reload", "restart", "start"):
        names = sorted(n for n, a in todo.items() if a == action)
        for name in sorted(names, key=lambda n: not n.endswith(".socket")):
            sh(["systemctl", action, name], timeout=180)


def verify(before, todo, ports_before, wait=20):
    """Problems on the real system that were not there before."""
    end = time.monotonic() + wait
    calm = 0
    while True:
        found = [f"{n}: {s}" for n, s in services.problems(before, live_services(), todo)]
        stopped = any(a in ("stop", "restart") for a in todo.values())
        if not stopped:
            found += [f"port {p}: closed" for p in sorted(ports_before - services.service_ports()) if p < 32768]
        calm = 0 if found else calm + 1
        if calm >= 3 or time.monotonic() > end:
            return found
        time.sleep(0.7)


class NoStarts:
    """Holds back service starts while packages are being installed."""

    def __enter__(self):
        with open(MOVING, "w") as out:
            out.write(str(os.getpid()))
        self.ours = not os.path.lexists(POLICY) or _is_ours(POLICY)
        if self.ours:
            with open(POLICY, "w") as out:
                out.write(POLICY_TEXT)
            os.chmod(POLICY, 0o755)

    def __exit__(self, *_):
        if self.ours and os.path.lexists(POLICY):
            os.unlink(POLICY)
        os.unlink(MOVING)


def _is_ours(path):
    with open(path, errors="replace") as src:
        return "# stunttux:" in src.read(200)


def snapshot_config(folder):
    os.makedirs(folder)
    sh(["cp", "-a", "--reflink=auto", "/etc", f"{folder}/etc"], check=True)
    sh(["cp", "-a", "/var/lib/dpkg/alternatives", f"{folder}/dpkg-alternatives"], check=True)


def config_changes(old, new):
    """Everything that differs between two config snapshots, as {path: {before, after}}."""
    out = {}
    for top, name in (("/etc", "etc"), ("/var/lib/dpkg/alternatives", "dpkg-alternatives")):
        seen = set()
        for side in (old, new):
            for folder, dirs, files in os.walk(f"{side}/{name}"):
                for entry in dirs + files:
                    seen.add(os.path.join(folder, entry)[len(f"{side}/{name}"):])
        for inner in seen:
            if plans.ignored(top + inner, undoing=True):
                continue
            before, after = describe(f"{old}/{name}{inner}"), describe(f"{new}/{name}{inner}")
            if before != after:
                out[top + inner] = {"before": before, "after": after}
    return out


def saved(folder, side, path):
    """Where a saved version of a file lives inside a change folder."""
    for top, name in (("/etc/", "etc/"), ("/var/lib/dpkg/alternatives/", "dpkg-alternatives/")):
        if path.startswith(top):
            return f"{folder}/{side}/{name}{path[len(top):]}"
    return f"{folder}/{side}/other{path}"


def keep(folder, side, path):
    info = describe(path)
    if info and info["type"] in ("file", "link"):
        target = saved(folder, side, path)
        os.makedirs(os.path.dirname(target), exist_ok=True)
        shutil.copy2(path, target, follow_symlinks=False)
        os.lchown(target, info["uid"], info["gid"])


def free_bytes(path):
    st = os.statvfs(path)
    return st.f_bavail * st.f_frsize


def apply(box_folder, plan, since, say=lambda text: None):
    if plan["missing"]:
        raise Fail("missing_packages", "These packages can't be installed again exactly as in the copy: "
                   + ", ".join(plan["missing"]))
    old = packages.installed(f"{box_folder}/base/status")
    live = packages.installed()
    clash = [{"path": f"package {c['name'].split(':')[0]}", "why": "its version changed on the real system in the meantime"}
             for c in plan["packages"] if live.get(c["name"]) != old.get(c["name"]) and live.get(c["name"]) != c["to"]]
    config = {p: c for p, c in plan["files"].items() if plans.base_path(box_folder, p)}
    other = {p: c for p, c in plan["files"].items() if p not in config}
    content = lambda path, change: change["full"]  # noqa: E731
    first, bad = file_steps(plan["files"], lambda p: plans.base_path(box_folder, p), content,
                            Owners(plan["accounts"]["ids"]), since)
    clash += bad
    if clash:
        raise Fail("conflict", "Something was changed on the real system in the meantime. Nothing was touched.",
                   conflicts=clash)

    change_id = time.strftime("%Y%m%d-%H%M%S")
    folder = f"{CHANGES}/{change_id}"
    os.makedirs(folder, 0o700)
    todo = [c for c in plan["packages"] if live.get(c["name"]) != c["to"]]
    record = {"id": change_id, "at": time.time(), "packages": todo, "purged": plan["purged"],
              "asked": plan["asked"],
              "auto": plan["auto"], "manual": plan["manual"], "services": plan["services"], "other": {},
              "accounts": {"users": [], "groups": [], "members": []}, "state": "saving"}
    before, ports = live_services(), services.service_ports()
    record["was_up"] = sorted(n for n, u in before.items() if services.is_up(u))
    say("saving")
    try:
        snapshot_config(f"{folder}/before")
        os.makedirs(f"{folder}/debs")
        for change in todo:
            if change["from"]:
                packages.repack(change["name"], f"{folder}/debs")
        for path in other:
            keep(folder, "before", path)
            record["other"][path] = {"before": describe(path), "after": None}
    except BaseException:  # nothing was touched yet, so there is nothing to put back
        shutil.rmtree(folder, ignore_errors=True)
        raise
    record["state"] = "applying"
    write_json(f"{folder}/record.json", record)
    try:
        if todo:
            say("packages")
            with NoStarts():
                packages.change([plan["debs"][c["name"]] for c in todo if c["to"]],
                                [c["name"] for c in todo if not c["to"] and c["name"] not in plan["purged"]],
                                [c["name"] for c in todo if not c["to"] and c["name"] in plan["purged"]])
        packages.set_marks(plan["auto"], plan["manual"])
        say("files")
        record["accounts"] = add_accounts(plan["accounts"])
        steps = [s for s in _refresh(first, plan["files"], content)]
        write_files(steps, Owners(plan["accounts"]["ids"]))
        if any(p.startswith(("/usr/local/lib", "/etc/ld.so")) for p in plan["files"]):
            sh(["ldconfig"])
        snapshot_config(f"{folder}/after")
        for path in other:
            record["other"][path]["after"] = describe(path)
            keep(folder, "after", path)
        write_json(f"{folder}/record.json", record)
        say("services")
        run_services(plan["services"])
        found = verify(before, plan["services"], ports)
        if found:
            raise Fail("unhealthy", "; ".join(found))
    except Exception as err:
        say("rollback")
        reason = err.message if isinstance(err, Fail) else str(err)
        shutil.rmtree(f"{folder}/after", ignore_errors=True)
        snapshot_config(f"{folder}/after")
        for path in other:
            record["other"][path]["after"] = describe(path)
            keep(folder, "after", path)
        write_json(f"{folder}/record.json", record)
        left = _take_back(folder, record, partial=True)
        extra = {"still_wrong": left} if left else {}
        write_json(f"{folder}/record.json", {**record, "state": "rolled_back"})
        raise Fail("rolled_back", f"It did not work on the real system, so everything was put back. Reason: {reason}",
                   **extra)
    record["state"] = "applied"
    write_json(f"{folder}/record.json", record)
    return record


def _refresh(steps, changes, content):
    """After packages were installed, write every planned file whose content is not there yet."""
    decided = {s["path"]: s for s in steps}
    for path, change in changes.items():
        step = decided.get(path)
        if step is None:
            # It already matched before. Only a package could have changed it since.
            step = {"path": path, "to": change["after"], "source": content(path, change)}
        yield step


def undo(change_id, say=lambda text: None):
    history = read_json(HISTORY, [])
    if change_id is None:
        change_id = next((h["change_id"] for h in reversed(history) if h["state"] in ("applied", "applying")), None)
    folder = f"{CHANGES}/{change_id}"
    record = read_json(f"{folder}/record.json") if change_id and "/" not in str(change_id) else None
    if not record or record["state"] not in ("applied", "applying"):
        raise Fail("nothing_to_undo", "There is no applied change to undo.")
    if record["state"] == "applying":  # the computer stopped in the middle, so nothing is certain
        shutil.rmtree(f"{folder}/after", ignore_errors=True)
        snapshot_config(f"{folder}/after")
        for path in record["other"]:
            record["other"][path]["after"] = describe(path)
            keep(folder, "after", path)
    left = _take_back(folder, record, partial=record["state"] == "applying", say=say)
    record["state"] = "undone"
    write_json(f"{folder}/record.json", record)
    return record, left


def _take_back(folder, record, partial=False, say=lambda text: None):
    live = packages.present() if partial else packages.installed()
    clash = []
    for change in record["packages"]:
        if not partial and live.get(change["name"]) != change["to"]:
            clash.append({"path": f"package {change['name'].split(':')[0]}", "why": "its version changed after this change"})
    changes = {p: {"before": c["after"], "after": c["before"]}
               for p, c in {**config_changes(f"{folder}/before", f"{folder}/after"), **record["other"]}.items()
               if c["before"] != c["after"]}
    base = lambda path: saved(folder, "after", path)  # noqa: E731
    content = lambda path, change: saved(folder, "before", path)  # noqa: E731
    steps, bad = file_steps(changes, base, content, Owners())
    clash += bad
    if clash and not partial:
        raise Fail("conflict", "You changed the same things after this change. Nothing was touched.", conflicts=clash)

    new_now = live_services()
    was_up = set(record["was_up"])
    sh(["systemctl", "stop", *[n for n, a in record["services"].items() if a in ("start", "restart") and n not in was_up]]
       or ["true"]) if record["services"] else None
    left = []
    todo = [c for c in record["packages"]
            if (live[c["name"]] != c["from"] or c["from"] is None if c["name"] in live else c["from"])]
    if todo:
        say("packages")
        install = [f"{folder}/debs/{packages.deb_name(c['name'], c['from'])}" for c in todo if c["from"]]
        gone = [c["name"] for c in todo if not c["from"]]
        purge = [n for n in gone if packages.purge_is_safe(n)]
        kept = [n for n in gone if n not in purge]
        try:
            with NoStarts():
                (packages.force if partial else packages.change)(install, kept, purge)
        except Fail as err:
            left.append(err.message)
        left += [f"{n.split(':')[0]}: its data was kept" for n in kept]
        for n in kept:  # its settings stay with it, or a later install would come without them
            stem = n.split(":")[0]
            confs = sh(["dpkg-query", "-W", "-f=${Conffiles}", n]).stdout.split()
            steps = [s for s in steps if s["path"] not in confs]
            left += [f"{stem}: settings kept"] if any(c.startswith("/etc") for c in confs) else []
    packages.set_marks(record["manual"], [n for n in record["auto"] if n in packages.installed()])
    say("files")
    write_files(steps, Owners())
    drop_accounts(record["accounts"])
    say("services")
    reverse = {n: "restart" for n, a in record["services"].items() if n in was_up}
    reverse.update({n: "start" for n in was_up if not services.is_up(new_now.get(n)) and services.steady(
        new_now.get(n, {"type": "", "enabled": "enabled"}))})
    run_services(reverse)
    now = live_services()
    for name in sorted(reverse):
        if not services.is_up(now.get(name)):
            left.append(f"{name} does not run")
    return left
