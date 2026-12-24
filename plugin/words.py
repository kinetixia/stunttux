"""What a person reads in the permission window, in English or Polish."""
import os
import re
import time

ENGLISH = {
    "title": "stunttux: this worked in the copy of your system. Move it to the real one?",
    "title_failed": "stunttux: something FAILED in the copy of your system. Move the change to the real one anyway?",
    "install": "Installs", "remove": "Removes", "upgrade": "Upgrades", "downgrade": "Downgrades",
    "add": "New files", "change": "Changes files", "delete": "Deletes files",
    "needed": "+ %d needed for it",
    "rights": "Unusual file rights", "marks": "Marks packages as kept or no longer needed",
    "users": "New users", "groups": "New groups", "members": "Gives a user the rights of a group", "services": "Services",
    "start": "start", "restart": "restart", "reload": "reload", "stop": "stop",
    "checked": "Checked in the copy: %d of %d passed", "unchecked": "Nothing was checked in the copy.",
    "failed": "FAILED", "left": "Will NOT be carried over", "warning": "Note",
    "nothing": "No changes were found in the copy.",
    "undo": "You can take it back later: just say \"undo it\".",
    "more": "and %d more",
    "undo_title": "stunttux: put your real system back to how it was before this change?",
    "undo_last": "stunttux: take back the last change on your real system?",
    "had_packages": "Programs in that change", "had_files": "Files in that change",
    "installer": "stunttux: this puts the stunttux command into /usr/local on your REAL system, or takes it out.",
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
    "needed": "+ %d potrzebnych do tego",
    "rights": "Nietypowe prawa plików", "marks": "Oznacza pakiety jako potrzebne lub zbędne",
    "users": "Nowi użytkownicy", "groups": "Nowe grupy", "members": "Daje użytkownikowi prawa grupy", "services": "Usługi",
    "start": "uruchomienie", "restart": "ponowne uruchomienie", "reload": "przeładowanie", "stop": "zatrzymanie",
    "checked": "Sprawdzone w kopii: %d z %d działa", "unchecked": "W kopii nic nie zostało sprawdzone.",
    "failed": "NIE DZIAŁA", "left": "NIE zostanie przeniesione", "warning": "Uwaga",
    "nothing": "W kopii nie ma żadnych zmian.",
    "undo": "Możesz to potem cofnąć: napisz po prostu \"cofnij to\".",
    "more": "i jeszcze %d",
    "undo_title": "stunttux: przywrócić prawdziwy system do stanu sprzed tej zmiany?",
    "undo_last": "stunttux: cofnąć ostatnią zmianę w prawdziwym systemie?",
    "had_packages": "Programy w tej zmianie", "had_files": "Pliki w tej zmianie",
    "installer": "stunttux: to dodaje polecenie stunttux do /usr/local w PRAWDZIWYM systemie albo je usuwa.",
    "real": "stunttux: tego nie da się wypróbować w kopii (%s), więc wykona się od razu na PRAWDZIWYM systemie.",
    "bypass": "stunttux: to omija kopię i od razu zmienia PRAWDZIWY system. stunttux nie będzie umiał tego cofnąć.",
    "rule": "Twoja reguła %s każe pytać o to polecenie. Wykona się w kopii Twojego systemu.",
    "off": "stunttux tu nie działa: %s Zmiany systemu trafiają od razu do prawdziwego.",
}
SHOWN = 6
# Files that decide who may do what, or what runs by itself.
POWERFUL = re.compile(r"^/etc/(sudoers|pam\.d|ssh|polkit|cron|passwd|shadow|group|security|ld\.so|profile|environment|apt/)|^/var/spool/cron"
                      r"|^/(etc|usr/lib|lib)/systemd/system/[^/]+\.(service|timer|socket)$")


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


def when(value):
    """A time from the engine, as people write it."""
    if isinstance(value, (int, float)):
        return time.strftime("%Y-%m-%d %H:%M", time.localtime(value))
    return clean(value or "", 40)


def some(items, limit=80):
    items = [clean(item, limit) for item in items]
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
        names, needed = [], 0
        chosen = [package for package in packages if package.get("action") == action]
        wanted = any(package.get("manual") for package in chosen)
        for package in chosen:
            if action == "install" and wanted and not package.get("manual"):
                needed += 1  # what the user asked for comes first, its parts are only counted
            else:
                version = ""
                if action in ("upgrade", "downgrade") and package.get("from") and package.get("to"):
                    version = " %s → %s" % (package["from"], package["to"])
                names.append("%s%s" % (package.get("name"), version))
        if names:
            lines.append("%s: %s%s" % (say(action), some(names), " " + say("needed", needed) if needed else ""))
    files = rows(review, "files")
    for action in ("delete", "change", "add"):
        names = [row.get("path") for row in files if row.get("action") == action]
        names.sort(key=lambda path: not POWERFUL.search(str(path)))  # these must not end up under "and 40 more"
        if names:
            lines.append("%s: %s" % (say(action), some(names)))
    rights = ["%s (%s)" % (clean(row.get("path"), 80), clean(row.get("rights"), 60)) for row in files if row.get("rights")]
    if rights:
        lines.append("%s: %s" % (say("rights"), some(rights)))
    services = []
    for row in rows(review, "services"):
        action = row.get("action")
        action = say(action) if action in ("start", "restart", "reload", "stop") else clean(action)
        cause = ": " + clean(row["because"], 80) if row.get("because") else ""
        services.append("%s (%s%s)" % (clean(row.get("name"), 60), action, cause))
    if services:
        lines.append("%s: %s" % (say("services"), some(services, 160)))
    users = [user if isinstance(user, str) else user.get("name") for user in review.get("users") or []]
    if users:
        lines.append("%s: %s" % (say("users"), some(users)))
    if review.get("groups"):
        lines.append("%s: %s" % (say("groups"), some(review["groups"])))
    members = ["%s → %s" % (clean(row.get("user"), 40), clean(row.get("group"), 40)) for row in rows(review, "members")]
    if members:
        lines.append("%s: %s" % (say("members"), ", ".join(members)))  # never cut short, a group can mean full control
    marks = [row.get("name") for row in rows(review, "marks")]
    if marks:
        lines.append("%s: %s" % (say("marks"), some(marks)))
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
    entries = [entry for entry in rows(history, "changes") if entry.get("state", "applied") == "applied"]
    match = [entry for entry in entries if wanted in ("", entry.get("change_id"))]
    if not match:
        return say("undo_title") if wanted else say("undo_last")
    entry = match[-1]
    lines = [say("undo_title"), when(entry.get("applied_at"))]
    names = [row.get("name") for row in rows(entry, "packages")]
    if names:
        lines.append("%s: %s" % (say("had_packages"), some(names)))
    paths = [row.get("path") for row in rows(entry, "files")]
    if paths:
        lines.append("%s: %s" % (say("had_files"), some(paths)))
    return "\n".join(lines)
