#!/usr/bin/env python3
"""Runs the installed Claude Code with this plugin. The model and the engine are stand-ins, the hooks and windows are real.

Usage: python3 tests/plugin/real_claude.py
"""
import json
import os
import shutil
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from fake_claude import Session  # noqa: E402
from test_hook import make_plugin  # noqa: E402

PLAN = [
    ("Bash", {"command": "sudo apt install -y nginx", "description": "Install nginx"}),
    "Done.",  # tries to stop too early
    ("Bash", {"command": "stunttux review --http http://localhost/", "description": "Check"}),
    ("Bash", {"command": "stunttux apply", "description": "Apply"}),
    ("Bash", {"command": "echo project", "description": "Project"}),
    ("Edit", {"file_path": "/etc/hosts", "old_string": "localhost", "new_string": "x"}),
    "nginx works.",
]


def run(mode, yes):
    top = tempfile.mkdtemp(prefix="stunttux-real-")
    try:
        fake = os.path.join(top, "fake.json")
        session = Session(make_plugin(top), PLAN, mode=mode, answer=lambda request: yes, env={"STUNTTUX_FAKE": fake, "LANG": "en_US.UTF-8"}).run("Install a web server")
        with open(fake) as handle:
            return session, json.load(handle)
    finally:
        shutil.rmtree(top, ignore_errors=True)


def main():
    for mode in ("default", "acceptEdits", "bypassPermissions", "dontAsk", "auto"):
        for yes in (True, False):
            session, fake = run(mode, yes)
            results = session.results
            context = "%s, answer %s\n%s\n%s" % (mode, yes, results, session.output[-2000:])
            assert "stunttux is active" in session.seen, "no context at the start: " + context
            assert "[in the copy]" in results[0][1], "the install did not reach the copy: " + context
            assert "real system does not have yet" in session.seen, "stopping early went unnoticed: " + context
            questions = [request.get("decision_reason", "") for request in session.asked]
            assert len(questions) == 1 and "Installs: nginx" in questions[0], "expected exactly one question: %s\n%s" % (questions, context)
            assert len(fake["applied"]) == int(yes), "the answer was not followed: " + context
            if yes:
                assert results[3][1].strip() == "project" and results[4][0], context
            print("ok  %-18s answer %-3s one question, applied %d" % (mode, "yes" if yes else "no", len(fake["applied"])))
    print("\n" + questions[0])


if __name__ == "__main__":
    main()
