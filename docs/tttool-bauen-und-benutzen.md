# tttool selbst bauen und Spiele neu packen

Das fertige tttool 1.11 kann Tiptoi-Spiele nicht wieder verpacken. Der aktuelle Quellcode kann es mit einem
Zusatz-Patch fast, den Rest ergänzt `repack_tttool.py`. Der Vorteil: Die neuen Tonspuren dürfen **beliebig lang** sein.

**Stand 2026-12-25:** `Quiz_Tierrekorde` scheint nach einem ersten Test auf dem echten Stift zu funktionieren.
`Unsere_Reise_um_die_Welt` ist gepackt, auf dem Stift aber noch nicht getestet. Das Verfahren bleibt experimentell.

## Kurzfassung

```bash
bash tools/tttool_bauen.sh        # einmalig, etwa 20–25 Minuten → ~/.local/bin/tttool-git
source .venv/bin/activate
python repack_tttool.py 01_input/BUCH.gme 05_tts_output/BUCH/fr 06_output/BUCH_fr_tttool.gme
```

Danach die neue Datei auf den Stift kopieren und richtig spielen, nicht nur starten.

## 1. tttool bauen

**Nötig:** Linux (x86-64), Docker, git, [uv](https://docs.astral.sh/uv/) (für `uvx patchelf`), Internet und rund 10 GB Platz.
Haskell muss nicht installiert sein, gebaut wird im Container.

`tools/tttool_bauen.sh` macht Folgendes:

1. Es lädt [tip-toi-reveng](https://github.com/entropia/tip-toi-reveng) im Stand `3044719` (master, 2026-07-20).
2. Es wendet `tools/tttool_binaries.patch` an. Das ist der Branch `binaries` aus demselben Projekt, angepasst an master.
   Er schreibt die Programme, die in Spielen stecken, wieder in die GME. Ergänzt sind unter anderem eine Prüfung der
   Programmnamen und das Ausgeben leerer Programme.
3. Es holt ein aktuelles `cabal` aus dem Image `haskell:slim`. Das im GHC-Image ist zu alt für die Paketliste.
   `patchelf` stellt es auf mitgelieferte Bibliotheken um, damit es im älteren Image läuft.
4. Es baut mit GHC 9.2.8 (`haskell:9.2.8-slim`) und legt das Ergebnis als `~/.local/bin/tttool-git` ab.
   Ein vorhandenes `tttool` 1.11 bleibt unberührt.

**Neueren Stand bauen:** `COMMIT=<commit> bash tools/tttool_bauen.sh`. Passt der Patch nicht mehr, zuerst nachsehen,
ob `binaries` inzwischen in master enthalten ist.

## 2. Spiel neu packen

`repack_tttool.py` braucht drei Angaben: die originale GME, den Ordner mit den neuen OGG-Dateien und den Namen der Ausgabe.
Die OGGs heißen `BUCH_0.ogg`, `BUCH_1.ogg` und so weiter. Fehlt eine, bleibt die Originalspur.
Die Pipeline erzeugt sie so:

```bash
./tiptoi.sh 01_input/BUCH.gme --language fr --skip-assemble
```

Das Skript entpackt das Original mit `tttool-git` (`export`, `media`, `binaries`), tauscht die Spuren und baut mit `assemble`
eine neue GME. Drei Dinge sind dabei wichtig:

- **Feste Spurnummern:** Die eingebetteten Programme rufen Spuren über ihre Nummer auf. tttool nummeriert sonst nach der ersten
  Erwähnung in der YAML. Der Eintrag `extra-media: 0,1,2,…` erzwingt die alte Reihenfolge.
- **Fehlende Teile:** tttool schreibt die Tontabelle der Spiele (Header 0x60), die Wiederholungs-Flags (0x8C) und die
  Sondercodes (0x94) nicht vollständig. Das Skript trägt sie aus dem Original nach und berechnet die Prüfsumme neu.
- **Keine Sprachkennung:** Der Stift lädt eine Datei nur, wenn die Kennung leer ist oder zu seiner Sprache passt.
  Deshalb wird sie weggelassen. `--language FRENCH` setzt sie bei Bedarf.

Zum Schluss entpackt das Skript die neue Datei wieder und vergleicht Skripte, Spiele, Programme und Tonspuren.
Bei einer Abweichung wird keine Datei geschrieben.

## 3. Testen

Ohne Stift hilft der Emulator [tt-emu](https://github.com/nomeata/tt-emu) (Einrichtung: `tools/emulator_einrichten.sh`).
Original und neue Datei mit derselben Folge antippen, `media` und `state` müssen übereinstimmen:

```bash
.emuvenv/bin/python tools/emulator_test.py 06_output/BUCH_fr_tttool.gme product,STARTCODE 12s
```

`tools/gme_pruefen.py` ist hier **nicht** geeignet, es prüft nur Dateien mit unveränderter Länge.

Eine Ausnahme bei `media`: Teilen sich im Original mehrere Nummern der zweiten Tontabelle eine Spur und haben sie jetzt
eigene Übersetzungen, zeigt der Emulator in der neuen Datei eine andere Nummer an. Das ist kein Fehler, solange `state`
gleich ist und die Nummern im Original auf dieselbe Spur zeigten.

## Welches Verfahren wann?

| Verfahren | Tonlänge | Stand |
|-----------|----------|-------|
| `--use-patcher-sl` | höchstens so viele Bytes wie im Original | bewährt, Standard für Spiele |
| `repack_tttool.py` | beliebig | experimentell, bessere Tonqualität möglich |

GME-Dateien und Tonspuren gehören Ravensburger und dürfen nicht veröffentlicht werden.
