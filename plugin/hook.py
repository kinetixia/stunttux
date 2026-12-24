#!/usr/bin/env python3
"""The hooks Claude Code calls: sends system changes to a copy and asks once before the real system changes."""
import json
import os
import shlex
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.dont_write_bytecode = True

import engine  # noqa: E402
import rules  # noqa: E402
import state  # noqa: E402
import words  # noqa: E402
from classify import NEUTRAL, OWN, SUSPICIOUS, Context, decide, resolve  # noqa: E402
from programs import LOOPBACK, REAL, SYSTEM  # noqa: E402

LONGEST = 600_000  # what Claude Code accepts for one command, in milliseconds

ABOUT = (
    "stunttux is active. Commands that change this Linux system (packages, services, users, files under /etc and similar) are "
    "redirected by a hook: they run as root in a copy of the system, and the real system stays as it is. Ordinary commands such as "
    "`sudo apt install` or `sudo systemctl` are written as usual. The copy opens by itself, has its own network and its own /tmp, and "
    "does not contain home folders. While it is open, commands that look at the system (systemctl status, curl localhost, cat /etc/...) "
    "run in the copy too, and project work stays on the real computer. The Read and Edit tools always see the real files.\n"
    "Finishing a change takes two commands, each on its own: `stunttux review` checks the copy and lists what would change "
    "(`--http URL`, `--port N` and `--command \"...\"` check what the user asked for), then `stunttux apply` moves it to the real "
    "system. The apply shows the user one permission window with the full list, so no separate question in the chat is needed.\n"
    "Also available: `stunttux put SOURCE TARGET` (bring a personal file into the copy), `stunttux status`, `stunttux discard`, "
    "`stunttux history`, `stunttux undo`."
)
MOVED = "stunttux: this ran in the copy of the system. The real system has not changed."
READ_THERE = "stunttux: this looked at the open copy, not at the real system."
MOVED_FIRST = MOVED + " When the change works, `stunttux review` and then `stunttux apply` move it to the real system."


def answer(event, **fields):
    print(json.dumps({"hookSpecificOutput": dict(hookEventName=event, **fields)}))


class Session:
    def __init__(self, data):
        self.data = data
        self.name = str(data.get("session_id") or "session")
        self.notes = state.load(self.name)
        self._status = None

    def status(self):
        if self._status is None:
            self._status = engine.ask("status")
            copy = self._status.get("id") if self._status.get("open") else None
            if copy != self.notes.get("copy"):
                if self.notes.get("copy"):
                    self.notes.update(brought=[], touched=False, asked=None)
                self.notes["copy"] = copy
        return self._status

    def is_open(self):
        return bool(self.status().get("open"))

    def save(self):
        state.save(self.name, self.notes)

    def works(self):
        """Whether this computer can make a copy at all, asked once per boot and version."""
        try:
            with open("/proc/sys/kernel/random/boot_id") as handle:
                boot = handle.read().strip()
            stamp = "%s %s" % (boot, os.stat(engine.CLI).st_mtime_ns)
        except OSError:
            stamp = ""
        known = state.load("computer")
        # A "no" is asked again soon, because the user may just have installed what was missing.
        if known.get("stamp") == stamp and (known.get("ok") or time.time() - known.get("at", 0) < 60):
            return known
        found = engine.ask("doctor", timeout=10)
        known = {"stamp": stamp, "at": time.time(), "ok": bool(found.get("ok")), "why": engine.reason(found)}
        if not known["ok"] and not known["why"]:
            missing = found.get("problems") or found.get("missing") or []
            known["why"] = "; ".join(str(m.get("message") or m) if isinstance(m, dict) else str(m) for m in missing)
        state.save("computer", known)
        return known


def session_start(session):
    state.tidy()
    known = session.works()
    if not known["ok"]:
        why = words.clean(known["why"] or "?", 300).rstrip(".") + "."
        print(json.dumps({
            "systemMessage": words.say("off", why),
            "hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext":
                                   "The stunttux plugin is installed but cannot make a copy of this system: %s System changes are not "
                                   "redirected and go straight to the real system." % why}}))
        return
    text = ABOUT
    if session.is_open():
        status = session.status()
        text += "\nA copy is already open%s%s." % (
            " since " + words.when(status["started_at"]) if status.get("started_at") else "",
            ", with changes the real system does not have yet" if status.get("changed") else "")
    session.save()
    answer("SessionStart", additionalContext=text)


def original_texts(command, decision):
    """The command as Claude wrote it, whole and in parts, for the user's own rules."""
    texts = [command.strip()]
    for step in decision.steps:
        if step.command and step.command.words:
            texts.append(" ".join(word.raw for word in step.command.words))
            texts.append(" ".join(step.argv))
    return texts


def bash(session):
    given = session.data.get("tool_input") or {}
    command = given.get("command")
    if not isinstance(command, str) or not command.strip():
        return
    project = os.environ.get("CLAUDE_PROJECT_DIR") or session.data.get("cwd")
    context = Context(session.data.get("cwd"), project=project, is_open=session.is_open, brought=session.notes.get("brought") or [])
    decision = decide(command, context)
    if decision.where == "own":
        return own(session, given, decision, context)
    if decision.where == "host":
        if decision.note == "mixed":
            answer("PreToolUse", additionalContext="stunttux: this ran on the real system, not in the open copy, because it also touches "
                   "project files. `stunttux run -- COMMAND` runs something in the copy.")
        return
    known = session.works()
    if not known["ok"]:
        if decision.changes:
            answer("PreToolUse", additionalContext="stunttux cannot make a copy here, so this ran on the real system.")
        return
    if decision.where == "real":
        if decision.bypass:
            return answer("PreToolUse", permissionDecision="ask", permissionDecisionReason=words.say("bypass"))
        names = sorted({step.name for step in decision.steps if step.kind == REAL})
        return answer("PreToolUse", permissionDecision="ask", permissionDecisionReason=words.say("real", words.some(names)))
    if decision.where == "unclear":
        return deny("stunttux could not read this command (%s), and it looks like it changes the system. Written as shorter, separate "
                    "commands it can run in the copy." % decision.note)
    if decision.where == "split":
        there = sorted({step.name for step in decision.steps if step.kind == SYSTEM and step.name != ">"} or {"the redirection"})
        return deny("stunttux runs system changes in a copy of the system that has no home folders, so they cannot share one command with "
                    "project work or with things a copy cannot show. Nothing ran. Send the part that changes the system (%s) as a command "
                    "of its own, and write its output to /tmp or nowhere." % words.some(there))
    if decision.where == "bring":
        copies = [step for step in decision.steps if step.name == "cp" and step.needs]
        if len(decision.steps) == 1 and copies and len(copies[0].command.words) in (3, 4):
            place = resolve(copies[0].command.words[-1], decision.cwd or context.cwd, context)
            return deny("Nothing ran. The stunttux copy cannot see %s. This does the same in the copy: `stunttux put %s %s`" % (
                words.some(decision.needs), shlex.quote(decision.needs[0]), shlex.quote(place)))
        path = decision.needs[0]
        target = "/tmp/" + (os.path.basename(path) or "files")
        return deny("Nothing ran. This changes the system, so it belongs in the stunttux copy, and the copy cannot see %s. Bring it in "
                    "first, for example `stunttux put %s %s`, then use %s. A file can also be put straight in its final place, such as "
                    "`stunttux put %s /etc/...`." % (words.some(decision.needs), shlex.quote(path), shlex.quote(target), target, shlex.quote(path)))
    rule = rules.verdict(original_texts(command, decision), project)
    if rule and rule[0] == "deny":
        return deny("The user's permission rule %s does not allow this command." % rule[1])
    surroundings = ["env", "DEBIAN_FRONTEND=noninteractive"]
    if context.uid:
        surroundings += ["USER=" + context.user, "LOGNAME=" + context.user, "SUDO_USER=" + context.user]
    redirected = " ".join([shlex.quote(engine.CLI), "run", "--cwd", shlex.quote(decision.cwd), "--"]
                          + [shlex.quote(word) for word in surroundings] + ["bash", "-c", shlex.quote(decision.script)])
    fields = {"updatedInput": dict(given, command=redirected, timeout=LONGEST)}
    if rule:
        fields.update(permissionDecision="ask", permissionDecisionReason=words.say("rule", words.clean(rule[1])))
    elif decision.auto:
        fields.update(permissionDecision="allow", permissionDecisionReason="Runs in the stunttux copy of the system")
    fields["additionalContext"] = READ_THERE if not decision.changes else MOVED if session.notes.get("told") else MOVED_FIRST
    if decision.changes:
        session.notes.update(told=True, touched=True, asked=None)
    session.save()
    answer("PreToolUse", **fields)


def deny(reason):
    answer("PreToolUse", permissionDecision="deny", permissionDecisionReason=reason)


def own(session, given, decision, context):
    """Commands Claude gives to stunttux itself."""
    mine = [step for step in decision.steps if step.kind == OWN]
    others = [step for step in decision.steps if step.kind != OWN and not (step.kind == NEUTRAL and step.name == ">")]
    if len(mine) != 1 or others or mine[0].command is None or mine[0].command.nested:
        return deny("A stunttux command has to be sent on its own, without other commands before or after it. Nothing ran.")
    step = mine[0]
    raw = [word for word in step.command.words]
    while raw and os.path.basename(raw[0].value) != "stunttux":
        raw = raw[1:]
    args = raw[1:]
    verb = args[0].value if args else ""
    if any(word.dynamic for word in args) and verb not in ("run", "put"):
        return deny("stunttux needs the values written out, without variables. Nothing ran.")
    values = [word.value for word in args[1:] if word.value != "--json"]

    def send(more, **fields):
        text = " ".join([shlex.quote(engine.CLI), verb] + more)
        changed = dict(given, command=text, timeout=LONGEST)
        changed.pop("run_in_background", None)
        session.save()
        answer("PreToolUse", updatedInput=changed, **fields)

    if verb == "apply":
        return apply(session, send)
    if verb == "undo":
        wanted = next((value for value in values if not value.startswith("-")), "")
        if not wanted and session.is_open() and session.status().get("changed"):
            return deny("The change is still only in the copy, so there is nothing to undo on the real system: `stunttux discard` drops it. "
                        "To undo an earlier change, name it as `stunttux undo ID`, with an ID from `stunttux history`.")
        question = words.undoing(engine.ask("history"), wanted)
        return send([shlex.quote(value) for value in values], permissionDecision="ask", permissionDecisionReason=question)
    if verb == "run":
        session.notes.update(touched=True, asked=None)
        return send([word.raw for word in args[1:]], additionalContext=MOVED if session.notes.get("told") else MOVED_FIRST)
    if verb == "put":
        files = [word for word in args[1:] if not word.value.startswith("-")]
        if len(files) != 2:
            return deny("`stunttux put` takes a source on the real system and a target in the copy. Nothing ran.")
        source, target = (resolve(word, context.cwd, context) for word in files)
        if not source or not target:
            return deny("stunttux needs the paths written out, without variables. Nothing ran.")
        session.status()
        session.notes["brought"] = (session.notes.get("brought") or [])[-200:] + [target, os.path.join(target, os.path.basename(source))]
        session.notes.update(touched=True, asked=None)
        return send([shlex.quote(source), shlex.quote(target)])
    if verb in ("install", "uninstall"):
        return send([], permissionDecision="ask", permissionDecisionReason=words.say("installer"))
    if verb not in ("status", "history", "doctor", "discard", "review", "start", "help", "version", "--help", "-h", "--version"):
        return deny("stunttux knows run, put, status, review, apply, discard, history and undo here. To run a program in the copy: "
                    "`stunttux run -- COMMAND`. Nothing ran.")
    if verb == "discard":
        session.notes.update(touched=False, asked=None, brought=[])
    local = all(LOOPBACK.search(values[at + 1]) for at, value in enumerate(values[:-1]) if value == "--http")
    quiet = "--command" not in values and not any(value.startswith("--command=") for value in values) and local
    allowed = {"permissionDecision": "allow", "permissionDecisionReason": "Does not touch the real system"} if quiet else {}
    send([shlex.quote(value) for value in values], **allowed)


def apply(session, send):
    status = session.status()
    if not status.get("ok"):
        return deny("stunttux did not answer: %s Nothing was applied." % engine.reason(status))
    if not status.get("open"):
        return deny("No copy is open, so there is nothing to apply.")
    review = engine.ask("review", "--cached")
    if not review.get("ok") or not review.get("fingerprint") or status.get("reviewed") is False:
        return deny("The copy has not been reviewed since its last command. `stunttux review` checks it, and `stunttux apply` can follow. "
                    "Nothing was applied.")
    session.notes["asked"] = str(review["fingerprint"])
    send(["--expect", shlex.quote(str(review["fingerprint"]))],
         permissionDecision="ask", permissionDecisionReason=words.consent(review))


def edit(session):
    """The file tools cannot reach into the copy, so a system file has to go through Bash."""
    path = (session.data.get("tool_input") or {}).get("file_path") or (session.data.get("tool_input") or {}).get("notebook_path")
    if not isinstance(path, str) or not path.startswith("/"):
        return
    context = Context(session.data.get("cwd"), project=os.environ.get("CLAUDE_PROJECT_DIR") or session.data.get("cwd"))
    if context.zone(os.path.realpath(path)) != "system" or not session.works()["ok"]:
        return
    deny("%s belongs to the system, and stunttux tries such changes in a copy first. Nothing was written. The same change made with a Bash "
         "command, such as `sudo tee %s <<'EOF'` or `sudo sed -i`, runs in the copy." % (words.clean(path), shlex.quote(path)))


def stop(session):
    """Nobody should be left thinking a change is done while it sits only in the copy."""
    if session.data.get("stop_hook_active") or not session.notes.get("touched") or session.notes.get("asked"):
        return
    if not session.is_open() or session.status().get("changed") is False:
        return
    session.notes["touched"] = False
    session.save()
    print(json.dumps({"decision": "block", "reason":
                      "The stunttux copy holds changes that the real system does not have yet. If they are finished and work, `stunttux review` "
                      "and then `stunttux apply` offer them to the user. If they are not wanted, `stunttux discard` drops them. If something is "
                      "still open or the user has to decide first, tell the user plainly that the change exists only in the copy."}))


def main():
    if os.environ.get("STUNTTUX", "").lower() in ("off", "host", "0") or not sys.platform.startswith("linux"):
        return
    data = json.load(sys.stdin)
    event = data.get("hook_event_name")
    if event == "PreToolUse":
        try:
            {"Bash": bash}.get(data.get("tool_name"), edit)(Session(data))
        except Exception as problem:  # A fault here must not let a system change slip through.
            print("stunttux: %r" % problem, file=sys.stderr)
            if SUSPICIOUS.search(str((data.get("tool_input") or {}).get("command") or "") + " "):
                deny("stunttux ran into a fault of its own (%s) while reading this command, so it was not run. The user can set STUNTTUX=off "
                     "to work without stunttux." % words.clean(repr(problem)))
    elif event == "SessionStart":
        session_start(Session(data))
    elif event == "Stop":
        stop(Session(data))


if __name__ == "__main__":
    main()
