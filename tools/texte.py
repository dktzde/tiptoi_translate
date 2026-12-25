#!/usr/bin/env python3
"""Übersetzen von Hand: Texte als nummerierte Liste ausgeben und Übersetzung einlesen.

  python tools/texte.py export BUCH          → 04_translated/BUCH/texte.tsv  (nr, Sekunden, deutsch)
  python tools/texte.py import BUCH fr       → prüft 04_translated/BUCH/fr_*.tsv
  python tools/texte.py import BUCH fr --write  → schreibt 04_translated/BUCH/fr/*.txt

Format der Übersetzungsdateien (mehrere Teile möglich: fr_1.tsv, fr_2.tsv …):  nr<TAB>Übersetzung
Ein "-" lässt die Originalspur stehen (Geräusche, Musik, Reste anderer Bücher).
Gleiche deutsche Texte stehen nur einmal in der Liste und werden allen Spuren zugeordnet.
Ein erneuter Export behält die Nummern bekannter Texte, neue Texte bekommen neue Nummern am Ende.
Geänderte Übersetzungen verwerfen die alte Vertonung der Spur.
"""
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
MAX_ZEICHEN_PRO_SEK = 24
WERBUNG = re.compile(r"\b(WDR|SWR|NDR|MDR|RBB|BR|HR|SR)\b|copyright|©|Rundfunk", re.I)   # typische Whisper-Halluzination


def nummer(p: Path) -> int:
    return int(p.stem.rsplit("_", 1)[1])


def export(buch: str) -> None:
    import soundfile as sf
    from pipeline import _find_resume
    out = ROOT / "04_translated" / buch
    out.mkdir(parents=True, exist_ok=True)
    texte, leer, fehlt, erfunden = {}, 0, [], []
    for ogg in sorted((ROOT / "02_unpacked" / buch / "media").glob("*.ogg"), key=nummer):
        f = _find_resume(ROOT / "03_transcripts" / buch, ogg.stem, ".txt")
        if f is None:
            fehlt.append(nummer(ogg))
            continue
        de = " ".join(f.read_text(encoding="utf-8").split())
        if not de or (len(de) <= 60 and WERBUNG.search(de)):
            leer += 1
            continue
        t = texte.setdefault(de, {"ids": [], "d": 1e9})
        t["ids"].append(nummer(ogg))
        t["d"] = min(t["d"], sf.info(str(ogg)).duration)
        # Whisper hört Sprache weit über das Ende der Spur hinaus → Text ist meist erfunden (z.B. Buzzer)
        ts = _find_resume(ROOT / "03_transcripts" / buch, ogg.stem, "_ts.json")
        if ts is not None:
            z = json.loads(ts.read_text(encoding="utf-8"))
            if z["end"] > 1.5 * z["duration"] + 1:
                erfunden.append((nummer(ogg), de[:60]))
    alt = {}
    if (out / "texte.json").exists():
        alt = {x["de"]: x["nr"] for x in json.loads((out / "texte.json").read_text(encoding="utf-8"))}
    # Alle je vergebenen Nummern, damit keine für einen anderen Text wiederverwendet wird
    if (out / "nummern.json").exists():
        alt = json.loads((out / "nummern.json").read_text(encoding="utf-8")) | alt
    naechste = max(alt.values(), default=0) + 1
    liste = []
    for de, t in texte.items():
        nr = alt.get(de)
        if nr is None:
            nr, naechste = naechste, naechste + 1
            alt[de] = nr
        liste.append({"nr": nr, "de": de, **t})
    liste.sort(key=lambda x: x["nr"])
    teil = out / "nummern.json.part"   # erst fertig schreiben, dann ersetzen: ein Abbruch zerstört die Liste nicht
    teil.write_text(json.dumps(alt, ensure_ascii=False, indent=0), encoding="utf-8")
    teil.replace(out / "nummern.json")
    (out / "texte.json").write_text(json.dumps(liste, ensure_ascii=False, indent=0), encoding="utf-8")
    (out / "texte.tsv").write_text(
        "".join(f"{x['nr']}\t{x['d']:.1f}\t{x['de']}\n" for x in liste), encoding="utf-8")
    print(f"{len(liste)} Texte für {sum(len(x['ids']) for x in liste)} Spuren, {leer} ohne Sprache,"
          f" ohne Transkript: {fehlt or 'keine'}\n→ {out / 'texte.tsv'}")
    if erfunden:
        print("Vermutlich Geräusch statt Sprache, anhören und mit '-' übersetzen:")
        for nr, de in erfunden:
            print(f"  Spur {nr}: {de}")


def importieren(buch: str, lang: str, write: bool) -> None:
    from pipeline import PIPELINE_VERSION, _find_resume
    base = ROOT / "04_translated" / buch
    liste = {x["nr"]: x for x in json.loads((base / "texte.json").read_text(encoding="utf-8"))}
    neu: dict[int, str] = {}
    for f in sorted(base.glob(f"{lang}_*.tsv")):
        for zeile in filter(str.strip, f.read_text(encoding="utf-8").splitlines()):
            nr, text = zeile.split("\t", 1)
            if int(nr) not in liste or int(nr) in neu:
                sys.exit(f"{f.name}: Nr. {nr} unbekannt oder doppelt")
            neu[int(nr)] = text.strip()
    fehlt = [n for n in liste if not neu.get(n)]
    original = [n for n, t in neu.items() if t == "-"]
    lang_txt = [(n, t[:60]) for n, t in neu.items() if len(t) > MAX_ZEICHEN_PRO_SEK * max(liste[n]["d"], .1)]
    print(f"{len(neu)}/{len(liste)} übersetzt, Original bleibt: {len(original)}, fehlt: {fehlt[:40] or 'nichts'}")
    print(f"zu lang (> {MAX_ZEICHEN_PRO_SEK} Zeichen/s): {lang_txt or 'nichts'}")
    if write and not fehlt:
        ziel = base / lang
        ziel.mkdir(exist_ok=True)
        n = verworfen = 0
        for nr, x in liste.items():
            for i in x["ids"]:
                text, stem = "" if neu[nr] == "-" else neu[nr], f"{buch}_{i}"
                alt = _find_resume(ziel, stem, ".txt")
                if not text or alt is None or alt.read_text(encoding="utf-8") != text:
                    for f in (ROOT / "05_tts_output" / buch / lang).glob(f"{stem}[._]*"):
                        f.unlink()
                        verworfen += 1
                (ziel / f"{stem}_{PIPELINE_VERSION}.txt").write_text(text, encoding="utf-8")
                n += 1
        print(f"{n} Dateien geschrieben → {ziel}, {verworfen} veraltete Tondateien verworfen")


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    if len(args) == 2 and args[0] == "export":
        export(args[1])
    elif len(args) == 3 and args[0] == "import":
        importieren(args[1], args[2], "--write" in sys.argv)
    else:
        sys.exit(__doc__)
