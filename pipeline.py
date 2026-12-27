"""
Tiptoi DE → FR / CH Pipeline
==============================
Workflow pro Audiodatei:
  1. GME entpacken      (tttool)
  2. Pro OGG-Datei:
     a) Transkribieren  (faster-whisper, DE) → txt
     b) Übersetzen      (claude -p, DE→Zielsprache) → txt
     c) TTS generieren  (edge-tts)          → mp3
     d) OGG konvertieren (ffmpeg)           → ogg
  3. GME neu packen     (tttool)

Verwendung:
  python pipeline.py 01_input/buch.gme
  python pipeline.py 01_input/buch.gme --language ch
  python pipeline.py 01_input/buch.gme --voice fr-FR-VivienneMultilingualNeural
  python pipeline.py 01_input/buch.gme --whisper-model base
  python pipeline.py 01_input/buch.gme --limit 10
  python pipeline.py 01_input/buch.gme --use-patcher   [ALPHA] Schritt 6 via gme_patch.py statt tttool
  python pipeline.py 01_input/buch.gme --no-fast-tts   Zufällige TTS-Pausen aktivieren (Standard: aus)
"""

import gc
import os
import re
import sys
import json
import random
import struct
import asyncio
import subprocess
import argparse
import zipfile
from collections import Counter
from pathlib import Path

import numpy as np
from resemblyzer import preprocess_wav
from sklearn.cluster import KMeans
from sklearn.metrics import silhouette_score
from sklearn.preprocessing import normalize
from dotenv import load_dotenv
import emoji
import edge_tts
from faster_whisper import WhisperModel

from claude_cli import ClaudeEmpty, ClaudeError, ClaudeTruncated, ask_claude
from stimm_encoder import lade_encoder
import klang
import suisse_speech
from suisse_speech import SuisseAbbruch, ist_suisse, schluessel, synthese

load_dotenv()

# ─── Konfiguration ────────────────────────────────────────────────────────────

BASE_DIR        = Path(__file__).parent
INPUT_DIR       = BASE_DIR / "01_input"
UNPACKED_DIR    = BASE_DIR / "02_unpacked"
OUTPUT_DIR      = BASE_DIR / "06_output"
COLAB_DIR       = BASE_DIR / "07_colab_upload"

TTTOOL          = "tttool"
DEFAULT_LANGUAGE = "fr"
DEFAULT_WHISPER  = "small"
CPU_THREADS      = int(os.getenv("TIPTOI_CPU_THREADS") or 6)   # Whisper: so viele wie echte Kerne
PIPELINE_VERSION     = "v46"  # wird an alle erzeugten Dateinamen angehängt
NOISE_MIX_MIN_SEC    = 0.5    # Geräusch vorne < dieser Wert → kein Mix, nur TTS
NOISE_TAIL_MIN_SEC   = 1.2    # Geräusch hinten: kürzere Reste sind meist abgeschnittene deutsche Wörter
TTS_PARALLEL         = 4      # gleichzeitige edge-tts-Anfragen (nur mit --fast-tts)
BATCH_MAX_CHARS      = 6000   # Übersetzungs-Batch: max. Zeichen pro Anfrage an claude -p
MIN_RESUME_VERSION   = 29     # v29-Transkripte weiterhin gültig (kein Whisper-Neulauf)
                               # Dateien älter als v{MIN_RESUME_VERSION} werden ignoriert
                               # v30: --skip-assemble Flag (für gme_patch.py Workflow)
                               # v32: --use-patcher Flag (ALPHA): Schritt 6 via gme_patch.py
                               # v33: TTS-Resume Fix (OGG bereits vorhanden → überspringen)
                               # v33: --use-patcher-sl Flag: Schritt 6 via gme_patch_same_lenght.py (shift=0)
                               # v34: --fast-tts Flag (Standard: an) – überspringt zufällige TTS-Pausen
                               # v35: kompaktere Ausgaben (Schritt 1–5): Counts statt Einzeldatei-Logs
                               # v36: --use-patcher-sl: sl_lang unterstützt alle 5 Sprachen (fr/ch/vo/by/nd)
                               # v37: Übersetzungs-Batch: zeichenbasiert (BATCH_MAX_CHARS) statt fix 10
                               # v38: Retry auch bei Mistral 503 / unreachable_backend
                               # v39: _ts.json-Resume über Versionen hinweg, BATCH_MAX_CHARS 1600
                               # v40: Tonspuren, die nur in der 2. Audiotabelle stehen, werden mitübersetzt
                               # v41: TTS parallel, Stille gekürzt, Mix vorne+hinten nutzt TTS statt Original
                               # v42: Übersetzung über claude -p statt Mistral API
                               # v43: Geräusche und Musik bleiben erhalten (klang.py)
                               # v44: Rauschsperre für den Hintergrund (klang.py v2)
                               # v45: Aussprache-Liste für Suisse Speech (suisse_speech.py)
                               # v46: Sprache und Musik aneinandergehängt statt gemischt (klang.py)

# Tiptoi-kompatibles OGG-Format (Mono, 22050 Hz)
OGG_CHANNELS   = "1"
OGG_SAMPLERATE = "22050"

# edge-tts liefert ~0.2s Stille vorne, ~0.8s hinten und ~1s zwischen Sätzen.
# Pausen auf 0.45s begrenzen, Ränder auf 0.05s: weniger Bytes → bessere Qualität bei --use-patcher-sl.
TTS_TRIM_FILTER = (
    "silenceremove=start_periods=1:start_threshold=-50dB:start_silence=0.05"
    ":stop_periods=-1:stop_duration=0.45:stop_threshold=-50dB,"
    "areverse,silenceremove=start_periods=1:start_threshold=-50dB:start_silence=0.05,areverse"
)

# ─── Sprach-Konfiguration ─────────────────────────────────────────────────────

LANG_CONFIG = {
    "fr": {
        "voices": [
            "fr-FR-HenriNeural",                  # 0 – m, tiefer Erzähler
            "fr-FR-EloiseNeural",                  # 1 – f, Kinderstimme
            "fr-BE-CharlineNeural",                # 2 – f, jünger (Kind 2)
            "fr-FR-RemyMultilingualNeural",        # 3 – m, natürlich
            "fr-FR-VivienneMultilingualNeural",    # 4 – f, Erzählerin
            "fr-FR-DeniseNeural",                  # 5 – f, warm/reif
            "fr-BE-GerardNeural",                  # 6 – m, belgisch
            "fr-CH-FabriceNeural",                 # 7 – m, Schweizer FR
        ],
        "suffix": "_fr",
        "label": "FR",
        "ziel": "Französische",
        "system_prompt": (
            "Tu es un traducteur pour livres enfants. "
            "Traduis le texte allemand suivant en français naturel et adapté aux enfants. "
            "Réponds uniquement avec la traduction, sans explications."
        ),
    },
    "ch": {
        "voices": [
            "de-CH-JanNeural",                     # 0 – m, Schweizerdeutsch
            "de-CH-LeniNeural",                    # 1 – f, Schweizerdeutsch
            "de-AT-JonasNeural",                   # 2 – m, Österreichisch (näher an CH)
            "de-AT-IngridNeural",                  # 3 – f, Österreichisch
            "de-DE-FlorianMultilingualNeural",     # 4 – m, multilingual
            "de-DE-SeraphinaMultilingualNeural",   # 5 – f, multilingual
            "de-DE-ConradNeural",                  # 6 – m, Hochdeutsch
            "de-DE-KatjaNeural",                   # 7 – f, Hochdeutsch
        ],
        "suffix": "_ch",
        "label": "CH",
        "ziel": "Schweizerdeutsche",
        "system_prompt": (
            "Übersetze die folgenden Tiptoi-Sätze in natürliches Schweizerdeutsch "
            "(Berner Dialekt), verwende einfache Wörter für Kinder und schreibe es so, "
            "wie man es spricht (phonetisch für TTS). "
            "Antworte nur mit der Übersetzung, ohne Erklärungen."
        ),
    },
    "chs": {   # Schweizerdeutsch über Suisse Speech, Dialekt und Prompts in suisse_speech.py
        "voices": suisse_speech.STIMMEN,
        "suffix": "_chs",
        "label": "CH (Suisse Speech)",
        "ziel": suisse_speech.ZIEL,
        "system_prompt": suisse_speech.PROMPT,
    },
    "vo": {
        "voices": [
            "de-DE-FlorianMultilingualNeural",     # 0 – m, multilingual (beste Dialekt-Aussprache)
            "de-DE-SeraphinaMultilingualNeural",   # 1 – f, multilingual
            "de-DE-ConradNeural",                  # 2 – m
            "de-DE-KatjaNeural",                   # 3 – f
            "de-DE-KillianNeural",                 # 4 – m
            "de-DE-AmalaNeural",                   # 5 – f
            "de-CH-JanNeural",                     # 6 – m
            "de-AT-IngridNeural",                  # 7 – f
        ],
        "suffix": "_vo",
        "label": "VO",
        "ziel": "Vogtländische",
        "system_prompt": (
            "Du bist ein Übersetzer für Kinderbücher. Übersetze den folgenden "
            "hochdeutschen Text ins Vogtländische (sächsisch-vogtländischer Dialekt). "
            "Der Text wird von einer Hochdeutsch-TTS-Stimme vorgelesen – schreibe daher "
            "so, dass die Hochdeutsch-Aussprache möglichst vogtländisch klingt.\n\n"
            "Lautregeln:\n"
            "- ei → aa (Stein → Staa, klein → klaa, mein → maa)\n"
            "- au → aa (Baum → Baam, Haus → Haas, laufen → laafn)\n"
            "- eu/äu → aa (Feuer → Faar, Bäume → Bääm)\n"
            "- Weiche Anlaut-Konsonanten: p → b, t → d, k → g (Kuchen → Guchn, Tür → Diir)\n"
            "- ich → isch, nicht → nischd, auch → aa\n"
            "- -chen → -la (Häuschen → Heisla, Hündchen → Hindla)\n"
            "- -en am Ende → -n (laufen → laafn, machen → machn)\n"
            "- Typische Wörter: nu (ja), fei (wirklich), ä weng (ein wenig), "
            "naus (hinaus), nei (hinein), drüm (deshalb), iiberhaapt (überhaupt)\n\n"
            "Verwende einfache, kindgerechte Sprache. "
            "Antworte NUR mit der Übersetzung, ohne Erklärungen."
        ),
    },
    "by": {
        "voices": [
            "de-AT-JonasNeural",                   # 0 – m, Österreichisch (nächst an BY)
            "de-AT-IngridNeural",                  # 1 – f, Österreichisch
            "de-DE-FlorianMultilingualNeural",     # 2 – m, multilingual
            "de-DE-SeraphinaMultilingualNeural",   # 3 – f, multilingual
            "de-CH-JanNeural",                     # 4 – m
            "de-CH-LeniNeural",                    # 5 – f
            "de-DE-ConradNeural",                  # 6 – m
            "de-DE-KatjaNeural",                   # 7 – f
        ],
        "suffix": "_by",
        "label": "BY",
        "ziel": "Bairische",
        "system_prompt": (
            "Du bist ein Übersetzer für Kinderbücher. Übersetze den folgenden "
            "hochdeutschen Text ins Bairische (Oberbairisch, Münchner Raum). "
            "Der Text wird von einer Hochdeutsch-TTS-Stimme vorgelesen – schreibe daher "
            "so, dass die Aussprache möglichst bairisch klingt.\n\n"
            "Lautregeln:\n"
            "- ei → oa (Stein → Stoa, klein → kloa, mein → moa)\n"
            "- ich → i (ich bin → i bin, ich habe → i hob)\n"
            "- nicht → ned, nichts → nix, kein → koa, keine → koane\n"
            "- ist → is, das → des, was → wos, es → as\n"
            "- ein/eine → a/an (ein Hund → a Hund)\n"
            "- haben → ham, geben → gem, gehen → geh\n"
            "- -en → -n (machen → machn, laufen → lafn)\n"
            "- -chen → -l oder -erl (Häuschen → Heisl, Vögelchen → Vogerl)\n"
            "- Typische Wörter: gell (nicht wahr), halt (eben), fei (wirklich), "
            "schaug (schau), a bisserl (ein bisschen), Bua (Junge), Madl (Mädchen), "
            "dahoam (daheim), Gaudi (Spaß)\n\n"
            "Verwende einfache, kindgerechte Sprache. "
            "Antworte NUR mit der Übersetzung, ohne Erklärungen."
        ),
    },
    "nd": {
        "voices": [
            "de-DE-FlorianMultilingualNeural",     # 0 – m, multilingual (beste Dialekt-Aussprache)
            "de-DE-SeraphinaMultilingualNeural",   # 1 – f, multilingual
            "de-DE-KillianNeural",                 # 2 – m
            "de-DE-KatjaNeural",                   # 3 – f
            "de-DE-ConradNeural",                  # 4 – m
            "de-DE-AmalaNeural",                   # 5 – f
            "de-AT-JonasNeural",                   # 6 – m
            "de-CH-LeniNeural",                    # 7 – f
        ],
        "suffix": "_nd",
        "label": "ND",
        "ziel": "Plattdeutsche",
        "system_prompt": (
            "Du bist ein Übersetzer für Kinderbücher. Übersetze den folgenden "
            "hochdeutschen Text ins Plattdeutsche (Nordniederdeutsch / Hamburger Platt). "
            "Der Text wird von einer Hochdeutsch-TTS-Stimme vorgelesen – schreibe daher "
            "so, dass die Aussprache möglichst plattdeutsch klingt.\n\n"
            "Lautregeln (keine hochdeutsche Lautverschiebung!):\n"
            "- machen → maken, Kuchen → Koken, suchen → söken\n"
            "- pf → pp/p (Apfel → Appel, Pferd → Peerd, Pfanne → Pann)\n"
            "- z → t (zu → to, zwei → twee, Zahn → Tahn)\n"
            "- das → dat, was → wat, es → dat/et, ich → ik, auch → ook\n"
            "- ei → ee (Stein → Steen, klein → kleen)\n"
            "- au → uu (Haus → Huus, Maus → Muus)\n"
            "- -chen → -ken (Häuschen → Hüüsken)\n"
            "- Typische Wörter: un (und), is (ist), hett (hat), snacken (sprechen), "
            "kieken (schauen), lütt (klein), groot (groß), Deern (Mädchen), "
            "Jung (Junge), dor (dort), wat (was), nix (nichts)\n\n"
            "Verwende einfache, kindgerechte Sprache. "
            "Antworte NUR mit der Übersetzung, ohne Erklärungen."
        ),
    },
}


# ─── Geräusch-/Copyright-Erkennung ───────────────────────────────────────────

_NOISE_RE = re.compile(
    r"\b(WDR|SWR|NDR|MDR|BR\b|HR\b|RBB|SR\b|copyright|©|Rundfunk)\b",
    re.IGNORECASE,
)
_NOISE_MAX_LEN = 60  # Zeichen – längere Texte sind echter Inhalt

def _is_noise_transcript(text: str) -> bool:
    """True wenn der Text eine Urheberrechts-Einblendung oder Rundfunk-Attribution ist.
    Solche OGGs enthalten Geräusche/Jingles, kein übersetzbarer Sprachinhalt."""
    t = text.strip()
    return bool(t and len(t) <= _NOISE_MAX_LEN and _NOISE_RE.search(t))


# Markdown-Bereinigung vor TTS
_MD_RE = re.compile(
    r'\*{1,3}|_{1,3}|`{1,3}|~~|^\s*#{1,6}\s*'   # **, *, __, _, ```, ##
    r'|[^\x00-\x7F\u00C0-\u024F\u1E00-\u1EFF]',   # Emojis und non-latin Unicode
    re.MULTILINE
)

_PREAMBLE_RE = re.compile(
    r'(^\s*Bien s.r\W+voici|je suis pr.t .* traduire|Voici la traduction|'
    r'Ich bin bereit|Hier ist die .bersetzung|Here is the translation)',
    re.IGNORECASE,
)

def _clean_translation(text: str) -> str:
    """Entfernt Markdown-Formatierung und Emojis aus Übersetzungstext vor TTS.
    Gibt leeren String zurück wenn der Text nur eine Einleitung ohne echten Inhalt ist."""
    cleaned = emoji.replace_emoji(text, replace='')  # Unicode-Emojis entfernen
    cleaned = _MD_RE.sub('', cleaned)
    cleaned = re.sub(r':[a-z_]+:', '', cleaned)       # :emoji_name: Kurzform entfernen
    cleaned = re.sub(r'\s*[–—]\s*', ', ', cleaned)   # Gedankenstrich → Sprechpause
    cleaned = re.sub(r'\s+', ' ', cleaned).strip()
    # Nur Einleitung ohne echten Inhalt (z.B. "Voici la traduction : ...") → überspringen
    if _PREAMBLE_RE.search(cleaned) and len(cleaned) < 200:
        return ''
    return cleaned


# ─── Resume-Hilfsfunktion ─────────────────────────────────────────────────────

def _find_resume(directory: Path, stem: str, ext: str) -> Path | None:
    """Sucht die neueste kompatible Version einer Datei für Resume.
    Akzeptiert Versionen von MIN_RESUME_VERSION bis PIPELINE_VERSION.
    Fallback: unverstionierte Datei (erstellt vor v2.6, gilt als kompatibel).
    Gibt None zurück wenn keine kompatible Datei gefunden wurde."""
    current = int(PIPELINE_VERSION[1:])
    for num in range(current, MIN_RESUME_VERSION - 1, -1):
        f = directory / f"{stem}_v{num}{ext}"
        if f.exists():
            return f
    # Legacy-Fallback: Dateien ohne Versionssuffix (vor v2.6 erstellt)
    legacy = directory / f"{stem}{ext}"
    if legacy.exists():
        return legacy
    return None


# ─── Sprecher-Erkennung (resemblyzer GE2E Embeddings) ────────────────────────

def cluster_speakers(ogg_files: list[Path], num_voices: int) -> tuple[dict[str, int], int, float]:
    """Speaker-Clustering via resemblyzer GE2E Embeddings + KMeans.
    Gibt (voice_map, best_k, best_score) zurück."""
    print(f"  Lade resemblyzer Modell...", flush=True)
    encoder = lade_encoder()

    embeddings: dict[str, np.ndarray] = {}
    for i, ogg in enumerate(ogg_files, 1):
        if i % 100 == 0 or i == len(ogg_files):
            print(f"  Embeddings: {i}/{len(ogg_files)}", flush=True)
        try:
            wav = preprocess_wav(str(ogg))
            if len(wav) < 1600:   # kürzer als 100ms → überspringen
                continue
            embeddings[ogg.stem] = encoder.embed_utterance(wav)
        except Exception:
            continue

    del encoder
    gc.collect()

    if len(embeddings) < 2:
        print("  Zu wenige Sprach-Dateien – verwende eine Stimme.")
        return {}, 1, 0.0

    stems = list(embeddings.keys())
    X     = normalize(np.stack(list(embeddings.values())))

    max_k = min(7, len(stems) - 1, num_voices)   # nie mehr Gruppen als Stimmen
    best_k, best_score = 1, -1.0
    for k in range(2, max_k + 1):
        km    = KMeans(n_clusters=k, random_state=0, n_init="auto").fit(X)
        score = silhouette_score(X, km.labels_)
        if score > best_score:
            best_k, best_score = k, score

    km = KMeans(n_clusters=best_k, random_state=0, n_init="auto").fit(X)
    # Nach Häufigkeit nummerieren: Sprecher 0 = häufigste Stimme im Buch
    nach_haeufigkeit = Counter(int(lbl) for lbl in km.labels_).most_common()
    neu       = {lbl: i for i, (lbl, _) in enumerate(nach_haeufigkeit)}
    voice_map = {stem: neu[int(lbl)] for stem, lbl in zip(stems, km.labels_)}

    counts = [n for _, n in nach_haeufigkeit]
    print(f"  {best_k} Sprecher erkannt (Silhouette {best_score:.2f}):")
    for i, n in enumerate(counts):
        print(f"    Gruppe {i}: {n} Dateien")

    return voice_map, best_k, best_score


def _nur_testlauf(speakers_file: Path, total: int) -> bool:
    """True, wenn speakers.json aus einem kleineren --limit-Lauf stammt und die übrigen Dateien nicht kennt."""
    if not speakers_file.exists():
        return False
    data = json.loads(speakers_file.read_text(encoding="utf-8"))
    if "files" in data:
        return data["files"] < total
    return len(data.get("voice_map", {})) < total / 2   # ältere Datei ohne Anzahl


def save_speakers(voice_map: dict[str, int], speakers_file: Path,
                  num_speakers: int, silhouette: float, files: int) -> None:
    """Speichert Sprecher-Zuordnung sprach-unabhängig als JSON."""
    data = {
        "num_speakers": num_speakers,
        "files": files,   # Anzahl untersuchter Dateien, siehe _nur_testlauf
        "silhouette":   round(silhouette, 3),
        "voice_map":    voice_map,
    }
    speakers_file.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"  Sprecher-Profil gespeichert: {speakers_file.name}")


def load_speakers(speakers_file: Path) -> dict[str, int] | None:
    """Lädt gespeicherte Sprecher-Zuordnung. Gibt None zurück wenn nicht vorhanden."""
    if not speakers_file.exists():
        return None
    data = json.loads(speakers_file.read_text(encoding="utf-8"))
    vm = data.get("voice_map", {})
    print(f"  Sprecher-Profil geladen: {data['num_speakers']} Sprecher "
          f"(Silhouette {data['silhouette']}) – {len(vm)} Dateien")
    return {k: int(v) for k, v in vm.items()}


# ─── GME entpacken ────────────────────────────────────────────────────────────

def unpack_gme(gme_file: Path) -> Path:
    book_name = gme_file.stem
    out_dir = UNPACKED_DIR / book_name
    out_dir.mkdir(parents=True, exist_ok=True)
    gme_abs = str(gme_file.resolve())

    yaml_out = out_dir / f"{book_name}.yaml"
    if yaml_out.exists():
        yaml_out.unlink()
    subprocess.run([TTTOOL, "export", gme_abs, str(yaml_out)], check=True, capture_output=True)

    media_dir = out_dir / "media"
    media_dir.mkdir(exist_ok=True)
    subprocess.run([TTTOOL, "media", "-d", str(media_dir), gme_abs], check=True, capture_output=True)
    extra = extract_second_table(gme_file, media_dir)
    if extra:
        print(f"  {len(extra)} Zusatz-Tonspuren aus der 2. Audiotabelle: {', '.join(extra)}")

    return out_dir


def extract_second_table(gme_file: Path, media_dir: Path) -> list[str]:
    """Extrahiert Tonspuren, die nur in der zweiten Audiotabelle (Header 0x60) stehen.
    tttool media liefert nur die erste Tabelle – abweichende Einträge blieben sonst deutsch.
    Benennung: {buch}_{N+i}.ogg (N = Einträge pro Tabelle), passend zu gme_patch_same_lenght.py."""
    d = gme_file.read_bytes()
    u32 = lambda off: struct.unpack_from("<I", d, off)[0]
    tab1, tab2 = u32(0x04), u32(0x60)
    first = u32(tab1)
    if not tab1 < tab2 < first or first - tab2 != tab2 - tab1:
        return []
    n = (tab2 - tab1) // 8
    known = {u32(tab1 + 8 * i) for i in range(n)}
    keep = lambda x: (0, 255, x, x ^ 255)
    xor = next((x for x in range(256)
                if bytes(b if b in keep(x) else b ^ x for b in d[first:first + 4]) == b"OggS"), None)
    if xor is None:
        return []
    table = bytes(b if b in keep(xor) else b ^ xor for b in range(256))
    names = []
    for i in range(n):
        off, length = u32(tab2 + 8 * i), u32(tab2 + 8 * i + 4)
        if off in known or length == 0:
            continue
        name = f"{gme_file.stem}_{n + i}.ogg"
        (media_dir / name).write_bytes(d[off:off + length].translate(table))
        names.append(name)
    return names


# ─── GME neu packen ───────────────────────────────────────────────────────────

def repack_gme(book_dir: Path, output_dir: Path, suffix: str, tts_dir: Path | None = None) -> Path:
    yaml_files = list(book_dir.glob("*.yaml"))
    if not yaml_files:
        raise FileNotFoundError(f"Keine YAML-Datei in {book_dir} gefunden")

    # Bevorzuge Haupt-YAML (ohne .codes.) gegenüber codes.yaml
    main_yamls = [f for f in yaml_files if ".codes." not in f.name]
    yaml_file = main_yamls[0] if main_yamls else yaml_files[0]
    output_dir.mkdir(parents=True, exist_ok=True)
    out_gme = output_dir / f"{book_dir.name}{suffix}_{PIPELINE_VERSION}.gme"

    print(f"  tttool assemble → {out_gme.name}")

    if tts_dir and tts_dir.exists():
        # Temp-Dir: Original-OGGs + übersetzte OGGs als Overlay – 02_unpacked bleibt unberührt
        import tempfile, shutil
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path  = Path(tmp)
            tmp_media = tmp_path / "media"
            tmp_media.mkdir()
            # Originals verlinken (kein Kopieren → schnell), alle Audioformate
            for audio in (book_dir / "media").iterdir():
                if audio.suffix.lower() in (".ogg", ".wav", ".mp3", ".flac"):
                    (tmp_media / audio.name).symlink_to(audio.resolve())
            # Übersetzte OGGs ersetzen die Symlinks
            for ogg in tts_dir.glob("*.ogg"):
                dest = tmp_media / ogg.name
                if dest.exists() or dest.is_symlink():
                    dest.unlink()
                shutil.copy2(ogg, dest)
            # YAML in Temp-Dir kopieren (tttool liest media/ relativ zur YAML)
            tmp_yaml = tmp_path / yaml_file.name
            shutil.copy2(yaml_file, tmp_yaml)
            subprocess.run(
                [TTTOOL, "assemble", str(tmp_yaml), str(out_gme)],
                check=True,
            )
    else:
        subprocess.run(
            [TTTOOL, "assemble", str(yaml_file), str(out_gme)],
            check=True,
        )
    return out_gme


# ─── Pro-Datei: Transkription ─────────────────────────────────────────────────

def transcribe_one(ogg_file: Path, model: WhisperModel, transcript_file: Path) -> str:
    if transcript_file.exists():
        return transcript_file.read_text(encoding="utf-8")

    segments, _ = model.transcribe(str(ogg_file), language="de")
    text = " ".join(s.text for s in segments).strip()
    transcript_file.write_text(text, encoding="utf-8")
    return text


# ─── Pro-Datei: Übersetzung ───────────────────────────────────────────────────

def translate_one(text: str, translation_file: Path, system_prompt: str) -> str:
    if translation_file.exists():
        return translation_file.read_text(encoding="utf-8")
    translated = ask_claude(system_prompt, text) if text.strip() else ""
    translation_file.write_text(translated, encoding="utf-8")
    return translated


# ─── Batch-Übersetzung ────────────────────────────────────────────────────────

def translate_batch(
    pending: list[tuple[str, Path]],   # (text, translation_file)
    system_prompt: str,
    ziel: str,                         # Zielsprache, z.B. "Französische"
) -> None:
    """Übersetzt pending-Texte in Batches. Bereits vorhandene Dateien werden übersprungen."""
    already_done = sum(1 for _, f in pending if f.exists())
    todo = [(t, f) for t, f in pending if not f.exists() and t.strip()]

    if not todo:
        if already_done:
            print(f"  Alle {already_done} bereits übersetzt → übersprungen.", flush=True)
        return

    if already_done:
        print(f"  {already_done} übersprungen (Resume), {len(todo)} werden übersetzt.", flush=True)

    batches: list[list] = []
    current: list = []
    current_chars = 0
    for item in todo:
        text, _ = item
        if current and current_chars + len(text) > BATCH_MAX_CHARS:
            batches.append(current)
            current, current_chars = [item], len(text)
        else:
            current.append(item)
            current_chars += len(text)
    if current:
        batches.append(current)

    total_batches = len(batches)
    print(f"  Batch-Übersetzung: {len(todo)} Texte in {total_batches} Batches (max. {BATCH_MAX_CHARS} Zeichen)", flush=True)

    for b_num, batch in enumerate(batches, 1):

        numbered = "\n\n".join(
            f"<<<{i+1}>>>\n{text}" for i, (text, _) in enumerate(batch)
        )
        user_msg = (
            f"Übersetze jeden der folgenden {len(batch)} deutschen Texte einzeln ins {ziel}. "
            f"Antworte exakt in diesem Format – behalte die Marker <<<N>>> bei:\n\n{numbered}"
        )

        try:
            result = ask_claude(system_prompt, user_msg)
        except (ClaudeTruncated, ClaudeEmpty) as e:
            print(f"  ⚠ Batch {b_num}: {e} → Texte einzeln", flush=True)
            result = ""

        # ─── Antwort parsen ───────────────────────────────────────────────────
        antworten = {int(n): a.strip() for n, a in re.findall(r"<<<(\d+)>>>(.*?)(?=<<<\d+>>>|\Z)", result, re.S)}
        fehlend = []
        for i, (text, translation_file) in enumerate(batch, 1):   # erst alles Brauchbare sichern
            if antworten.get(i):
                translation_file.write_text(antworten[i], encoding="utf-8")
            else:
                fehlend.append((text, translation_file))
        parsed_ok = len(batch) - len(fehlend)
        for text, translation_file in fehlend:   # fehlt oder leer → Einzelaufruf
            print(f"  ⚠ Keine Antwort für {translation_file.stem} – Einzelaufruf", flush=True)
            try:
                translate_one(text, translation_file, system_prompt)
            except (ClaudeTruncated, ClaudeEmpty) as e:
                print(f"  ⚠ {translation_file.stem}: {e} – bleibt offen, beim nächsten Start neuer Versuch", flush=True)

        print(f"  Batch {b_num}/{total_batches}: {parsed_ok}/{len(batch)} OK", flush=True)


# ─── Pro-Datei: TTS ───────────────────────────────────────────────────────────

async def tts_one(fr_text: str, mp3_file: Path, voice: str, retries: int = 3) -> bool:
    """Gibt True zurück bei Erfolg, False wenn alle Retries fehlschlagen."""
    if mp3_file.exists():
        return True
    last_err = None
    # Erst in .part schreiben: ein Abbruch hinterlässt so nie eine halbe MP3, die Resume für fertig hält
    part = mp3_file.with_name(mp3_file.name + ".part")
    for attempt in range(1, retries + 1):
        try:
            if ist_suisse(voice):
                part.write_bytes(await asyncio.to_thread(synthese, fr_text, voice))
            else:
                communicator = edge_tts.Communicate(fr_text, voice=voice)
                await communicator.save(str(part))
            if part.exists() and part.stat().st_size > 0:
                part.replace(mp3_file)
                return True
        except SuisseAbbruch:
            raise
        except Exception as e:
            last_err = e
        part.unlink(missing_ok=True)
        if attempt < retries:
            wait = attempt * 5 + random.uniform(0, 2)
            print(f"    ⚠ TTS Fehler (Versuch {attempt}/{retries}), warte {wait:.1f}s: {mp3_file.name} ({last_err})", flush=True)
            await asyncio.sleep(wait)
    print(f"    ✗ TTS endgültig fehlgeschlagen: {mp3_file.name} ({last_err})", flush=True)
    return False


# ─── Speech-Timestamps laden (aus Colab _ts.json) ────────────────────────────

def _get_speech_timing(stem: str, transcripts_dir: Path) -> tuple[float, float, float] | None:
    """Lädt Speech-Timestamps aus Colab-generierter JSON.
    Gibt (speech_start, speech_end, total_duration) oder None zurück."""
    ts_file = _find_resume(transcripts_dir, stem, "_ts.json")
    if ts_file is None:
        return None
    data = json.loads(ts_file.read_text(encoding="utf-8"))
    return data.get("start", 0.0), data.get("end", 0.0), data.get("duration", 0.0)


# ─── Pro-Datei: OGG konvertieren ──────────────────────────────────────────────

def convert_to_ogg(mp3_file: Path, ogg_file: Path):
    subprocess.run(
        [
            "ffmpeg", "-nostdin", "-y", "-i", str(mp3_file),
            "-af", TTS_TRIM_FILTER,
            "-c:a", "libvorbis",
            "-ac", OGG_CHANNELS,
            "-ar", OGG_SAMPLERATE,
            "-q:a", "4",
            str(ogg_file),
        ],
        check=True,
        capture_output=True,
    )


# ─── Gemischtes OGG: Original-Geräusch + TTS-Stimme ─────────────────────────

def mix_with_original(original_ogg: Path, mp3_file: Path, ogg_out: Path,
                      start: float, end: float, duration: float) -> bool:
    """Mischt Original-Geräusch mit TTS-Stimme via ffmpeg concat.
    Gibt True zurück wenn Mix sinnvoll, False wenn einfaches convert_to_ogg besser."""
    has_noise_start = start > NOISE_MIX_MIN_SEC
    has_noise_end   = duration - end > NOISE_TAIL_MIN_SEC

    if not has_noise_start and not has_noise_end:
        return False  # kein nennenswertes Geräusch → normaler TTS-Pfad

    # Eingaben: 0 = Original, 1 = TTS
    inputs = [str(original_ogg), str(mp3_file)]
    fmt    = f"aformat=sample_rates={OGG_SAMPLERATE}:channel_layouts=mono"
    parts  = [f"[1:a]{TTS_TRIM_FILTER},{fmt}[tts]"]
    labels = "[tts]"
    if has_noise_start:
        parts.append(f"[0:a]atrim=0:{start},asetpts=PTS-STARTPTS,{fmt}[n1]")
        labels = "[n1]" + labels
    if has_noise_end:
        parts.append(f"[0:a]atrim={end},asetpts=PTS-STARTPTS,{fmt}[n2]")
        labels += "[n2]"
    parts.append(f"{labels}concat=n={labels.count('[')}:v=0:a=1[out]")
    filt = ";".join(parts)

    cmd = ["ffmpeg", "-nostdin", "-y"]
    for inp in inputs:
        cmd += ["-i", inp]
    cmd += ["-filter_complex", filt, "-map", "[out]",
            "-c:a", "libvorbis", "-ar", OGG_SAMPLERATE, "-ac", OGG_CHANNELS, "-q:a", "4",
            str(ogg_out)]
    subprocess.run(cmd, check=True, capture_output=True)
    return True


# ─── Hauptprogramm ────────────────────────────────────────────────────────────

async def run(gme_path: Path, language: str, voice_override: str | None,
              whisper_model: str, limit: int = 0, skip_assemble: bool = False,
              offline: bool = False, use_patcher: bool = False,
              use_patcher_sl: bool = False, min_k: int = 4,
              fast_tts: bool = True, keep_sounds: bool = True):
    if not gme_path.exists():
        print(f"Fehler: Datei nicht gefunden: {gme_path}")
        sys.exit(1)
    if ist_suisse(voice_override or LANG_CONFIG[language]["voices"][0]):
        schluessel()   # fehlt er, gleich abbrechen statt erst nach der Transkription

    # GME-Datei umbenennen: Umlaute + Leerzeichen entfernen
    def _sanitize(name: str) -> str:
        for a, b in [("ä","ae"),("ö","oe"),("ü","ue"),("Ä","Ae"),("Ö","Oe"),("Ü","Ue"),("ß","ss")]:
            name = name.replace(a, b)
        return name.replace(" ", "_")

    safe_stem = _sanitize(gme_path.stem)
    if safe_stem != gme_path.stem:
        new_gme_path = gme_path.with_name(safe_stem + gme_path.suffix)
        gme_path.rename(new_gme_path)
        gme_path = new_gme_path
        print(f"  Datei umbenannt → {gme_path.name}")

    cfg        = LANG_CONFIG[language]
    label_lang = cfg["label"]
    voices     = cfg["voices"]

    book = gme_path.stem

    # Pro-Buch und pro-Sprache Unterordner
    transcripts_dir = BASE_DIR / "03_transcripts" / book
    translated_dir  = BASE_DIR / "04_translated"  / book / language
    tts_dir         = BASE_DIR / "05_tts_output"  / book / language

    transcripts_dir.mkdir(parents=True, exist_ok=True)
    translated_dir.mkdir(parents=True, exist_ok=True)
    tts_dir.mkdir(parents=True, exist_ok=True)

    print(f"\n{'='*55}")
    print(f"  Tiptoi DE→{label_lang}: {gme_path.name}")
    print(f"  Whisper: {whisper_model}")
    if limit:
        print(f"  Testmodus: nur {limit} Dateien")
    print(f"{'='*55}\n")

    # Schritt 1: GME entpacken
    print("── Schritt 1: GME entpacken ──")
    book_dir  = unpack_gme(gme_path)
    media_dir = book_dir / "media"
    all_oggs  = sorted(media_dir.rglob("*.ogg"))
    total_all = len(all_oggs)
    if limit:
        ogg_files = all_oggs[:limit]
    else:
        ogg_files = all_oggs
    total = len(ogg_files)
    limit_note = f" (Testmodus: {limit} von {total_all})" if limit else ""
    print(f"  {total_all} OGG-Dateien entpackt{limit_note}.\n")

    if not ogg_files:
        print("Keine OGG-Dateien gefunden – abgebrochen.")
        sys.exit(1)

    # Colab-Pause: prüfen ob Transkripte + Übersetzungen bereits vorhanden
    if not offline:
        missing_transcripts  = sum(1 for f in ogg_files if not _find_resume(transcripts_dir, f.stem, ".txt"))
        if missing_transcripts > 0:
            print(f"── Schritt 2+3: Colab-Upload vorbereiten ──")

            # ZIP erstellen (book ist bereits sanitiert)
            upload_dir = COLAB_DIR / book
            upload_dir.mkdir(parents=True, exist_ok=True)
            zip_path = upload_dir / f"{book}_ogg.zip"
            print(f"  Erstelle ZIP: {zip_path.name} ...", flush=True)
            with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
                for ogg in ogg_files:
                    zf.write(ogg, ogg.name)
            print(f"  ✓ {len(ogg_files)} OGGs gezippt ({zip_path.stat().st_size // 1024 // 1024} MB)")

            # colab_config.py schreiben
            config_path = upload_dir / "colab_config.py"
            config_path.write_text(
                f'BOOK    = "{book}"\n'
                f'VERSION = "{PIPELINE_VERSION}"\n'
                f'LANG    = "{language}"\n'
                f'MIN_K   = {min_k}\n',
                encoding="utf-8",
            )
            print(f"  ✓ Konfig:     {config_path.name}")
            print()
            print(f"  Fehlende Transkripte: {missing_transcripts}/{total}")
            print()
            print(f"  → colab_pipeline_example.ipynb in Colab öffnen (Laufzeit: T4 GPU)")
            print(f"  → Konfig-Zelle: BOOKS = ['{book}'], VERSION = '{PIPELINE_VERSION}', HF_TOKEN eintragen")
            print(f"  → Zelle 0 ausführen, nach dem Neustart Strg+F9 (GME wird vom Ravensburger-Server geladen)")
            print()
            print(f"  Die letzte Zelle lädt {book}_transcripts.zip im Browser herunter")
            print(f"  ZIP enthält:")
            print(f"    {{stem}}_{PIPELINE_VERSION}.txt      → Transkripte")
            print(f"    {{stem}}_{PIPELINE_VERSION}_ts.json  → Sprach-Timestamps (für Geräusch-Mix)")
            print(f"    speakers.json              → Sprecher-Zuordnung (für TTS-Stimmen)")
            print()
            print(f"  ZIP entpacken nach:")
            print(f"    03_transcripts/{book}/")
            print(f"  (Übersetzung Schritt 4 läuft danach automatisch lokal mit claude -p)")
            print()
            print(f"  Danach erneut starten:")
            print(f"    python pipeline.py \"{gme_path}\" --language {language}")
            print()
            print(f"  Für lokalen Offline-Lauf (kein Colab):")
            print(f"    python pipeline.py \"{gme_path}\" --language {language} --offline")
            sys.exit(0)

    # Schritt 2: Pass 1 – Sprecher-Erkennung
    # Colab-Lauf: speakers.json kommt von Pyannote (Colab) → nur laden, kein lokales Clustering
    # Offline-Lauf: lokales Clustering mit resemblyzer
    speakers_file = transcripts_dir / "speakers.json"
    if voice_override:
        voice_map: dict[str, int] = {}
        print(f"── Schritt 2: Stimme manuell: {voice_override} ──\n")
    else:
        if offline and _nur_testlauf(speakers_file, total):
            print("  speakers.json stammt aus einem kürzeren Testlauf → Sprecher-Analyse neu")
            existing = None
        else:
            existing = load_speakers(speakers_file)
        if existing is not None:
            print(f"── Schritt 2: Sprecher-Profil vorhanden → übersprungen (speakers.json) ──\n")
            voice_map = existing
        elif offline:
            print(f"── Schritt 2: Sprecher-Analyse lokal ({total} Dateien, resemblyzer) ──")
            voice_map, n_spk, sil = cluster_speakers(ogg_files, num_voices=len(voices))
            save_speakers(voice_map, speakers_file, n_spk, sil, total)
            print()
        else:
            print(f"── Schritt 2: Kein speakers.json – alle Dateien erhalten Stimme 0 ──\n")
            voice_map = {}

    def voice_for(stem: str) -> str:
        if voice_override:
            return voice_override
        idx = voice_map.get(stem, 0)
        return voices[min(idx, len(voices) - 1)]

    # Schritt 3: Whisper laden + Pass 2 – Transkription aller Dateien
    print(f"── Schritt 3: Whisper-Modell laden ({whisper_model}) ──")
    whisper = WhisperModel(whisper_model, device="cpu", compute_type="int8", cpu_threads=CPU_THREADS, num_workers=1)

    print(f"\n── Schritt 3: Transkription ({total} Dateien) ──")
    pending_translation: list[tuple[str, Path]] = []   # (text, translation_file)
    noise_stems: set[str] = set()  # Geräusch-/Copyright-Stems → Original-OGG beibehalten
    resume_transcribed = 0
    new_transcribed    = 0
    noise_count        = 0

    for i, ogg_file in enumerate(ogg_files, 1):
        key          = ogg_file.stem
        new_transcript_f  = transcripts_dir / f"{key}_{PIPELINE_VERSION}.txt"
        new_translation_f = translated_dir  / f"{key}_{PIPELINE_VERSION}.txt"
        transcript_f  = _find_resume(transcripts_dir, key, ".txt") or new_transcript_f
        translation_f = _find_resume(translated_dir,  key, ".txt") or new_translation_f

        is_resume = transcript_f.exists()
        if new_transcribed > 0 and (i % 100 == 0 or i == total):
            print(f"  Whisper: {i}/{total}", flush=True)

        text = transcribe_one(ogg_file, whisper, transcript_f)
        if is_resume:
            resume_transcribed += 1
        else:
            new_transcribed += 1

        if not text.strip() or _is_noise_transcript(text):
            if _is_noise_transcript(text):
                noise_stems.add(key)
                noise_count += 1
            new_translation_f.write_text("", encoding="utf-8")
            continue

        pending_translation.append((text, translation_f))

    # Whisper-Modell aus RAM freigeben bevor die Übersetzung startet
    del whisper
    gc.collect()

    # Schritt-3-Summary
    if resume_transcribed == total:
        print(f"  Alle {total} übersprungen (Resume).", flush=True)
    else:
        _parts = []
        if new_transcribed:
            _parts.append(f"{new_transcribed} neu transkribiert")
        if resume_transcribed:
            _parts.append(f"{resume_transcribed} übersprungen (Resume)")
        if noise_count:
            _parts.append(f"{noise_count} Geräusch/Copyright ignoriert")
        print(f"  {', '.join(_parts)}.", flush=True)
    print(f"  Whisper-Modell aus RAM entladen.", flush=True)

    # Schritt 3b: Geräusche, Lieder und Hintergrundmusik erkennen
    klang_daten: dict[str, dict] = {}
    mix_datei = tts_dir / "mix.json"   # Spuren, deren OGG schon zusammengesetzt ist
    gemischt: dict[str, int] = json.loads(mix_datei.read_text(encoding="utf-8")) if mix_datei.exists() else {}
    if keep_sounds:
        print(f"\n── Schritt 3b: Sprache von Geräuschen trennen ──", flush=True)
        klang_json = transcripts_dir / "klang.json"

        def _text(stem: str) -> str:
            f = _find_resume(transcripts_dir, stem, ".txt")
            return f.read_text(encoding="utf-8") if f else ""

        klang_daten = klang.einordnen(ogg_files, _text, klang_json, CPU_THREADS)
        klang.trennen(ogg_files, klang_daten, klang_json, CPU_THREADS)
        klang.nachhoeren(ogg_files, klang_daten, _text, klang_json, lambda: WhisperModel(
            whisper_model, device="cpu", compute_type="int8", cpu_threads=CPU_THREADS, num_workers=1))
        gc.collect()
        arten = Counter(klang_daten[f.stem]["art"] for f in ogg_files)
        print(f"  {arten['klang']} Geräusche/Lieder (Original bleibt), {arten['gemischt']} Sprache mit Musik/Geräusch, "
              f"{arten['sprache']} reine Sprache  →  {klang_json.name}", flush=True)
        nur_klang = {f.stem for f in ogg_files if klang_daten[f.stem]["art"] == "klang"}
        pending_translation = [(t, f) for t, f in pending_translation
                               if re.sub(r"_v\d+$", "", f.stem) not in nur_klang]
        ogg_files = [f for f in ogg_files if f.stem not in nur_klang]
        total = len(ogg_files)

        # Vertonungen aus älteren Läufen beiseitelegen: Geräusche ganz, bei Mischungen nur das OGG
        alt_dir, verschoben = tts_dir / "verworfen", 0
        for f in list(tts_dir.iterdir()):
            stem = re.sub(r"_v\d+$", "", f.stem)
            if not f.is_file() or f.suffix not in (".mp3", ".ogg"):
                continue
            unpassend = f.suffix == ".ogg" and klang_daten.get(stem, {}).get("art") == "gemischt" \
                and gemischt.get(stem) != klang.VERSION
            if stem in nur_klang or unpassend:
                alt_dir.mkdir(exist_ok=True)
                if (alt_dir / f.name).exists():
                    f.unlink()   # frühere Mischung, wird gleich neu erzeugt
                else:
                    f.replace(alt_dir / f.name)
                verschoben += 1
        if verschoben:
            print(f"  {verschoben} alte Vertonungen nach {alt_dir.name}/ verschoben", flush=True)

    # Schritt 4: Pass 3 – Batch-Übersetzung (claude -p)
    print(f"\n── Schritt 4: Pass 3 – Batch-Übersetzung (claude -p) ──")
    translate_batch(pending_translation, cfg["system_prompt"], cfg["ziel"])

    # Schritt 5: Pass 4 – TTS + OGG pro Datei
    # Alte falsche TTS-Dateien für Geräusch/Copyright-Stems aufräumen
    if noise_stems and tts_dir.exists():
        cleaned = 0
        for f in tts_dir.iterdir():
            if not f.is_file() or f.suffix not in (".mp3", ".ogg"):
                continue
            stem_base = re.sub(r"_v\d+$", "", f.stem)
            if stem_base in noise_stems:
                f.unlink()
                cleaned += 1
        if cleaned:
            print(f"  {cleaned} alte TTS-Dateien für {len(noise_stems)} Copyright-Stems gelöscht", flush=True)

    def _short_voice(v: str) -> str:
        name = v.split('-', 2)[2]
        return name.replace('MultilingualNeural', '').replace('Neural', '')

    voice_dist    = Counter(_short_voice(voice_for(f.stem)) for f in ogg_files)
    voice_summary = ', '.join(f"{v}: {n}" for v, n in voice_dist.most_common())
    pause_mode    = "ohne Pausen" if fast_tts else "mit Pausen (--no-fast-tts)"

    print(f"\n── Schritt 5: TTS / OGG-Konvertierung ──")
    print(f"  Modus: {pause_mode}")
    print(f"  Stimmen: {voice_summary}")

    failed_tts: list[tuple] = []  # (ogg_file, key, translated, mp3_file, voice, i)

    async def _process_tts(ogg_file, key, translated, mp3_file, voice, ogg_out, i, is_retry=False):
        if is_retry:
            print(f"  [RETRY {i}/{total}] {ogg_file.name}", flush=True)
        if not await tts_one(translated, mp3_file, voice):
            return False
        if mp3_file.exists() and mp3_file.stat().st_size == 0:
            print(f"    ⚠ Leere MP3 – lösche und überspringe: {mp3_file.name}", flush=True)
            mp3_file.unlink()
            return False
        if klang_daten.get(key, {}).get("art") == "gemischt":
            try:
                klang.zusammensetzen(ogg_file, mp3_file, ogg_out, klang_daten[key],
                              ogg_file.stat().st_size if use_patcher_sl else None)
                gemischt[key] = klang.VERSION
                mix_datei.write_text(json.dumps(gemischt), encoding="utf-8")
                return True
            except (subprocess.CalledProcessError, OSError, ValueError) as e:
                print(f"    ⚠ Zusammensetzen fehlgeschlagen ({e}) – nur Stimme: {ogg_file.name}", flush=True)
        if mp3_file.exists():
            try:
                timing = _get_speech_timing(key, transcripts_dir)
                if timing:
                    mixed = mix_with_original(ogg_file, mp3_file, ogg_out, *timing)
                    if mixed:
                        print(f"    ✓ Mix: Geräusch+Stimme ({timing[0]:.1f}s–{timing[1]:.1f}s / {timing[2]:.1f}s)", flush=True)
                    else:
                        convert_to_ogg(mp3_file, ogg_out)
                else:
                    convert_to_ogg(mp3_file, ogg_out)
            except subprocess.CalledProcessError as e:
                print(f"    ⚠ ffmpeg Fehler ({e.returncode}) – überspringe: {ogg_file.name}", flush=True)
                if mp3_file.exists():
                    mp3_file.unlink()
        return True

    # MP3s vorab parallel erzeugen; die Schleife unten findet sie per Resume und konvertiert nur noch
    if fast_tts:
        sem, jobs = asyncio.Semaphore(TTS_PARALLEL), []

        async def _prefetch(text: str, mp3: Path, voice: str) -> None:
            async with sem:
                await tts_one(text, mp3, voice)

        for ogg_file in ogg_files:
            key   = ogg_file.stem
            ogg   = tts_dir / ogg_file.name
            tr_f  = _find_resume(translated_dir, key, ".txt")
            if tr_f is None or _find_resume(tts_dir, key, ".mp3") or (ogg.exists() and ogg.stat().st_size > 0):
                continue
            text = _clean_translation(tr_f.read_text(encoding="utf-8"))
            if text:
                jobs.append(_prefetch(text, tts_dir / f"{key}_{PIPELINE_VERSION}.mp3", voice_for(key)))
        if jobs:
            print(f"  {len(jobs)} MP3s werden erzeugt ({TTS_PARALLEL} parallel) ...", flush=True)
            await asyncio.gather(*jobs)

    tts_skipped = 0
    tts_done    = 0
    for i, ogg_file in enumerate(ogg_files, 1):
        key           = ogg_file.stem
        translation_f = _find_resume(translated_dir, key, ".txt") or (translated_dir / f"{key}_{PIPELINE_VERSION}.txt")
        mp3_file      = _find_resume(tts_dir, key, ".mp3")         or (tts_dir / f"{key}_{PIPELINE_VERSION}.mp3")
        ogg_out       = tts_dir / ogg_file.name   # nie in media_dir schreiben → Originals bleiben erhalten
        voice         = voice_for(key)

        # Resume: OGG existiert bereits → TTS + Konvertierung überspringen
        if ogg_out.exists() and ogg_out.stat().st_size > 0:
            tts_skipped += 1
        else:
            if not translation_f.exists():
                pass
            else:
                translated_text = _clean_translation(translation_f.read_text(encoding="utf-8"))
                if translated_text:
                    ok = await _process_tts(ogg_file, key, translated_text, mp3_file, voice, ogg_out, i)
                    if ok:
                        tts_done += 1
                    elif not mp3_file.exists():
                        failed_tts.append((ogg_file, key, translated_text, mp3_file, voice, ogg_out, i))

                    if not fast_tts:
                        await asyncio.sleep(random.uniform(1.5, 3.0))

        if i % 100 == 0 or i == total:
            print(f"  TTS: {i}/{total} · {tts_done} neu · {tts_skipped} übersprungen | {voice_summary}", flush=True)

    # Schritt-5-Summary
    failed_note = f", {len(failed_tts)} fehlgeschlagen" if failed_tts else ""
    if tts_skipped == total:
        print(f"  Alle {total} übersprungen (Resume).", flush=True)
    elif tts_skipped > 0:
        print(f"  {tts_done} erzeugt, {tts_skipped} übersprungen (Resume){failed_note}.", flush=True)
    else:
        print(f"  {tts_done} erzeugt{failed_note}.", flush=True)

    # Retry-Durchlauf für fehlgeschlagene TTS-Dateien
    if failed_tts:
        print(f"\n── Schritt 5b: TTS-Retry für {len(failed_tts)} fehlgeschlagene Datei(en) ──")
        for ogg_file, key, translated, mp3_file, voice, ogg_out, i in failed_tts:
            if not fast_tts:
                await asyncio.sleep(random.uniform(5.0, 10.0))
            await _process_tts(ogg_file, key, translated, mp3_file, voice, ogg_out, i, is_retry=True)

    # Schritt 6: GME neu packen
    if skip_assemble:
        print(f"\n── Schritt 6: GME neu packen – ÜBERSPRUNGEN (--skip-assemble) ──")
        print(f"  OGGs liegen in: {book_dir / 'media'}")
        print(f"  Weiter mit: python gme_patcher/gme_patch.py 01_input/{gme_path.name} {book_dir}/media/ 06_output/...")
    elif use_patcher_sl:
        print(f"\n── Schritt 6: GME neu packen via gme_patch_same_lenght.py (shift=0) ──")
        sys.path.insert(0, str(BASE_DIR / "gme_patcher_same_lenght"))
        from gme_patch_same_lenght import patch_gme as _patch_gme_sl
        OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
        out_gme = OUTPUT_DIR / f"{book}{cfg['suffix']}_sl_{PIPELINE_VERSION}.gme"
        # max_diff=inf: niemals interaktives Menü → Retranslation (claude -p) → Truncate
        # Alle 5 LANG_CONFIG-Sprachen erlaubt; Fallback auf 'fr' wenn unbekannt
        sl_lang = language if language in LANG_CONFIG else "fr"
        _patch_gme_sl(
            gme_path, tts_dir, out_gme,
            voice=cfg["voices"][0],
            lang=sl_lang,
            max_diff=float("inf"),
            speakers_json=speakers_file if speakers_file.exists() else None,
            transcripts_dir=transcripts_dir if transcripts_dir.exists() else None,
        )
        print(f"\n{'='*55}")
        print(f"  Fertig! Neue GME-Datei (same-length):")
        print(f"  {out_gme}")
        print(f"{'='*55}\n")
    elif use_patcher:
        print(f"\n── Schritt 6: GME neu packen via gme_patch.py ──")
        sys.path.insert(0, str(BASE_DIR / "gme_patcher"))
        from gme_patch import patch_gme as _patch_gme
        OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
        out_gme = OUTPUT_DIR / f"{book}{cfg['suffix']}_p_{PIPELINE_VERSION}.gme"
        result = _patch_gme(gme_path, tts_dir, out_gme, force=True)
        if result["mode"] == "aborted":
            print("  Abgebrochen – keine GME erzeugt.")
        else:
            out_gme = result["output"]
            label = " (experimentell)" if result["mode"] == "experimental" else ""
            print(f"\n{'='*55}")
            print(f"  Fertig! Neue GME-Datei{label}:")
            print(f"  {out_gme}")
            print(f"{'='*55}\n")
    else:
        print(f"\n── Schritt 6: GME neu packen ──")
        out_gme = repack_gme(book_dir, OUTPUT_DIR, cfg["suffix"], tts_dir=tts_dir)
        print(f"\n{'='*55}")
        print(f"  Fertig! Neue GME-Datei:")
        print(f"  {out_gme}")
        print(f"{'='*55}\n")


def main():
    parser = argparse.ArgumentParser(description="Tiptoi GME DE→FR/CH Übersetzer")
    parser.add_argument("gme", help="Pfad zur GME-Datei (z.B. 01_input/buch.gme)")
    parser.add_argument(
        "-l", "--language",
        default=DEFAULT_LANGUAGE,
        choices=list(LANG_CONFIG.keys()),
        help=f"Zielsprache (Standard: {DEFAULT_LANGUAGE})",
    )
    parser.add_argument(
        "--voice",
        default=None,
        help="edge-tts Stimme (überschreibt Sprachstandard)",
    )
    parser.add_argument(
        "--whisper-model",
        default=DEFAULT_WHISPER,
        choices=["tiny", "base", "small", "medium", "large-v3-turbo"],
        help=f"Whisper-Modell (Standard: {DEFAULT_WHISPER})",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=0,
        metavar="N",
        help="Nur die ersten N Audiodateien verarbeiten (0 = alle)",
    )
    parser.add_argument(
        "--skip-assemble",
        action="store_true",
        help="Schritt 6 (tttool assemble) überspringen – OGGs bleiben in 02_unpacked/.../media/ für gme_patch.py",
    )
    parser.add_argument(
        "--offline",
        action="store_true",
        help="Alles lokal ausführen (Whisper), keine Colab-Pause",
    )
    parser.add_argument(
        "--use-patcher",
        action="store_true",
        help="[ALPHA] Schritt 6: gme_patch.py statt tttool assemble – erhält Spiele (Binary-Patch)",
    )
    parser.add_argument(
        "--use-patcher-sl",
        action="store_true",
        help="Schritt 6: gme_patch_same_lenght.py – shift=0, Spieldaten unverändert (Audio auf Originalgröße angepasst)",
    )
    parser.add_argument(
        "--min-k",
        type=int,
        default=4,
        metavar="K",
        help="Minimale Sprecher-Anzahl für Clustering (Standard: 4); wird in colab_config.py geschrieben",
    )
    parser.add_argument(
        "--fast-tts",
        dest="fast_tts",
        default=True,
        action=argparse.BooleanOptionalAction,
        help="Zufällige Pausen zwischen TTS-Anfragen überspringen (Standard: an). --no-fast-tts aktiviert die Pausen.",
    )
    parser.add_argument(
        "--sounds",
        dest="keep_sounds",
        default=True,
        action=argparse.BooleanOptionalAction,
        help="Geräusche, Lieder und Hintergrundmusik erhalten, nur Sprache ersetzen (Standard: an)",
    )
    args = parser.parse_args()
    try:
        asyncio.run(run(Path(args.gme), args.language, args.voice, args.whisper_model, args.limit, args.skip_assemble, args.offline, args.use_patcher, args.use_patcher_sl, args.min_k, args.fast_tts, args.keep_sounds))
    except SuisseAbbruch as e:
        sys.exit(f"\n✗ Suisse Speech: {e}\n  Danach denselben Befehl erneut starten, fertige Schritte werden übersprungen.")
    except ClaudeError as e:
        sys.exit(f"\n✗ Übersetzung abgebrochen: {e}\n  Später denselben Befehl erneut starten, fertige Schritte werden übersprungen.")


if __name__ == "__main__":
    main()
