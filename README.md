# Tiptoi Translate

Translates German Tiptoi books and games (Ravensburger) into French, Swiss German and a few dialects.
It takes a GME file, replaces the speech and writes a new GME file that plays on the pen. **Games keep working.**

[English](#english) · [Français](#français) · [Deutsch](#deutsch)

> Personal hobby project, not affiliated with Ravensburger. It works for my books, but there will be some where it
> breaks. No GME files or recordings are included: you need your own.

---

## English

### Quick start

```bash
# 1. Install: ffmpeg, Python 3.13, tttool 1.11 in ~/.local/bin, Claude Code (see below)
python3.13 -m venv .venv && source .venv/bin/activate && pip install -r requirements.txt

# 2. Put the German GME file into 01_input/ and start
./tiptoi.sh 01_input/book.gme --language fr --use-patcher-sl --offline

# 3. Copy the result to the pen
#    06_output/book_fr_sl_v46.gme
```

If it stops, run the same command again: finished steps are skipped.

### What happens

| Step | What | With |
|---|---|---|
| 1 | Unpack the GME file | [tttool](https://github.com/entropia/tip-toi-reveng/releases) |
| 2 | Speech to text, tell the speakers apart | faster-whisper, locally or on Google Colab |
| 3 | Tell speech from sounds and music, which stay original | Silero VAD, [Demucs model](https://github.com/ZFTurbo/MVSEP-CDX23-Cinematic-Sound-Demixing) (`klang.py`) |
| 4 | Translate | [Claude Code](https://claude.com/claude-code) (`claude -p`) |
| 5 | Text to speech, one voice per speaker | edge-tts or Suisse Speech ([voices](docs/voices.md)) |
| 6 | Convert to the pen's audio format | ffmpeg |
| 7 | Pack the new GME file | see "Which way to pack" |

**Translation** uses your Claude Code login, no API key needed. Run `claude` once and log in (older installation: `claude update`).
For another model put `TIPTOI_CLAUDE_MODEL=opus` into `.env` (default: `sonnet`).

**Transcription without a GPU** is slow. Without `--offline` the script stops after unpacking and explains how to use the
free GPU on Google Colab: open `colab_pipeline_example.ipynb`, fill in `BOOKS`, `VERSION` and `HF_TOKEN`, run all cells and
unzip the result into `03_transcripts/{book}/`.

**Docker** (x86_64): copy `.env.example` to `.env`, set `TIPTOI_GME`, `TIPTOI_LANGUAGE` and `CLAUDE_CODE_OAUTH_TOKEN`, then
`docker compose up -d --build`.

### Which way to pack

| Option | Good for | How |
|---|---|---|
| `--use-patcher-sl` | **books with games, recommended** | Every new track gets exactly the size of the old one. Tables and game programs stay byte-identical. |
| *(no option)* | books without games | `tttool assemble`, tracks may have any length |
| `repack_tttool.py` | experimental | Rebuilds everything including games, tracks may have any length. Needs a tttool built from source, see [how to build and use it](docs/tttool-bauen-und-benutzen.md) (German) |

### Options

| Option | Meaning |
|---|---|
| `--language fr\|ch\|chs\|vo\|by\|nd` | French, Swiss German, Swiss German via Suisse Speech (paid, real dialect), Vogtlandish, Bavarian, Low German (default: `fr`) |
| `--limit 10` | test run with the first 10 tracks |
| `--offline` | transcribe locally instead of on Colab |
| `--no-sounds` | do not keep sounds, songs and background music (kept by default, see `klang.py`) |
| `--whisper-model` | `tiny`, `base`, `small`, `medium`, `large-v3-turbo` (default: `small`) |
| `--voice` | one edge-tts voice for everything |
| `--skip-assemble` | stop before packing |

French and Swiss German sound good. Vogtlandish, Bavarian and Low German are experimental, there are no real voices for them.

### Tools

| File | Purpose |
|---|---|
| `tools/texte.py` | list all texts, check and import a hand-made translation |
| `tools/sprecher.py` | find out who speaks and assign voices |
| `tools/gme_pruefen.py` | compare the new GME file with the original byte by byte |
| `tools/emulator_test.py` | tap through a GME file on an emulated pen |

---

## Français

Traduit les livres et jeux Tiptoi allemands en français, en suisse allemand et dans quelques dialectes. **Les jeux continuent de
fonctionner.** Projet personnel, sans lien avec Ravensburger ; aucun fichier GME n'est fourni.

```bash
python3.13 -m venv .venv && source .venv/bin/activate && pip install -r requirements.txt
./tiptoi.sh 01_input/livre.gme --language fr --use-patcher-sl --offline
# Résultat : 06_output/livre_fr_sl_v46.gme, à copier sur le stylo
```

- **À installer :** ffmpeg, Python 3.13, [tttool 1.11](https://github.com/entropia/tip-toi-reveng/releases) dans `~/.local/bin`,
  [Claude Code](https://claude.com/claude-code) (lancer `claude` une fois et se connecter, pas de clé API).
- **Étapes :** décompresser, transcrire (Whisper), traduire (`claude -p`), créer les voix (edge-tts), recréer le fichier GME.
- **Livres avec jeux :** toujours `--use-patcher-sl`. La taille, les tables et les programmes restent identiques, seul le son change.
- **Sans carte graphique :** sans `--offline`, le script explique comment transcrire gratuitement sur Google Colab.
- **Interruption :** relancer la même commande, les étapes terminées sont sautées.

Les options et outils sont décrits dans la [partie anglaise](#options), les voix dans [docs/voices.md](docs/voices.md).

---

## Deutsch

Übersetzt deutsche Tiptoi-Bücher und -Spiele ins Französische, ins Schweizerdeutsche und in einige Dialekte. **Spiele
funktionieren weiter.** Persönliches Bastelprojekt ohne Verbindung zu Ravensburger; GME-Dateien sind nicht enthalten.

```bash
python3.13 -m venv .venv && source .venv/bin/activate && pip install -r requirements.txt
./tiptoi.sh 01_input/buch.gme --language fr --use-patcher-sl --offline
# Ergebnis: 06_output/buch_fr_sl_v46.gme, auf den Stift kopieren
```

- **Installieren:** ffmpeg, Python 3.13, [tttool 1.11](https://github.com/entropia/tip-toi-reveng/releases) nach `~/.local/bin`,
  [Claude Code](https://claude.com/claude-code) (einmal `claude` starten und anmelden, kein API-Schlüssel nötig).
- **Ablauf:** entpacken, transkribieren (Whisper), übersetzen (`claude -p`), vertonen (edge-tts), neu packen.
- **Bücher mit Spielen:** immer `--use-patcher-sl`. Größe, Tabellen und Programme bleiben gleich, nur der Ton wird ersetzt.
- **Ohne Grafikkarte:** Ohne `--offline` erklärt das Skript, wie die Transkription kostenlos auf Google Colab läuft.
- **Abbruch:** Denselben Befehl noch einmal starten, fertige Schritte werden übersprungen.

Optionen und Werkzeuge stehen im [englischen Teil](#options), die Stimmen in [docs/voices.md](docs/voices.md).

| Ordner | Inhalt |
|---|---|
| `01_input/` | GME-Dateien |
| `02_unpacked/` | entpackter Inhalt |
| `03_transcripts/` | deutsche Texte, `speakers.json` |
| `04_translated/` | Übersetzungen |
| `05_tts_output/` | neue Tonspuren |
| `06_output/` | fertige GME-Dateien |

---

## Thanks

This project builds on the [tip-toi-reveng](https://github.com/entropia/tip-toi-reveng) community: `tttool`, the GME format
documentation and `libtiptoi.c` by Michael Wolf. The emulator is [tt-emu](https://github.com/nomeata/tt-emu).

MIT License, see [LICENSE](LICENSE). Changes: [CHANGELOG.md](CHANGELOG.md).
