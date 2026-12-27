#!/usr/bin/env python3
"""Echte Sprecheranzahl finden. Die Automatik (Colab) findet meist zu wenige.

  python tools/sprecher.py analyse BUCH          Stimmabdruck + Tonhöhe je Spur (ca. 10 min) → emb.npz
  python tools/sprecher.py cluster BUCH 4,6,8    Gruppen mit typischen Texten zeigen
  python tools/sprecher.py block BUCH 1-8 17-45 1311-1364
                                                 Textblöcke (nr aus texte.tsv) paarweise vergleichen
  python tools/sprecher.py setzen BUCH plan.json speakers.json schreiben (Automatik wird gesichert)

Vorgehen: erst Texte lesen (wer stellt sich vor? wer spricht welchen Block?), dann mit "block" prüfen.
Ähnlichkeit ≥ 0.97 = gleiche Stimme, ≤ 0.90 = andere. Spuren unter 2 s sind unzuverlässig → nach Block zuordnen.
plan.json:  {"standard": 3, "sprecher": {"Juba": {"stimme": 4, "nr": [[9, 9], [17, 219]]}}}
Stimme = Index in LANG_CONFIG[sprache]["voices"] (pipeline.py).
"""
import json
import shutil
import sys
import warnings
from pathlib import Path

import numpy as np

warnings.filterwarnings("ignore")
ROOT = Path(__file__).resolve().parent.parent


def tonhoehe(x: np.ndarray, sr: int = 16000) -> float:
    n, werte = 1024, []
    for i in range(0, len(x) - n, 512):
        w = x[i:i + n]
        if np.sqrt((w ** 2).mean()) < 0.02:
            continue
        a = np.fft.irfft(np.abs(np.fft.rfft((w - w.mean()) * np.hanning(n), 2 * n)) ** 2)[:n]
        lo, hi = sr // 500, sr // 70
        k = lo + int(a[lo:hi].argmax())
        if a[k] > 0.45 * a[0]:
            werte.append(sr / k)
    return float(np.median(werte)) if len(werte) > 5 else float("nan")


def analyse(buch: str) -> None:
    from math import gcd
    import soundfile as sf
    import torch
    from resemblyzer import preprocess_wav
    from scipy.signal import resample_poly
    sys.path.insert(0, str(ROOT))
    from stimm_encoder import lade_encoder
    torch.set_num_threads(1)
    enc = lade_encoder(verbose=False)
    ids, E, F, D = [], [], [], []
    oggs = list((ROOT / "02_unpacked" / buch / "media").glob("*.ogg"))
    for i, p in enumerate(oggs):
        x, sr = sf.read(p, dtype="float32")
        x = x.mean(1) if x.ndim > 1 else x
        g = gcd(sr, 16000)
        x = resample_poly(x, 16000 // g, sr // g).astype("float32")
        D.append(len(x) / 16000)
        x = x[:16000 * 12]
        try:
            w = preprocess_wav(x, 16000)
            e = enc.embed_utterance(w) if len(w) > 6400 else np.zeros(256)
        except Exception:
            e = np.zeros(256)
        ids.append(int(p.stem.rsplit("_", 1)[1]))
        E.append(e)
        F.append(tonhoehe(x))
        if i % 200 == 0:
            print(f"{i}/{len(oggs)}", flush=True)
    np.savez(ROOT / "03_transcripts" / buch / "emb.npz", ids=ids, E=E, F=F, D=D)
    print("fertig")


def laden(buch: str):
    z = np.load(ROOT / "03_transcripts" / buch / "emb.npz")
    liste = json.loads((ROOT / "04_translated" / buch / "texte.json").read_text(encoding="utf-8"))
    nr = {i: x["nr"] for x in liste for i in x["ids"]}
    text = {x["nr"]: x["de"] for x in liste}
    N = np.array([nr.get(int(i), 0) for i in z["ids"]])
    norm = np.linalg.norm(z["E"], axis=1, keepdims=True)
    X = z["E"] / np.maximum(norm, 1e-6)
    ok = (N > 0) & (norm[:, 0] > .5) & (z["D"] >= 2)
    return N, X, z["F"], ok, text


def cluster(buch: str, ks: list[int]) -> None:
    from sklearn.cluster import AgglomerativeClustering
    from sklearn.metrics import silhouette_score
    N, X, F, ok, text = laden(buch)
    N, X, F = N[ok], X[ok], F[ok]
    for k in ks:
        l = AgglomerativeClustering(k).fit_predict(X)
        print(f"\n=== {k} Gruppen, Silhouette {silhouette_score(X, l, metric='cosine'):.3f}")
        for c in range(k):
            m = np.where(l == c)[0]
            s = X[m] @ X[m].mean(0)
            print(f"#{c}: {len(m)} Spuren, Tonhöhe {np.nanmedian(F[m]):.0f} Hz")
            for j in m[np.argsort(-s)][:5]:
                print(f"     nr {N[j]}: {text[N[j]][:80]}")


def block(buch: str, bereiche: list[str]) -> None:
    N, X, F, ok, _ = laden(buch)
    V = []
    for b in bereiche:
        a, e = (int(v) for v in (b.split("-") if "-" in b else (b, b)))
        m = ok & (N >= a) & (N <= e)
        if not m.any():
            sys.exit(f"{b}: keine Spur ab 2 s")
        v = X[m].mean(0)
        V.append(v / np.linalg.norm(v))
        print(f"{b:>12}: {m.sum():4d} Spuren, Tonhöhe {np.nanmedian(F[m]):.0f} Hz")
    print("\nÄhnlichkeit in %:")
    for b, zeile in zip(bereiche, np.array(V) @ np.array(V).T):
        print(f"{b:>12} " + " ".join(f"{v * 100:4.0f}" for v in zeile))


def setzen(buch: str, plan_datei: str) -> None:
    plan = json.loads(Path(plan_datei).read_text(encoding="utf-8"))
    liste = json.loads((ROOT / "04_translated" / buch / "texte.json").read_text(encoding="utf-8"))
    ziel = ROOT / "03_transcripts" / buch / "speakers.json"
    sicherung = ziel.with_name("speakers_auto.json")
    if ziel.exists() and not sicherung.exists():
        shutil.copy2(ziel, sicherung)
    data = json.loads(ziel.read_text(encoding="utf-8")) if ziel.exists() else {}
    karte = {p.stem: plan["standard"] for p in (ROOT / "02_unpacked" / buch / "media").glob("*.ogg")}
    for name, s in plan["sprecher"].items():
        n = 0
        for x in liste:
            if any(a <= x["nr"] <= e for a, e in s["nr"]):
                for i in x["ids"]:
                    karte[f"{buch}_{i}"] = s["stimme"]
                    n += 1
        print(f"{name}: {n} Spuren → Stimme {s['stimme']}")
    # Schon vertonte Spuren mit neuer Stimme verwerfen, sonst bleibt beim Fortsetzen die alte Stimme
    alt = data.get("voice_map", {})
    verworfen = 0
    for stem, stimme in karte.items():
        if alt.get(stem, 0) != stimme:
            for f in (ROOT / "05_tts_output" / buch).glob(f"*/{stem}[._]*"):
                f.unlink()
                verworfen += 1
    if verworfen:
        print(f"{verworfen} vertonte Dateien mit alter Stimme verworfen → Schritt Vertonen wiederholen")
    data.setdefault("silhouette", 0.0)
    data.update(num_speakers=len(plan["sprecher"]) + 1, voice_map=karte, method="manuell (tools/sprecher.py)")
    ziel.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"→ {ziel}")


if __name__ == "__main__":
    a = sys.argv[1:]
    if len(a) == 2 and a[0] == "analyse":
        analyse(a[1])
    elif len(a) == 3 and a[0] == "cluster":
        cluster(a[1], [int(k) for k in a[2].split(",")])
    elif len(a) >= 4 and a[0] == "block":
        block(a[1], a[2:])
    elif len(a) == 3 and a[0] == "setzen":
        setzen(a[1], a[2])
    else:
        sys.exit(__doc__)
