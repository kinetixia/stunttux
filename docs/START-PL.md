<p align="center">
  <picture>
    <source media="(prefers-reduced-motion: reduce)" srcset="images/banner-still.webp">
    <img src="images/banner.webp" width="100%" alt="Napis stunttux z lodowych bloków, a między stunt i tux jest woda. Pingwin czeka na pierwszej literze. Jego kaskader w czerwonym kasku skacze, wpada do wody, próbuje jeszcze raz i ląduje. Potem spada kładka w paski i pierwszy pingwin spokojnie przechodzi">
  </picture>
</p>

<h1 align="center">Najpierw sprawdź zmianę na kopii swojego Linuxa</h1>

stunttux to narzędzie do Linuxa i wtyczka do Claude Code. Pingwin w kasku to kopia Twojego systemu. To ona skacze i to ona wpada do wody. Prawdziwy system stoi na pierwszej literze, dopóki nie ma bezpiecznego przejścia.

<p align="center">
  <a href="#jak-to-będzie-działać"><strong>Jak to będzie działać</strong></a> &nbsp;&nbsp;
  <a href="#ograniczenia-pierwszej-wersji">Ograniczenia</a> &nbsp;&nbsp;
  <a href="../LICENSE">Licencja</a> &nbsp;&nbsp;
  <a href="../README.md" lang="en">English</a>
</p>

> [!IMPORTANT]
> stunttux właśnie powstaje. **Nie ma jeszcze czego instalować.** Ta strona opisuje plan pierwszej wersji i zmieni się, gdy kod będzie gotowy.

## Jak to będzie działać

Piszesz na przykład „zainstaluj mi serwer WWW”. Potem:

1. **Kopia.** stunttux robi próbną kopię działającego systemu.
2. **Próba.** Zmiana trafia do kopii. Kopia uruchamia się z własnymi usługami, a stunttux sprawdza, czy to, co działało, nadal działa.
3. **Pytanie.** Widzisz, co zmieni się w prawdziwym systemie, i odpowiadasz raz.
4. **Przeniesienie.** Jeśli się zgodzisz, zmiana trafia do prawdziwego systemu i łączy się z tym, co w międzyczasie zmienisz samodzielnie. Jeśli nie, kopia znika.

Poprzedni stan zostaje zapisany, więc zmianę będzie można cofnąć.

Będą dwa sposoby używania:

| Gdzie | Jak |
| --- | --- |
| w Claude Code | piszesz zwykłym zdaniem, a stunttux kieruje zmiany systemu do kopii |
| samodzielnie | to samo narzędzie w terminalu, bez Claude |

## Ograniczenia pierwszej wersji

| | Plan |
| --- | --- |
| Ubuntu i Debian | tak |
| Programy, usługi, ustawienia w `/etc` | tak |
| Fedora, Arch i inne | jeszcze nie |
| Jądro, sterowniki graficzne, wygląd pulpitu | nie |

Kopia używa tego samego jądra co Twój system, więc nie da się w niej sprawdzić nowego jądra ani sterownika. To nie jest kopia zapasowa.

## Co już sprawdzono

Wczesne próby w Ubuntu 24.04 w chmurze, zanim powstał ten kod:

- Kopia całego systemu była gotowa w 3&nbsp;ms. Pliki są wspólne, dopóki coś ich nie zmieni.
- Kopia uruchomiła się z własnymi usługami, a zainstalowany w niej serwer WWW odpowiedział po około sekundzie.
- Zmiana została przeniesiona do drugiego systemu, w którym ktoś edytował ten sam plik ustawień. Obie zmiany się zachowały.
- Docker nie wystartował w kopii.

Na prawdziwym komputerze z pulpitem jeszcze tego nie sprawdzano.

[Licencja MIT](../LICENSE).
