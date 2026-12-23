"""Small notes per Claude Code session, readable only by the user."""
import json
import os
import re
import tempfile
import time

KEEP_DAYS = 14


def folder():
    base = os.environ.get("CLAUDE_PLUGIN_DATA") or os.path.join(
        os.environ.get("XDG_STATE_HOME") or os.path.expanduser("~/.local/state"), "stunttux", "claude")
    os.makedirs(base, mode=0o700, exist_ok=True)
    return base


def path_of(name):
    return os.path.join(folder(), re.sub(r"[^A-Za-z0-9_-]", "_", name)[:80] + ".json")


def load(name):
    try:
        with open(path_of(name), encoding="utf-8") as handle:
            data = json.load(handle)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save(name, data):
    try:
        target = path_of(name)
        handle, temporary = tempfile.mkstemp(dir=os.path.dirname(target))
        with os.fdopen(handle, "w", encoding="utf-8") as out:
            json.dump(data, out)
        os.replace(temporary, target)
    except OSError:
        pass  # Without notes the plugin only repeats itself more often.


def tidy():
    oldest = time.time() - KEEP_DAYS * 86400
    try:
        with os.scandir(folder()) as entries:
            for entry in entries:
                if entry.name.endswith(".json") and entry.stat().st_mtime < oldest:
                    os.remove(entry.path)
    except OSError:
        pass
