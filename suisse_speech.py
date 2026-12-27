#!/usr/bin/env python3
"""Sprachausgabe in echtem Dialekt über Suisse Speech (kostenpflichtig, https://suisse-speech.ch/docs/).

Claude schreibt den Text schon im Dialekt (Prompts unten), Suisse Speech liest ihn nur vor. Hochdeutsch ginge auch,
dann überträgt Suisse Speech selbst, lässt aber einzelne Wörter stehen ("gebaut" statt "baut").
Schlüssel in .env:  SUISSE_SPEECH_KEY=sv_...

Hörprobe aller Stimmen (kostet ein paar Sekunden Guthaben je Stimme):
  python suisse_speech.py ZIELORDNER ["Eigener Text"]
"""
import json
import os
import random
import re
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

URL       = "https://api.suisse-speech.ch/v1/tts"
DIALEKT   = "basel"     # basel, bern, zurich, luzern, standard – beim Wechsel auch ZIEL und REGELN anpassen
STIL      = "fröhlich und lebendig, wie beim Vorlesen für Kinder"
PARALLEL  = 2           # Startguthaben erlaubt 2 gleichzeitige Anfragen, nach dem ersten Kauf 20
VERSUCHE  = 4
MAX_WARTEN = 120        # längere Wartezeit (z.B. Tageslimit) → abbrechen statt warten

# Reihenfolge = Sprecher-Nummer in speakers.json
NAMEN     = ["vera", "jonas", "lukas", "stefan"]   # mehr Sprecher als Stimmen → alle weiteren bekommen die letzte
WEITERE   = ["andrin", "mia", "felix", "reto", "lea", "anna", "nora", "elin"]   # nur für die Hörprobe
STIMMEN   = [f"suisse-{DIALEKT}-{n}" for n in NAMEN]

# ─── Prompts für Claude (pipeline.py und gme_patch_same_lenght.py) ────────────
ZIEL   = "Baseldeutsche"
REGELN = (
    "Schreibe natürliches, heutiges Baseldeutsch, wie es Kinder in Basel hören, mit einfachen Wörtern. "
    "Übertrage JEDES Wort, auch Partizipien und Zusammensetzungen (gebaut → baut, gepackt → packt, "
    "gegessen → gässe, gesehen → gseh); lass nichts auf Hochdeutsch stehen. "
    "Dialektgrammatik verwenden: kein Präteritum, kein Genitiv, Relativsätze mit 'wo'. "
    "Gut lesbare, übliche Mundartschreibung. Eigennamen und Satzzeichen beibehalten. "
)
PROMPT = (
    "Du übersetzt Sätze aus Tiptoi-Kinderbüchern ins Baseldeutsche. " + REGELN +
    "Die Texte stammen aus einer Spracherkennung: offensichtliche Hörfehler nach dem Sinn berichtigen. "
    "Antworte nur mit der Übersetzung, ohne Erklärungen."
)
KURZ_PROMPT = (
    "Übersetze den folgenden deutschen Text ins Baseldeutsche UND kürze ihn auf ungefähr {target_chars} Zeichen. "
    + REGELN + "Antworte nur mit der Übersetzung, ohne Erklärungen."
)
KURZ_BATCH_PROMPT = (
    "Du bist ein Übersetzer für Kinderbücher (Tiptoi). "
    "Du erhältst nummerierte deutsche Texte mit Zeichenziel-Vorgaben in Klammern. "
    "Übersetze und kürze jeden Text INS BASELDEUTSCHE gemäß dem Zeichenziel. " + REGELN +
    "ANTWORTE NUR mit den nummerierten Übersetzungen, exaktes Format:\n"
    "[1] Kurze Übersetzung\n[2] Kurze Übersetzung\nKein weiterer Text, keine Erklärungen."
)

# ─── Aussprache ───────────────────────────────────────────────────────────────
# Die Stimme liest manches "ä" als helles "e". Andere Schreibweise nur für die Aufnahme, die Texte bleiben lesbar.
# Per Hörprobe gewählt (2026-12-27, Baseldeutsch, vera und jonas).
AUSSPRACHE = {"kätzli": "kaetzli", "käfer": "kääfer", "sägt": "saegt"}


def lautschrift(text: str) -> str:
    def ersatz(m: re.Match) -> str:
        neu = AUSSPRACHE[m[0].lower()]
        return neu.capitalize() if m[0][0].isupper() else neu
    return re.sub("|".join(AUSSPRACHE), ersatz, text, flags=re.I)


_frei = threading.BoundedSemaphore(PARALLEL)


class SuisseError(Exception):
    """Diese eine Aufnahme ist gescheitert."""


class SuisseAbbruch(Exception):
    """Weitere Anfragen sind zwecklos: Schlüssel fehlt/ungültig oder Guthaben leer."""


def ist_suisse(voice: str) -> bool:
    return voice.startswith("suisse-")


def schluessel() -> str:
    key = os.environ.get("SUISSE_SPEECH_KEY", "").strip()
    if not key:
        raise SuisseAbbruch("SUISSE_SPEECH_KEY fehlt. In die Datei .env eintragen (siehe .env.example).")
    if key.startswith("sv_test_"):
        raise SuisseAbbruch("SUISSE_SPEECH_KEY ist ein Test-Schlüssel (sv_test_), der nur künstlichen Testton liefert.")
    return key


def synthese(text: str, voice: str) -> bytes:
    """Text (Dialekt) → MP3. voice = "suisse-<dialekt>-<name>"."""
    _, dialekt, name = voice.split("-", 2)
    body = json.dumps({"text": lautschrift(text), "voice": name, "language": "de-CH", "dialect": dialekt,
                       "model": "studio", "style": STIL, "format": "mp3"}).encode()
    headers = {"X-API-Key": schluessel(), "Content-Type": "application/json", "User-Agent": "tiptoi-translate"}
    fehler = ""
    for versuch in range(1, VERSUCHE + 1):
        warten = 2 ** versuch + random.uniform(0, 1)
        try:
            with _frei, urllib.request.urlopen(urllib.request.Request(URL, body, headers), timeout=260) as r:
                daten = r.read()
            if daten:
                return daten
            fehler = "leere Antwort"
        except urllib.error.HTTPError as e:
            code, fehler = _fehler(e)
            if e.code in (401, 403) or code.endswith("entitlement_exhausted"):
                raise SuisseAbbruch(fehler) from None
            if e.code not in (429, 500, 503, 504):
                raise SuisseError(fehler) from None
            try:
                warten = max(warten, float(e.headers.get("Retry-After") or 0))
            except ValueError:
                pass
            if warten > MAX_WARTEN:
                raise SuisseAbbruch(f"{fehler} – erst in {warten / 60:.0f} min wieder möglich") from None
        except OSError as e:   # Netzwerk, Zeitüberschreitung
            fehler = str(e)
        if versuch < VERSUCHE:
            time.sleep(warten)
    raise SuisseError(fehler)


def _fehler(e: urllib.error.HTTPError) -> tuple[str, str]:
    try:
        err = json.loads(e.read())["error"]
        code = str(err.get("code", ""))
        return code, f"{code}: {err.get('message', '')} {err.get('detail') or ''}".strip()
    except (ValueError, KeyError, TypeError, AttributeError, OSError):
        return "", f"HTTP {e.code}"


def main() -> None:
    from dotenv import load_dotenv
    load_dotenv(Path(__file__).with_name(".env"))
    if len(sys.argv) < 2 or sys.argv[1].startswith("-"):
        sys.exit(__doc__)
    ziel = Path(sys.argv[1])
    text = sys.argv[2] if len(sys.argv) > 2 else \
        "Wo hän d Schwalbe iiri Näschter baut? Mit was wird s Strau ufglockeret?"
    ziel.mkdir(parents=True, exist_ok=True)
    try:
        schluessel()
        for i, name in enumerate(NAMEN + WEITERE):
            nr = str(i) if i < len(NAMEN) else "x"
            datei = ziel / f"{nr}_{name}_{DIALEKT}.mp3"
            datei.write_bytes(synthese(text, f"suisse-{DIALEKT}-{name}"))
            print(f"  ✓ {datei}", flush=True)
    except (SuisseError, SuisseAbbruch) as e:
        sys.exit(f"✗ Suisse Speech: {e}")


if __name__ == "__main__":
    main()
