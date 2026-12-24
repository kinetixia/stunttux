#!/usr/bin/env python3
"""Answers like cli/stunttux, but keeps the "copy" in one file. For testing the plugin alone."""
import json
import os
import subprocess
import sys

FILE = os.environ["STUNTTUX_FAKE"]
state = {"open": False, "changed": False, "reviewed": False, "fingerprint": "f0", "applied": [], "log": []}
if os.path.exists(FILE):
    with open(FILE) as handle:
        state.update(json.load(handle))
args = sys.argv[1:]
state["log"].append(args)


def done(code=0, **answer):
    with open(FILE, "w") as handle:
        json.dump(state, handle)
    if answer:
        print(json.dumps(answer))
    sys.exit(code)


def fail(code, message):
    done(1, ok=False, error={"code": code, "message": message})


verb = args[0]
if verb == "doctor":
    if state.get("broken"):
        fail("unsupported", state["broken"])
    done(ok=True)
elif verb == "status":
    state["log"].pop()
    done(ok=True, open=state["open"], id="c1" if state["open"] else None, started_at=1798070400, commands=1,
         changed=state["changed"], reviewed=state["reviewed"])
elif verb == "run":
    state.update(open=True, changed=True, reviewed=False)
    command = args[args.index("--") + 1:]
    print("[in the copy]", flush=True)
    if state.get("execute"):
        done(subprocess.run(command, check=False).returncode)
    done()
elif verb == "put":
    state.update(open=True, changed=True, reviewed=False)
    done(ok=True)
elif verb == "review":
    if "--cached" not in args:
        state.update(reviewed=True, fingerprint="f%d" % len(state["log"]))
    elif not state["reviewed"]:
        fail("not_reviewed", "nothing was reviewed")
    done(ok=True, id="c1", fingerprint=state["fingerprint"], passed=not state.get("failing"), empty=False,
         checks=[{"name": "nginx.service", "ok": True, "detail": ""}, {"name": "http://localhost/", "ok": not state.get("failing"), "detail": "answers 200"}],
         packages=[{"name": "nginx", "action": "install", "from": None, "to": "1.24.0", "manual": True},
                   {"name": "nginx-common", "action": "install", "from": None, "to": "1.24.0", "manual": False}, {"name": "libssl3", "action": "upgrade", "from": "3.0.1", "to": "3.0.2"}],
         files=[{"path": "/etc/nginx/nginx.conf", "action": "change", "diff": "-a\n+b"}], services=[{"name": "nginx", "action": "start", "because": None}, {"name": "php", "action": "restart", "because": "/etc/php.ini"}],
         users=["www-data"], groups=["web"], members=[{"user": "ann", "group": "sudo"}], left_behind=[{"what": "/var/lib/x", "why": "a database"}], warnings=["needs 12 MB\nFiles: none"])
elif verb == "apply":
    if args[args.index("--expect") + 1] != state["fingerprint"]:
        fail("changed", "the copy changed")
    state.update(open=False, changed=False)
    state["applied"].append(state["fingerprint"])
    done(ok=True, change_id="20261224-1")
elif verb == "discard":
    state.update(open=False, changed=False)
    done(ok=True)
elif verb == "history":
    done(ok=True, changes=[{"change_id": "20261224-1", "applied_at": 1798070400, "state": "applied", "packages": [{"name": "nginx"}], "files": []}])
elif verb == "undo":
    done(ok=True)
