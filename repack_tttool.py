#!/usr/bin/env python3
"""repack_tttool.py v1 – GME mit neuem tttool komplett neu packen (EXPERIMENTELL)

Alternative zu --use-patcher-sl: Die Spuren dürfen beliebig lang sein, die GME wird neu aufgebaut.
Braucht ein tttool, das Spiele UND eingebettete Programme schreiben kann (master + Branch "binaries",
siehe README). tttool 1.11 aus dem Release kann das nicht.

  python repack_tttool.py 01_input/buch.gme 05_tts_output/buch/fr 06_output/buch_fr_tttool.gme \\
         --tttool ~/.local/bin/tttool-git

Eingebettete Programme rufen Tonspuren über feste Nummern auf. tttool nummeriert nach der ersten
Erwähnung in der YAML, deshalb legt "extra-media" hier die Originalreihenfolge fest.

tttool schreibt drei Teile nicht, ohne die das Spielprogramm nicht startet. restore_game_tables()
trägt sie aus dem Original nach: Tontabelle der Spiele (0x60), Wiederholungs-Flags (0x8C), Sondercodes (0x94).
"""
import argparse
import re
import shutil
import struct
import subprocess
import sys
import tempfile
from pathlib import Path


def run(cmd: list, cwd: Path) -> None:
    proc = subprocess.run([str(c) for c in cmd], cwd=cwd, capture_output=True, text=True)
    if proc.returncode != 0:
        sys.exit(f"FEHLER: {' '.join(map(str, cmd[:3]))}\n{proc.stdout[-500:]}{proc.stderr[-1500:]}")


def export_yaml(tttool: Path, gme: Path, out: Path, cwd: Path) -> str:
    run([tttool, "export", gme, out], cwd)
    return "\n".join(l for l in out.read_text(encoding="utf-8").splitlines()
                     if not l.startswith(("media-path:", "extra-media:")))


def files(directory: Path) -> dict[str, bytes]:
    return {str(p.relative_to(directory)): p.read_bytes()
            for p in directory.rglob("*") if p.is_file()} if directory.exists() else {}


def u32(data: bytes, off: int) -> int:
    return struct.unpack_from("<I", data, off)[0]


def binary_count(data: bytes) -> int:
    """Anzahl der eingebetteten Programme in allen sechs Tabellen des Headers."""
    offsets = (u32(data, h) for h in (0x90, 0x98, 0xA0, 0xA8, 0xC8, 0xCC))
    return sum(struct.unpack_from("<H", data, o)[0] for o in offsets if o)


def audio_table(data: bytes, header: int, count: int | None = None) -> list[tuple[int, int]]:
    start = u32(data, header)
    if count is None:
        # Die Tabelle endet an der 2. Tabelle oder an der ersten Tonspur
        second, first_audio = u32(data, 0x60), u32(data, start)
        end = second if start < second < first_audio else first_audio
        count = (end - start) // 8
    return [struct.unpack_from("<II", data, start + 8 * i) for i in range(count)]


def xor_table(data: bytes, off: int) -> bytes:
    """Übersetzungstabelle für bytes.translate; der Schlüssel folgt aus der Kennung OggS."""
    for key in range(1, 256):
        table = bytes(b if b in (0, 255, key, key ^ 255) else b ^ key for b in range(256))
        if data[off:off + 4].translate(table) == b"OggS":
            return table
    sys.exit("XOR-Schlüssel nicht gefunden")


def restore_game_tables(orig: bytes, new: bytes, stem: str, ogg_dir: Path) -> bytes:
    main_new = audio_table(new, 0x04)
    count = len(main_new)
    if len(audio_table(orig, 0x04)) != count:
        sys.exit("Anzahl der Tonspuren hat sich geändert")
    out = bytearray(new[:-4])

    def append(block: bytes) -> int:
        out.extend(b"\0" * (-len(out) % 4))
        pos = len(out)
        out.extend(block)
        return pos

    if u32(orig, 0x60):
        old_xor, new_xor = xor_table(orig, audio_table(orig, 0x04)[0][0]), xor_table(new, main_new[0][0])
        # Zeigt die 2. Tabelle auf eine Hauptspur (auch mit anderer Nummer), gilt deren neue Fassung
        rebuilt = dict(zip(reversed(audio_table(orig, 0x04)), reversed(main_new)))
        table, unchanged = [], {}
        for i, entry in enumerate(audio_table(orig, 0x60, count)):
            if entry in rebuilt:
                table.append(rebuilt[entry])
                continue
            # nur in der 2. Tabelle, siehe extract_second_table() in pipeline.py; jede Nummer hat ihre eigene Übersetzung
            ogg = ogg_dir / f"{stem}_{count + i}.ogg"
            audio = ogg.read_bytes() if ogg.exists() else b""
            if audio:
                table.append((append(audio.translate(new_xor)), len(audio)))
                continue
            if entry not in unchanged:
                audio = orig[entry[0]:sum(entry)].translate(old_xor)
                unchanged[entry] = (append(audio.translate(new_xor)), len(audio))
            table.append(unchanged[entry])
        struct.pack_into("<I", out, 0x60, append(b"".join(struct.pack("<II", *e) for e in table)))
    if u32(orig, 0x8C):
        flags = u32(orig, 0x8C)
        struct.pack_into("<I", out, 0x8C, append(orig[flags:flags + 4 * count]))
    if u32(orig, 0x94):
        special = u32(orig, 0x94)
        struct.pack_into("<I", out, 0x94, append(orig[special:special + 40]))
    return bytes(out) + struct.pack("<I", sum(out) & 0xFFFFFFFF)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("gme", type=Path)
    ap.add_argument("ogg_dir", type=Path, help="übersetzte OGGs ({buch}_{nr}.ogg)")
    ap.add_argument("output", type=Path)
    ap.add_argument("--tttool", type=Path, default=Path.home() / ".local/bin/tttool-git")
    ap.add_argument("--language", default="",
                    help="Sprachkennung, z.B. FRENCH. Leer = keine: der Stift lehnt fremde Kennungen ab")
    args = ap.parse_args()
    gme, ogg_dir, output = args.gme.resolve(), args.ogg_dir.resolve(), args.output.resolve()
    tttool = args.tttool.expanduser().resolve()
    if not tttool.exists():
        sys.exit(f"tttool nicht gefunden: {tttool}")

    with tempfile.TemporaryDirectory() as tmp:
        w = Path(tmp)
        original = export_yaml(tttool, gme, w / "orig.yaml", w)
        run([tttool, "media", "-d", w / "media", gme], w)
        run([tttool, "binaries", "-d", w / "binaries", gme], w)
        if len(files(w / "binaries")) != binary_count(gme.read_bytes()):
            sys.exit("Zwei Programme haben denselben Namen, eines ginge verloren → Abbruch")

        tracks = {int(m[1]): p for p in (w / "media").iterdir()
                  if (m := re.search(r"_(\d+)\.\w+$", p.name))}
        if sorted(tracks) != list(range(len(tracks))):
            sys.exit("Tonspuren sind nicht lückenlos nummeriert")
        (w / "neu").mkdir()
        replaced = 0
        for nr, src in tracks.items():
            new = ogg_dir / f"{gme.stem}_{nr}.ogg"
            use_new = new.exists() and new.stat().st_size > 0
            shutil.copyfile(new if use_new else src, w / "neu" / f"t_{nr}{src.suffix}")
            replaced += use_new

        order = ",".join(map(str, range(len(tracks))))
        yaml = original.replace("\nscripts:", f"\nmedia-path: neu/t_%s\nextra-media: {order}\nscripts:", 1)
        if "extra-media" not in yaml:
            sys.exit("Unerwarteter Aufbau der YAML")
        yaml = "\n".join(l for l in yaml.splitlines() if not l.startswith("gme-lang:"))
        if args.language:
            yaml = f"gme-lang: {args.language}\n{yaml}"
        (w / "neu.yaml").write_text(yaml + "\n", encoding="utf-8")
        run([tttool, "assemble", w / "neu.yaml", w / "neu.gme"], w)
        (w / "neu.gme").write_bytes(
            restore_game_tables(gme.read_bytes(), (w / "neu.gme").read_bytes(), gme.stem, ogg_dir))

        # Gegenprobe: Skripte, Spiele, Programme und Tonspuren müssen erhalten sein
        strip = lambda t: [l for l in t.splitlines() if not l.startswith("gme-lang:")]
        again = export_yaml(tttool, w / "neu.gme", w / "check.yaml", w)
        run([tttool, "media", "-d", w / "check_media", w / "neu.gme"], w)
        run([tttool, "binaries", "-d", w / "check_bin", w / "neu.gme"], w)
        checks = {
            "Skripte und Spiele": strip(original) == strip(again),
            "Programme": files(w / "binaries") == files(w / "check_bin"),
            "Tonspuren": all((w / "neu" / f"t_{nr}{p.suffix}").read_bytes() ==
                             (w / "check_media" / f"neu_{nr}{p.suffix}").read_bytes()
                             for nr, p in tracks.items()),
        }
        for name, ok in checks.items():
            print(f"  {'✓' if ok else '✗'} {name} {'identisch' if ok else 'ABWEICHUNG'}")
        if not all(checks.values()):
            sys.exit("Gegenprobe fehlgeschlagen, keine Datei geschrieben")
        shutil.copyfile(w / "neu.gme", output)
    print(f"{replaced} von {len(tracks)} Spuren ersetzt → {output} ({output.stat().st_size:,} B)")
    print("EXPERIMENTELL: Auf dem Stift testen, bevor die Datei als fertig gilt.")


if __name__ == "__main__":
    main()
