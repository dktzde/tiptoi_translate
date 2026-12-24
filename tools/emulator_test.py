#!/usr/bin/env python3
"""Tippt eine GME auf dem emulierten Stift (echte Stift-Firmware) und zeigt, welche Tonspuren laufen.

  .emuvenv/bin/python tools/emulator_test.py DATEI.gme product,4003,4000 12s

Einrichtung: tools/emulator_einrichten.sh. Original und Übersetzung mit derselben Folge laufen lassen:
"media" und "state" müssen gleich sein (Zufallsansagen können abweichen). state "gme_separate_binary" =
eingebettetes Spielprogramm läuft, "book" = es ist NICHT gestartet. "product" = Anschaltfläche.
Die Wartezeit braucht eine Einheit (12s). Sehr langsam: je Tippen 1–5 min.
"""
import json
import struct
import sys
import time
from pathlib import Path

from tt_emu import Emulator
from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3

if len(sys.argv) != 4:
    sys.exit(__doc__)
gme, taps, wait = sys.argv[1], sys.argv[2].split(","), sys.argv[3]
FIRMWARE = Path(__file__).resolve().parent.parent / ".emuvenv/firmware/update3202MT.upd"
data = Path(gme).read_bytes()


def u32(off: int) -> int:
    return struct.unpack_from("<I", data, off)[0]


t1, t2 = u32(4), u32(0x60)
n = ((t2 if t1 < t2 < u32(t1) else u32(t1)) - t1) // 8
position: dict[int, int] = {}
for start, erste_nr in ((t1, 0), (t2, n)):
    for i in range(n if start else 0):
        position.setdefault(u32(start + 8 * i), erste_nr + i)
gespielt: list = []


class Stift(Emulator):
    def _on_play_media(self, m):
        regs = [m.uc.reg_read(r) for r in (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3)]
        gespielt.append(next((position[r] for r in regs if r in position), None))
        super()._on_play_media(m)


t0 = time.time()
with Stift(firmware=str(FIRMWARE), gme=gme) as stift:
    for tap in taps:
        vorher, fehler = len(gespielt), None
        try:
            stift.tap(tap if tap == "product" else int(tap))
            stift.wait(wait)
        except Exception as e:
            fehler = f"{type(e).__name__}: {e}"[:160]
        print(json.dumps({"tap": tap, "media": gespielt[vorher:], "state": stift.state, "fehler": fehler,
                          "sek": round(time.time() - t0)}, ensure_ascii=False), flush=True)
