"""Which services run, what changed about them, and what to repeat on the real system."""
import fnmatch
import os
import re

PROPS = "Id,Type,ActiveState,SubState,Result,InvocationID,UnitFileState,LoadState,ExecReload,ExecStart,EnvironmentFiles,WorkingDirectory,FragmentPath"
SHOW = ["systemctl", "show", "--no-pager", f"--property={PROPS}", "*.service", "*.socket"]
UP = ("active", "reloading", "activating")
OWN = ("run-*", "stunttux-*", "systemd-*", "user@*", "user-runtime-dir@*", "getty@*", "serial-getty@*",
       "console-getty*", "container-getty@*", "dbus*", "init.scope", "dm-event*", "initrd-*",
       "apt-*", "dpkg-*", "motd-*", "man-db*", "update-notifier-*", "snap-*", "polkit*", "packagekit*",
       "emergency*", "rescue*", "plymouth*")


def parse(text):
    units = {}
    for block in text.split("\n\n"):
        fields = dict(line.split("=", 1) for line in block.splitlines() if "=" in line)
        name = fields.get("Id")
        if not name or any(fnmatch.fnmatch(name, own) for own in OWN):
            continue
        reload_at = re.search(r"start_time=\[([^\]]*)\]", fields.get("ExecReload", ""))
        units[name] = {
            "type": fields.get("Type", ""), "state": fields.get("ActiveState", ""),
            "result": fields.get("Result", ""), "run": fields.get("InvocationID", ""),
            "enabled": fields.get("UnitFileState", ""), "load": fields.get("LoadState", ""),
            "reload": reload_at.group(1) if reload_at else "",
            "uses": sorted(set(re.findall(r"(?<![^\s=\[-])/[^\s;{}]+", re.sub(r"_time=\[[^\]]*\]", "", " ".join(
                fields.get(k, "") for k in ("ExecStart", "EnvironmentFiles")))))),
            "folder": fields.get("WorkingDirectory", "").lstrip("!-"), "file": fields.get("FragmentPath", "")}
    return units


# Folders in /etc that many programs share, so a change there says nothing about one service.
SHARED = {"alternatives", "apparmor.d", "apt", "bash_completion.d", "binfmt.d", "ca-certificates", "cron.d", "cron.daily",
          "cron.hourly", "cron.monthly", "cron.weekly", "dbus-1", "default", "environment.d", "gss", "init", "init.d",
          "insserv.conf.d", "ld.so.conf.d", "logcheck", "logrotate.d", "modprobe.d", "modules-load.d", "network", "opt",
          "pam.d", "polkit-1", "profile.d", "rsyslog.d", "security", "skel", "ssl", "sudoers.d", "sysctl.d", "systemd",
          "tmpfiles.d", "udev", "ufw", "update-motd.d", "X11", "xdg"}


def reads(name, unit, folders, path):
    """Does this service take its settings or its code from the changed path?"""
    stem = name.rsplit(".", 1)[0].split("@")[0]
    if path in (unit["file"], f"/etc/default/{stem}") or path.startswith(f"/etc/systemd/system/{name}.d/") or path in unit["uses"]:
        return True
    if unit["folder"] not in ("", "/", "~") and path.startswith(unit["folder"].rstrip("/") + "/"):
        return True
    parts = path.split("/")
    return parts[1] == "etc" and len(parts) > 3 and parts[2] not in SHARED and (parts[2] == stem or parts[2] in folders)


def is_up(unit):
    return bool(unit) and unit["state"] in UP


def steady(unit):
    """Services meant to keep running, not one-time jobs or helpers that quit when idle."""
    return unit["type"] != "oneshot" and unit["enabled"] not in ("static", "indirect", "transient", "")


def actions(before, now):
    out = {}
    for name in before.keys() | now.keys():
        old, new = before.get(name), now.get(name)
        if is_up(new) and not is_up(old):
            if steady(new) or name.endswith(".socket"):
                out[name] = "start"
        elif is_up(new) and is_up(old):
            if new["run"] != old["run"]:
                out[name] = "restart"
            elif new["reload"] != old["reload"]:
                out[name] = "reload"
        elif is_up(old) and not is_up(new) and steady(old):
            if new is None or new["state"] == "inactive":
                out[name] = "stop"
    return out


def combine(first, then):
    """Two rounds of actions as one."""
    out = dict(first)
    for name, action in then.items():
        pair = (out.get(name), action)
        if pair == ("start", "stop"):
            del out[name]
        elif pair[0] == "start":
            pass
        elif pair[0] == "stop" and action == "start":
            out[name] = "restart"
        elif pair[0] == "restart" and action == "reload":
            pass
        else:
            out[name] = action
    return out


def expected_up(before, todo):
    names = {n for n, u in before.items() if is_up(u) and (steady(u) or n.endswith(".socket"))}
    names |= {n for n, a in todo.items() if a in ("start", "restart")}
    return names - {n for n, a in todo.items() if a == "stop"}


def problems(before, now, todo):
    """Services that should run and don't, and services that newly fail."""
    out = []
    for name in sorted(expected_up(before, todo)):
        if not is_up(now.get(name)):
            state = now[name]["state"] if name in now else "gone"
            out.append((name, state))
    for name, unit in sorted(now.items()):
        if unit["state"] == "failed" and before.get(name, {}).get("state") != "failed" \
                and (name, "failed") not in out:
            out.append((name, "failed"))
    return out


def service_ports():
    """Ports on this system that belong to system services, not to programs the user opened."""
    sockets = {}
    for table in ("tcp", "tcp6"):
        try:
            with open(f"/proc/net/{table}") as src:
                for row in src.read().splitlines()[1:]:
                    cols = row.split()
                    if cols[3] == "0A":
                        sockets[f"socket:[{cols[9]}]"] = int(cols[1].rsplit(":", 1)[1], 16)
        except OSError:
            pass
    ports = set()
    for pid in filter(str.isdigit, os.listdir("/proc") if sockets else ()):
        try:
            with open(f"/proc/{pid}/cgroup") as src:
                place = src.read()
            if "/system.slice/" not in place or "/run-" in place or "/stunttux-" in place:
                continue
            for fd in os.listdir(f"/proc/{pid}/fd"):
                port = sockets.get(os.readlink(f"/proc/{pid}/fd/{fd}"))
                if port:
                    ports.add(port)
        except OSError:
            pass
    return ports


def listening(pid):
    """TCP ports that something listens on, seen from this process's network."""
    ports = set()
    for table in ("tcp", "tcp6"):
        try:
            with open(f"/proc/{pid}/net/{table}") as src:
                rows = src.read().splitlines()[1:]
        except OSError:
            continue
        for row in rows:
            cols = row.split()
            if len(cols) > 3 and cols[3] == "0A":
                ports.add(int(cols[1].rsplit(":", 1)[1], 16))
    return ports
