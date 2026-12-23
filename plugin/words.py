"""What a person reads in the permission window, in English or Polish."""
import os
import re

ENGLISH = {
    "title": "stunttux: this worked in the copy of your system. Move it to the real one?",
    "title_failed": "stunttux: something FAILED in the copy of your system. Move the change to the real one anyway?",
    "install": "Installs", "remove": "Removes", "upgrade": "Upgrades", "downgrade": "Downgrades",
    "add": "New files", "change": "Changes files", "delete": "Deletes files",
    "users": "New or changed users", "services": "Services",
    "start": "start", "restart": "restart", "reload": "reload", "stop": "stop",
    "checked": "Checked in the copy: %d of %d passed", "unchecked": "Nothing was checked in the copy.",
    "failed": "FAILED", "left": "Will NOT be carried over", "warning": "Note",
    "nothing": "No changes were found in the copy.",
    "undo": "You can take it back later: just say \"undo it\".",
    "more": "and %d more",
    "undo_title": "stunttux: put your real system back to how it was before this change?",
    "undo_last": "stunttux: take back the last change on your real system?",
    "real": "stunttux: a copy cannot show this (%s), so it would run on your REAL system right away.",
    "bypass": "stunttux: this skips the copy and changes your REAL system right away. stunttux will not be able to undo it.",
    "rule": "Your own rule %s asks about this command. It would run in the copy of your system.",
    "off": "stunttux is not active here: %s Changes to the system go straight to the real one.",
}
POLISH = {
    "title": "stunttux: to zadziałało w kopii Twojego systemu. Przenieść do prawdziwego?",
    "title_failed": "stunttux: w kopii Twojego systemu coś NIE DZIAŁA. Mimo to przenieść zmianę do prawdziwego?",
    "install": "Instaluje", "remove": "Usuwa", "upgrade": "Aktualizuje", "downgrade": "Cofa do starszej wersji",
    "add": "Nowe pliki", "change": "Zmienia pliki", "delete": "Usuwa pliki",
    "users": "Nowi lub zmienieni użytkownicy", "services": "Usługi",
    "start": "uruchomienie", "restart": "ponowne uruchomienie", "reload": "przeładowanie", "stop": "zatrzymanie",
    "checked": "Sprawdzone w kopii: %d z %d działa", "unchecked": "W kopii nic nie zostało sprawdzone.",
    "failed": "NIE DZIAŁA", "left": "NIE zostanie przeniesione", "warning": "Uwaga",
    "nothing": "W kopii nie ma żadnych zmian.",
    "undo": "Możesz to potem cofnąć: napisz po prostu \"cofnij to\".",
    "more": "i jeszcze %d",
    "undo_title": "stunttux: przywrócić prawdziwy system do stanu sprzed tej zmiany?",
    "undo_last": "stunttux: cofnąć ostatnią zmianę w prawdziwym systemie?",
    "real": "stunttux: tego nie da się wypróbować w kopii (%s), więc wykona się od razu na PRAWDZIWYM systemie.",
    "bypass": "stunttux: to omija kopię i od razu zmienia PRAWDZIWY system. stunttux nie będzie umiał tego cofnąć.",
    "rule": "Twoja reguła %s każe pytać o to polecenie. Wykona się w kopii Twojego systemu.",
    "off": "stunttux tu nie działa: %s Zmiany systemu trafiają od razu do prawdziwego.",
}
SHOWN = 6


def language():
    for name in ("LC_ALL", "LC_MESSAGES", "LANG"):
        value = os.environ.get(name)
        if value:
            return POLISH if value.lower().startswith("pl") else ENGLISH
    return ENGLISH


def say(key, *values):
    text = language()[key]
    return text % values if values else text


def clean(value, limit=160):
    """Names come out of the copy, so they must not be able to fake lines of the window."""
    text = re.sub(r"\s+", " ", str(value))
    text = "".join(char if char.isprintable() else "?" for char in text).strip()
    return text if len(text) <= limit else text[:limit - 1] + "…"


def some(items):
    items = [clean(item, 80) for item in items]
    text = ", ".join(items[:SHOWN])
    return text + (", " + say("more", len(items) - SHOWN) if len(items) > SHOWN else "")


def rows(review, key):
    value = review.get(key)
    return [row for row in value if isinstance(row, dict)] if isinstance(value, list) else []


def consent(review):
    """The one question: everything that would change on the real system."""
    checks = rows(review, "checks")
    broken = [check for check in checks if not check.get("ok")]
    bad = bool(broken) or review.get("passed") is False
    lines = [say("title_failed" if bad else "title")]
    for check in broken[:SHOWN]:
        detail = clean(check.get("detail") or "")
        lines.append("%s: %s%s" % (say("failed"), clean(check.get("name")), " (%s)" % detail if detail else ""))
    changes = len(lines)
    packages = rows(review, "packages")
    for action in ("remove", "downgrade", "install", "upgrade"):
        names = []
        for package in packages:
            if package.get("action") == action:
                version = ""
                if action in ("upgrade", "downgrade") and package.get("from") and package.get("to"):
                    version = " %s → %s" % (package["from"], package["to"])
                names.append("%s%s" % (package.get("name"), version))
        if names:
            lines.append("%s: %s" % (say(action), some(names)))
    files = rows(review, "files")
    for action in ("delete", "change", "add"):
        names = [row.get("path") for row in files if row.get("action") == action]
        if names:
            lines.append("%s: %s" % (say(action), some(names)))
    services = ["%s (%s)" % (clean(row.get("name"), 60), say(row["action"]) if row.get("action") in ("start", "restart", "reload", "stop") else clean(row.get("action")))
                for row in rows(review, "services")]
    if services:
        lines.append("%s: %s" % (say("services"), some(services)))
    users = [user if isinstance(user, str) else user.get("name") for user in review.get("users") or []]
    if users:
        lines.append("%s: %s" % (say("users"), some(users)))
    if len(lines) == changes:
        lines.append(say("nothing"))
    lines.append(say("checked", len(checks) - len(broken), len(checks)) if checks else say("unchecked"))
    for row in rows(review, "left_behind")[:SHOWN]:
        lines.append("%s: %s (%s)" % (say("left"), clean(row.get("what")), clean(row.get("why") or row.get("reason") or "")))
    for warning in (review.get("warnings") or [])[:SHOWN]:
        lines.append("%s: %s" % (say("warning"), clean(warning)))
    lines.append(say("undo"))
    return "\n".join(lines)


def undoing(history, wanted):
    """The question before an undo, with what the change had done."""
    entries = history.get("changes") or history.get("history") or history.get("entries") or []
    entries = [entry for entry in entries if isinstance(entry, dict)]
    match = [entry for entry in entries if wanted and wanted in (entry.get("change_id"), entry.get("id"))]
    if not match:
        return say("undo_title") if wanted else say("undo_last")
    entry = match[0]
    lines = [say("undo_title")]
    for key in ("applied_at", "at", "created_at", "summary", "title"):
        if entry.get(key):
            lines.append(clean(entry[key]))
    names = [row.get("name") if isinstance(row, dict) else row for row in entry.get("packages") or []]
    if names:
        lines.append(some(names))
    paths = [row.get("path") if isinstance(row, dict) else row for row in entry.get("files") or []]
    if paths:
        lines.append(some(paths))
    return "\n".join(lines)
