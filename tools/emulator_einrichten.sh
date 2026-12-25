#!/bin/bash
# Richtet den Stift-Emulator (https://github.com/nomeata/tt-emu) in .emuvenv/ ein und lädt die Firmware.
# Aufruf: tools/emulator_einrichten.sh 01_input/irgendein_buch.gme
set -e
cd "$(dirname "$0")/.."
GME="${1:?GME-Datei angeben (für den Teststart)}"
uv venv --python 3.13 .emuvenv
uv pip install --python .emuvenv/bin/python "git+https://github.com/nomeata/tt-emu@9d9850ce15b521eb050104be39e602f8597503f6"
mkdir -p .emuvenv/firmware
.emuvenv/bin/tt-emu --headless --firmware-cache .emuvenv/firmware --gme "$GME" --tap product
ls -la .emuvenv/firmware
