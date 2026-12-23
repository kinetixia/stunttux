"""Talks to the stunttux program that owns the copy."""
import json
import os
import subprocess

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CLI = os.path.join(ROOT, "cli", "stunttux")


def ask(*args, timeout=6):
    """Runs `stunttux ARGS --json`. Returns its answer, always a dict with `ok`."""
    try:
        done = subprocess.run([CLI, *args, "--json"], stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return failed("timeout", "stunttux did not answer in %d seconds" % timeout)
    except OSError as problem:
        return failed("missing", "stunttux could not start: %s" % problem)
    for text in (done.stdout, done.stderr):
        try:
            answer = json.loads(text)
        except ValueError:
            continue
        if isinstance(answer, dict):
            answer.setdefault("ok", done.returncode == 0)
            return answer
    return failed("unreadable", (done.stderr or done.stdout).strip()[-300:] or "stunttux gave no answer")


def failed(code, message):
    return {"ok": False, "error": {"code": code, "message": message}}


def reason(answer):
    error = answer.get("error")
    if isinstance(error, dict):
        return str(error.get("message") or error.get("code") or "")
    return str(error or "")
