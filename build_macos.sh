#!/bin/bash
# Explorateur S3 : construction macOS (.app autonome)
set -euo pipefail
cd "$(dirname "$0")"

PY="${PYTHON:-python3}"

# 1. Python avec Tkinter (celui de python.org l'inclut ; celui de Homebrew demande python-tk)
if ! "$PY" -c "import tkinter" 2>/dev/null; then
    echo "Ce Python n'a pas Tkinter. Installez Python depuis https://www.python.org/downloads/macos/"
    echo "ou, avec Homebrew : brew install python-tk"
    exit 1
fi

# 2. Environnement isolé + dépendances
[ -d .venv ] || "$PY" -m venv .venv
.venv/bin/python -m pip install --upgrade pip >/dev/null
.venv/bin/python -m pip install -r requirements.txt

# 3. Construction du .app
.venv/bin/python -m PyInstaller --noconfirm --clean --onedir --windowed \
    --name "Explorateur S3" \
    --icon assets/app.icns \
    --osx-bundle-identifier "fr.explorateur-s3.app" \
    --add-data "assets:assets" \
    --collect-data customtkinter \
    --collect-all tkinterdnd2 \
    s3_explorer.py

# 4. Ménage : PyInstaller laisse aussi une version « brute » en ligne de commande, inutile ici
rm -rf "dist/Explorateur S3"

# 5. Archive prête à copier (ditto conserve les attributs du .app)
(cd dist && rm -f Explorateur-S3-macOS.zip && ditto -c -k --keepParent "Explorateur S3.app" Explorateur-S3-macOS.zip)

echo
echo "Terminé."
echo "  Application : dist/Explorateur S3.app  (à glisser dans Applications)"
echo "  Archive     : dist/Explorateur-S3-macOS.zip"
