"""Words for people. Polish when the system speaks Polish, English otherwise."""
import os
import sys

from . import polish

PL = next((os.environ[k] for k in ("LC_ALL", "LC_MESSAGES", "LANG") if os.environ.get(k)), "").startswith("pl")

TEXT = {
    "opening": ("Making a copy of your system...", "Robię kopię Twojego systemu..."),
    "opened": ("The copy is ready ({s:.1f} s). Your real system stays as it is until you say so.",
               "Kopia gotowa ({s:.1f} s). Prawdziwy system zostaje bez zmian, dopóki nie powiesz inaczej."),
    "shell": ("You are in the copy now. Change anything you like, then type: exit",
              "Jesteś teraz w kopii. Zmieniaj, co chcesz, a potem wpisz: exit"),
    "reviewing": ("Restarting the copy and checking that everything still works...",
                  "Uruchamiam kopię ponownie i sprawdzam, czy wszystko nadal działa..."),
    "nothing": ("Nothing was changed in the copy.", "W kopii nic się nie zmieniło."),
    "packages": ("Programs", "Programy"), "files": ("Settings and files", "Ustawienia i pliki"),
    "services": ("Services", "Usługi"), "users": ("Accounts", "Konta"),
    "new_user": ("new account {n}", "nowe konto {n}"), "new_group": ("new group {n}", "nowa grupa {n}"),
    "member": ("{u} joins the group {g}", "{u} dołącza do grupy {g}"),
    "mark_manual": ("stays when nothing needs it: {n}", "zostaje, nawet gdy nic go nie potrzebuje: {n}"),
    "mark_auto": ("may go when nothing needs it: {n}", "może zniknąć, gdy nic go nie potrzebuje: {n}"),
    "purge": ("with its settings", "razem z ustawieniami"),
    "left": ("Will NOT be carried over", "NIE zostanie przeniesione"), "warnings": ("Careful", "Uwaga"),
    "checks": ("Checks", "Sprawdzenia"),
    "ask": ("Move this to your real system? [y = yes, n = throw the copy away, Enter = decide later] ",
            "Przenieść to do prawdziwego systemu? [t = tak, n = wyrzuć kopię, Enter = zdecyduję później] "),
    "ask_bad": ("Some checks FAILED. Move it anyway? [y = yes, n = throw the copy away, Enter = decide later] ",
                "Część sprawdzeń NIE przeszła. Mimo to przenieść? [t = tak, n = wyrzuć kopię, Enter = zdecyduję później] "),
    "later": ("The copy stays open. Continue: stunttux, move it: stunttux apply, throw away: stunttux discard",
              "Kopia zostaje otwarta. Dalej: stunttux, przenieś: stunttux apply, wyrzuć: stunttux discard"),
    "applied": ("Done, the change is on your real system. To take it back: stunttux undo",
                "Gotowe, zmiana jest w prawdziwym systemie. Żeby ją cofnąć: stunttux undo"),
    "discarded": ("The copy is gone. Your real system was not changed.",
                  "Kopia wyrzucona. W prawdziwym systemie nic się nie zmieniło."),
    "undone": ("Taken back.", "Cofnięte."), "kept": ("Left in place", "Zostało na miejscu"),
    "no_history": ("No changes yet.", "Nie ma jeszcze żadnych zmian."),
    "closed": ("No copy is open.", "Żadna kopia nie jest otwarta."),
    "open": ("A copy is open since {t}, commands run in it: {n}.",
             "Kopia jest otwarta od {t}, wykonane w niej polecenia: {n}."),
    "ready": ("This computer can run stunttux.", "Ten komputer poradzi sobie ze stunttux."),
    "step_saving": ("Saving what is there now, so it can be taken back...",
                    "Zapisuję obecny stan, żeby dało się go przywrócić..."),
    "step_packages": ("Installing programs...", "Instaluję programy..."),
    "step_files": ("Writing settings...", "Zapisuję ustawienia..."),
    "step_services": ("Starting services and checking...", "Uruchamiam usługi i sprawdzam..."),
    "step_rollback": ("Something stopped working, putting everything back...",
                      "Coś przestało działać, przywracam wszystko..."),
    "installed": ("Installed. Type stunttux anywhere.", "Zainstalowane. Wpisz stunttux w dowolnym miejscu."),
    "removed": ("Removed.", "Usunięte."),
}
STATE = {"applied": ("applied", "przeniesione"), "undone": ("taken back", "cofnięte"),
         "rolled_back": ("failed, put back", "nie wyszło, przywrócone"), "applying": ("interrupted", "przerwane"),
         "expired": ("kept for good", "już na stałe")}
ACTION = {"install": ("new", "nowy"), "remove": ("removed", "usunięty"), "upgrade": ("newer", "nowszy"),
          "downgrade": ("older", "starszy"), "add": ("new", "nowy"), "change": ("changed", "zmieniony"),
          "delete": ("deleted", "usunięty"), "start": ("starts", "startuje"), "restart": ("restarts", "restartuje się"),
          "reload": ("reloads", "wczytuje ustawienia"), "stop": ("stops", "zatrzymuje się")}

HELP = ("""stunttux: try a change on a copy of your Linux, keep it only if it works

  stunttux                      open the copy and change things by hand
  stunttux COMMAND...           run one command in the copy, check it, then decide
                                for example: stunttux apt install nginx

  stunttux review               check the copy and show what changed
      --http URL  --port N  --command "..."   also check this
      --no-reboot                             don't restart the copy
  stunttux apply                move the change to your real system
  stunttux discard              throw the copy away
  stunttux undo [ID]            take a moved change back
  stunttux history              changes moved so far
  stunttux status               is a copy open
  stunttux put FILE PLACE       copy your own file into the copy
  stunttux run -- COMMAND       only run, no questions
  stunttux doctor               can this computer do it
  sudo stunttux install         put stunttux in /usr/local (uninstall removes it)

  Add --json for output meant for programs.""",
        """stunttux: wypróbuj zmianę na kopii swojego Linuxa i zostaw ją tylko wtedy, gdy działa

  stunttux                      otwórz kopię i zmieniaj w niej, co chcesz
  stunttux POLECENIE...         wykonaj jedno polecenie w kopii, sprawdź i zdecyduj
                                na przykład: stunttux apt install nginx

  stunttux review               sprawdź kopię i pokaż, co się zmieniło
      --http URL  --port N  --command "..."   sprawdź też to
      --no-reboot                             nie uruchamiaj kopii ponownie
  stunttux apply                przenieś zmianę do prawdziwego systemu
  stunttux discard              wyrzuć kopię
  stunttux undo [ID]            cofnij przeniesioną zmianę
  stunttux history              dotychczas przeniesione zmiany
  stunttux status               czy kopia jest otwarta
  stunttux put PLIK MIEJSCE     skopiuj swój plik do kopii
  stunttux run -- POLECENIE     tylko wykonaj, bez pytań
  stunttux doctor               czy ten komputer sobie poradzi
  sudo stunttux install         wgraj stunttux do /usr/local (uninstall usuwa)

  Z --json odpowiedź jest dla programów.""")


def t(key, **values):
    return TEXT[key][PL].format(**values)


def sentence(text):
    return polish.sentence(text) if PL else text


def label(name):
    return polish.label(name) if PL else name


def rights(text):
    return polish.rights(text) if PL else text


def help_text():
    return HELP[PL]


def color(code, text, stream=sys.stdout):
    return f"\033[{code}m{text}\033[0m" if stream.isatty() and not os.environ.get("NO_COLOR") else text


def info(text):
    try:
        print(color("2", text, sys.stderr), file=sys.stderr, flush=True)
    except OSError:
        pass  # nobody is listening any more, the work goes on


def plain(value):
    """File names and contents come from the copy. They must not move the cursor or hide lines."""
    if isinstance(value, str):
        return "".join(c if c.isprintable() or c in "\n\t" else "?" for c in value)
    if isinstance(value, list):
        return [plain(v) for v in value]
    if isinstance(value, dict):
        return {k: plain(v).replace("\n", "?") if k in ("path", "name", "what", "user", "group") else plain(v)
                for k, v in value.items()}
    return value


def review(data):
    data = plain(data)
    out = []

    def part(title, rows):
        if rows:
            out.append("\n" + color("1", title))
            out.extend("  " + row for row in rows)

    if data["empty"] and not data["left_behind"]:
        print(t("nothing"))
        return
    word = lambda a: ACTION[a][PL]  # noqa: E731
    rows = []
    for p in data["packages"][:40]:
        version = f"{p['from']} -> {p['to']}" if p["from"] and p["to"] else p["to"] or p["from"]
        rows.append(f"{word(p['action']):<9} {p['name']}  {color('2', version)}"
                    + (f"  ({t('purge')})" if p["purge"] else ""))
    if len(data["packages"]) > 40:
        rest = [p for p in data["packages"][40:]]
        rows.append(f"... +{len(rest)}: " + ", ".join(p["name"] for p in rest))
    rows += [t("mark_manual" if m["manual"] else "mark_auto", n=m["name"]) for m in data["marks"]]
    part(t("packages"), rows)
    rows = []
    for f in data["files"]:
        rows.append(f"{word(f['action']):<10} {f['path']}" + (f"  ({rights(f['rights'])})" if f["rights"] else ""))
        if f["action"] == "change" and len(data["files"]) <= 12 or f["path"].startswith("/etc/sudoers"):
            for line in f["diff"].splitlines()[:24]:
                if not line.startswith(("---", "+++", "@@")):
                    rows.append("    " + color({"+": "32", "-": "31"}.get(line[:1], "2"), line))
    part(t("files"), rows)
    part(t("services"), [f"{word(s['action'])}: {s['name']}" + (f"  ({s['because']})" if s["because"] else "")
                          for s in data["services"]])
    part(t("users"), [t("new_user", n=n) for n in data["users"]] + [t("new_group", n=n) for n in data["groups"]]
         + [t("member", u=m["user"], g=m["group"]) for m in data["members"]])
    part(t("left"), [f"{label(x['what'])}: {sentence(x['why'])}" for x in data["left_behind"]])
    part(t("warnings"), [sentence(w) for w in data["warnings"]])
    part(t("checks"), [f"{color('32', 'OK ') if c['ok'] else color('31', 'NO ')} {label(c['name'])}: {sentence(c['detail'])}"
                       for c in data["checks"]])
    print("\n".join(out).strip("\n") + "\n")
