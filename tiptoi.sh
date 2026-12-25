#!/bin/bash
# Startet die Pipeline mit der eigenen Python-Umgebung; relative Pfade gelten ab dem aktuellen Ordner
dir="$(cd "$(dirname "$(readlink -f "$0")")" && pwd)" || exit 1
exec "$dir/.venv/bin/python" "$dir/pipeline.py" "$@"
