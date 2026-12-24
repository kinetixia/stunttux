"""Polish for every sentence the engine says to people. Answers for programs stay in English."""
import re

SENTENCES = [
    # checks
    (r"the copy starts again after the change", "kopia uruchamia się ponownie po zmianie"),
    (r"(\d+) running, none broke", r"działające: \1, żadna się nie zepsuła"),
    (r"all complete", "wszystkie kompletne"),
    (r"no longer answering: (.*)", r"przestały odpowiadać: \1"),
    (r"answers", "odpowiada"),
    (r"answers with (\d+)", r"odpowiada kodem \1"),
    (r"exit code (\d+)", r"kod wyjścia \1"),
    (r"took longer than 2 minutes", "trwało ponad 2 minuty"),
    # what stays behind
    (r"This file belongs to the package (.*) and was edited by hand\. The next update of the package would overwrite it\.",
     r"Ten plik należy do pakietu \1 i został zmieniony ręcznie. Następna aktualizacja pakietu by go nadpisała."),
    (r"Sockets, pipes and devices are not carried over\.", "Gniazda, potoki i urządzenia nie są przenoszone."),
    (r"The installation file was not kept, so exactly this version can't be installed again\.",
     "Plik instalacyjny się nie zachował, więc dokładnie tej wersji nie da się zainstalować ponownie."),
    (r"Data made in the copy stays in the copy\. On the real system the program starts with its own fresh data, "
     r"and existing data is left alone\.",
     "Dane utworzone w kopii zostają w kopii. W prawdziwym systemie program zaczyna z własnymi, nowymi danymi, "
     "a istniejące dane pozostają nietknięte."),
    (r"Home folders are not part of the copy, so files saved there are not carried over\.",
     "Foldery domowe nie są częścią kopii, więc zapisane tam pliki nie zostaną przeniesione."),
    (r"Changes to an existing account are not carried over\.", "Zmiany w istniejącym koncie nie są przenoszone."),
    (r"Removing accounts is not carried over\.", "Usunięcie konta nie jest przenoszone."),
    # warnings
    (r"Kernel, boot and graphics changes can't be tested in the copy, because it runs on the kernel you use now(.*)",
     r"Zmian jądra, rozruchu i grafiki nie da się sprawdzić w kopii, bo działa ona na jądrze, którego teraz używasz\1"),
    (r"Settings of the kernel, devices or disks were changed\. They can't be tested in the copy and may need a restart "
     r"of the computer\.",
     "Zmieniły się ustawienia jądra, urządzeń lub dysków. Nie da się ich sprawdzić w kopii i mogą wymagać ponownego "
     "uruchomienia komputera."),
    (r"(.*) joins the group (.*), which gives full control of the computer\.",
     r"\1 dołącza do grupy \2, która daje pełną kontrolę nad komputerem."),
    (r"The new account (.*) belongs to (.*), which gives full control of the computer\.",
     r"Nowe konto \1 należy do grupy \2, która daje pełną kontrolę nad komputerem."),
    (r"(.*) will run with the rights of its owner, no matter who starts it\.",
     r"\1 będzie działać z prawami swojego właściciela, bez względu na to, kto go uruchomi."),
    (r"(.*) decides who may act as administrator\.", r"\1 decyduje, kto może działać jako administrator."),
    # conflicts
    (r"its folder is now a link to another place", "jego folder jest teraz linkiem w inne miejsce"),
    (r"it was changed on the real system in the meantime", "w międzyczasie zmieniono go w prawdziwym systemie"),
    (r"the same lines were changed on the real system in the meantime",
     "w międzyczasie zmieniono te same linie w prawdziwym systemie"),
    (r"its version changed on the real system in the meantime",
     "w międzyczasie zmieniła się jego wersja w prawdziwym systemie"),
    (r"its version changed after this change", "jego wersja zmieniła się po tej zmianie"),
    (r"(.*): its data was kept", r"\1: dane zostały zachowane"),
    (r"(.*): settings kept", r"\1: ustawienia zostały zachowane"),
    (r"(.*) does not run", r"\1 nie działa"),
    # errors
    (r"systemd-nspawn is missing and could not be downloaded\. Install it once with: (.*)",
     r"Brakuje systemd-nspawn i nie udało się go pobrać. Zainstaluj go raz: \1"),
    (r"systemd-nspawn is missing\. stunttux downloads it on first use, without installing it\.",
     "Brakuje systemd-nspawn. stunttux pobierze go przy pierwszym użyciu, bez instalowania."),
    (r"The copy did not start in time\.", "Kopia nie uruchomiła się na czas."),
    (r"The copy did not start: (.*)", r"Kopia się nie uruchomiła: \1"),
    (r"The copy could not be started\.", "Nie udało się uruchomić kopii."),
    (r"The copy stopped working\. Throw it away and start again\.",
     "Kopia przestała działać. Wyrzuć ją (stunttux discard) i zacznij od nowa."),
    (r"The copy stopped working\. Throw it away with: (.*)", r"Kopia przestała działać. Wyrzuć ją: \1"),
    (r"could not copy the file", "nie udało się skopiować pliku"),
    (r"(\S+) needs a value", r"\1 wymaga wartości"),
    (r"--port needs a number", "--port wymaga liczby"),
    (r"Unknown option: (.*)", r"Nieznana opcja: \1"),
    (r"stunttux run -- COMMAND", "stunttux run -- POLECENIE"),
    (r"stunttux put FILE PLACE", "stunttux put PLIK MIEJSCE"),
    (r"The place in the copy must start with /", "Miejsce w kopii musi zaczynać się od /"),
    (r"Can't read (.*)", r"Nie można odczytać \1"),
    (r"Another user of this computer has a copy open\.", "Inny użytkownik tego komputera ma otwartą kopię."),
    (r"The password window was closed or could not be shown\.",
     "Okno z hasłem zostało zamknięte albo nie dało się go pokazać."),
    (r"Admin rights are needed\. Type this in a terminal: (.*)",
     r"Potrzebne są prawa administratora. Wpisz w terminalu: \1"),
    (r"stunttux works on Ubuntu, Debian and systems built on them\.",
     "stunttux działa na Ubuntu, Debianie i systemach na nich opartych."),
    (r"This system does not run systemd\.", "Ten system nie używa systemd."),
    (r"The (\S+) package is missing\. Install it with: (.*)", r"Brakuje pakietu \1. Zainstaluj go: \2"),
    (r"This kernel has no overlay file system\.", "To jądro nie ma systemu plików overlay."),
    (r"/var/lib is on (.*), where layers can't be kept\.", r"/var/lib leży na \1, gdzie nie da się trzymać warstw kopii."),
    (r"Less than 1 GB of free space is left on the disk\.", "Na dysku zostało mniej niż 1 GB wolnego miejsca."),
    (r"The last move was cut off in the middle\. Put everything back first: (.*)",
     r"Ostatnie przenoszenie zostało przerwane w połowie. Najpierw przywróć wszystko: \1"),
    (r"The copy has changed since it was last checked\. Run: (.*)",
     r"Kopia zmieniła się od ostatniego sprawdzenia. Wpisz: \1"),
    (r"The copy is different from what was shown\. Check it again before moving it\.",
     "Kopia różni się od tego, co było pokazane. Sprawdź ją ponownie przed przeniesieniem."),
    (r"Another change is being moved right now\.", "Właśnie trwa przenoszenie innej zmiany."),
    (r"These packages can't be installed again exactly as in the copy: (.*)",
     r"Tych pakietów nie da się zainstalować dokładnie tak jak w kopii: \1"),
    (r"Something was changed on the real system in the meantime\. Nothing was touched\.",
     "W międzyczasie coś zmieniło się w prawdziwym systemie. Niczego nie ruszono."),
    (r"You changed the same things after this change\. Nothing was touched\.",
     "Po tej zmianie zmieniono te same rzeczy. Niczego nie ruszono."),
    (r"It did not work on the real system, so everything was put back\. Reason: (.*)",
     r"W prawdziwym systemie to nie zadziałało, więc wszystko zostało przywrócone. Powód: \1"),
    (r"There is no applied change to undo\.", "Nie ma przeniesionej zmiany, którą można cofnąć."),
]
NAMES = {"restart": "ponowne uruchomienie", "services": "usługi", "packages": "pakiety", "ports": "porty"}
RIGHTS = (("mode ", "prawa "), ("owner ", "właściciel "), ("group ", "grupa "))


def sentence(text):
    for pattern, polish in SENTENCES:
        found = re.fullmatch(pattern, text, re.S)
        if found:
            return found.expand(polish)
    return text


def label(name):
    """Names of checks and of things that stay behind."""
    for english, polish in (("port ", "port "), ("account ", "konto "), ("package ", "pakiet ")):
        if name.startswith(english):
            return polish + name[len(english):]
    return NAMES.get(name, name)


def rights(text):
    parts = []
    for part in filter(None, text.split(", ")):
        for english, polish in RIGHTS:
            if part.startswith(english):
                part = polish + part[len(english):]
                break
        parts.append(part)
    return ", ".join(parts)
