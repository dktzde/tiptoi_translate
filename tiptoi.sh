#!/bin/bash
# Startet die Pipeline mit der eigenen Python-Umgebung; relative Pfade gelten ab dem aktuellen Ordner
dir="$(cd "$(dirname "$(readlink -f "$0")")" && pwd)" || exit 1
if [ ! -x "$dir/.venv/bin/python" ]; then
    echo "Fehler: $dir/.venv fehlt. Zuerst wie in der README anlegen (python3.13 -m venv .venv)." >&2
    exit 1
fi
exec "$dir/.venv/bin/python" "$dir/pipeline.py" "$@"
