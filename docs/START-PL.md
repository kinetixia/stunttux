<p align="center">
  <picture>
    <source media="(prefers-reduced-motion: reduce)" srcset="images/banner-still.webp">
    <img src="images/banner.webp" width="100%" alt="Napis stunttux z lodowych bloków, a między stunt i tux jest woda. Pingwin czeka na pierwszej literze. Jego kaskader w czerwonym kasku skacze, wpada do wody, próbuje jeszcze raz i ląduje. Potem spada kładka w paski i pierwszy pingwin spokojnie przechodzi">
  </picture>
</p>

<h1 align="center">Najpierw sprawdź zmianę na kopii swojego Linuxa</h1>

Pingwin w kasku to kopia Twojego systemu. To ona skacze i to ona wpada do wody. stunttux robi tę kopię, próbuje w niej zmiany i sprawdza, czy wszystko nadal działa. Prawdziwy system zmienia się dopiero po Twojej zgodzie. Możesz go używać w Claude Code albo samodzielnie w terminalu.

<p align="center">
  <a href="#instalacja"><strong>Instalacja</strong></a> &nbsp;&nbsp;
  <a href="#przykład">Przykład</a> &nbsp;&nbsp;
  <a href="#ograniczenia">Ograniczenia</a> &nbsp;&nbsp;
  <a href="../SECURITY.md" lang="en">Security</a> &nbsp;&nbsp;
  <a href="../PRIVACY.md" lang="en">Privacy</a> &nbsp;&nbsp;
  <a href="../README.md" lang="en">English</a>
</p>

## Instalacja

Potrzebujesz **Ubuntu albo Debiana**, Pythona 3.10+, 1 GB wolnego miejsca i hasła administratora.

### W Claude Code

```text
/plugin install stunttux --marketplace kinetixia/stunttux
```

Uruchom Claude Code ponownie. Nie musisz znać żadnych komend. Pisz tak jak zawsze, na przykład „zainstaluj mi serwer WWW”.

<details>
<summary>Claude Code starszy niż 2.1.275</summary>

Wpisz te dwa polecenia, jedno po drugim.

```text
/plugin marketplace add kinetixia/stunttux
```

```text
/plugin install stunttux@stunttux
```

</details>

### Bez Claude

```sh
git clone https://github.com/kinetixia/stunttux
sudo ./stunttux/cli/stunttux install
```

Potem dopisz `stunttux` przed poleceniem:

```sh
stunttux apt install nginx
```

## Przykład

Serwer WWW działa. Ktoś zmienia jego ustawienia i gubi jeden średnik.

<p>
<picture>
  <source media="(max-width: 600px)" srcset="images/fall-pl-phone.webp">
  <img src="images/fall-pl.webp" width="100%" alt="Po lewej kopia: w nginx.conf brakuje średnika, usługa nginx nie wstała, a port 80 nie odpowiada. Pingwin w kasku jest w wodzie. Po prawej prawdziwy system: serwer nadal odpowiada 200 OK, a drugi pingwin stoi suchy na lodzie">
</picture>
</p>

Serwer padł w kopii. Prawdziwy cały czas odpowiadał. To wynik prawdziwego uruchomienia na Ubuntu 24.04, trochę skrócony.

## Co się dzieje ze zmianą

1. **Kopia.** Kopia działającego systemu jest gotowa w około 3 sekundy. Miejsce zajmuje tylko to, co się zmieni.
2. **Próba.** Zmiana trafia do kopii, w której działają jej własne usługi.
3. **Sprawdzenie.** Kopia uruchamia się ponownie. Usługi i porty, które działały wcześniej, muszą znowu działać.
4. **Pytanie.** Widzisz programy, pliki, usługi i konta, które się zmienią, i odpowiadasz raz.
5. **Przeniesienie.** Usługi, których ustawienia się zmieniły, są uruchamiane ponownie. Ustawienia, które w międzyczasie zmienisz samodzielnie, są łączone. Jeśli zmienisz te same linie, stunttux niczego nie rusza i mówi Ci o tym.

Jeśli po przeniesieniu przestanie działać usługa, która działała, wszystko wraca do poprzedniego stanu.

## W Claude Code

| Napisz | Co się stanie |
| --- | --- |
| „zainstaluj mi serwer WWW” | Claude próbuje w kopii, potem dostajesz jedno pytanie |
| „cofnij to” | ostatnia zmiana jest cofana |
| „nie” w odpowiedzi na pytanie | system zostaje taki, jaki był |

Praca nad projektem, na przykład pisanie kodu i testy, odbywa się tam gdzie zawsze. Do kopii trafiają tylko zmiany systemu.

## W terminalu

| Polecenie | Co robi |
| --- | --- |
| `stunttux` | otwiera kopię, zmieniaj, co chcesz |
| `stunttux POLECENIE` | próbuje jednego polecenia, potem pyta |
| `stunttux review` | sprawdza kopię i pokazuje zmiany |
| `stunttux apply` | przenosi je do systemu |
| `stunttux discard` | wyrzuca kopię |
| `stunttux undo` | cofa przeniesioną zmianę |
| `stunttux history` | lista przeniesionych zmian |

Resztę pokazuje `stunttux help`.

## Ograniczenia

- **Jądra, sterowników, grafiki, dysków, snapów i flatpaków** nie da się wypróbować w kopii. W Claude Code każde takie polecenie wymaga osobnej zgody, a stunttux nie umie go cofnąć.
- **Dane utworzone w kopii w niej zostają,** na przykład zawartość nowej bazy. Kopia nie widzi Twoich folderów domowych.
- **Zmiany w istniejących kontach** nie są przenoszone, poza dołączeniem do grupy.
- **Usługi w kopii nie mają internetu,** żeby bot albo poczta nie zadziałały dwa razy. Docker śpi.
- **Skrypt, który sam wywołuje `sudo`,** na przykład Makefile, nie jest rozpoznawany przez wtyczkę i zmienia prawdziwy system.
- **Chroni przed pomyłkami, a nie przed złośliwymi programami.** Nie zastępuje też kopii zapasowej. Cofnąć można 10 najnowszych zmian.

## Ustawienia

| | |
| --- | --- |
| `STUNTTUX=off` | ustaw przed startem Claude Code, wyłącza wtyczkę |
| `STUNTTUX=host` | przed jednym poleceniem, omija kopię po Twojej zgodzie |

Pytania są po polsku, gdy system jest po polsku.

## Jak to sprawdzono

Wszystkie 15 scenariuszy testowych przechodzi na Ubuntu 24.04 i na 26.04. Działają na całych systemach, uruchamianych na czas testu. Po cofnięciu programy, ustawienia i pliki są porównywane ze stanem sprzed zmiany. Na 26.04 przeniesienie aktualizacji około 80 pakietów trwało 26 sekund, a cofnięcie 23 sekundy.

Wtyczka działała w prawdziwym Claude Code 2.1.357, ale odpowiedzi modelu były przygotowane wcześniej.

**Jeszcze niesprawdzone:** zwykły komputer z pulpitem, Ubuntu 22.04, Debian i rozmowa z prawdziwym modelem. Testy działały w chmurze. Zacznij od komputera, który w razie czego możesz naprawić.

[Licencja MIT](../LICENSE).
