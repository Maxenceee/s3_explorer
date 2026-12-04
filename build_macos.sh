#!/bin/bash
# Explorateur S3 : construction macOS (.app autonome) — même procédure que la CI
set -euo pipefail
cd "$(dirname "$0")"

PY="${PYTHON:-python3}"
if ! "$PY" -c "import tkinter" 2>/dev/null; then
    echo "Ce Python n'a pas Tkinter. Installez Python depuis https://www.python.org/downloads/macos/"
    echo "ou, avec Homebrew : brew install python-tk"
    exit 1
fi

[ -d .venv ] || "$PY" -m venv .venv
.venv/bin/python -m pip install --upgrade pip >/dev/null
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python build.py --mode local "$@"

echo "Application : dist/Explorateur S3.app  (à glisser dans Applications)"
