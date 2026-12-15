#!/bin/bash
# Explorateur S3 : Script de build local Go / Wails v2
set -euo pipefail
cd "$(dirname "$0")"

echo "=== Explorateur S3 : Construction locale (Go + Wails v2) ==="

# Vérification des prérequis
if ! command -v go &>/dev/null; then
    echo "Erreur: Go est introuvable. Installez Go depuis https://go.dev/dl/ ou via 'brew install go'"
    exit 1
fi

if ! command -v npm &>/dev/null; then
    echo "Erreur: Node.js/npm est introuvable. Installez Node.js depuis https://nodejs.org/"
    exit 1
fi

# Vérification ou installation de Wails CLI
WAILS_BIN="$(command -v wails || true)"
if [ -z "$WAILS_BIN" ]; then
    if [ -x "$HOME/go/bin/wails" ]; then
        WAILS_BIN="$HOME/go/bin/wails"
    else
        echo "Installation de Wails CLI..."
        go install github.com/wailsapp/wails/v2/cmd/wails@latest
        WAILS_BIN="$HOME/go/bin/wails"
    fi
fi

echo "Utilisation de Wails CLI : $WAILS_BIN"

# Nettoyage pré-build pour éviter les soucis d'attributs étendus et de signature
rm -rf build/bin
if [[ "$OSTYPE" == "darwin"* ]]; then
    xattr -cr build frontend internal 2>/dev/null || true
fi

# Compilation avec Wails
if [[ "$OSTYPE" == "darwin"* ]]; then
    # Empaquetage manuel propre et robuste
    "$WAILS_BIN" build -nopackage "$@"
    APP_DIR="build/bin/Explorateur S3.app"
    mkdir -p "$APP_DIR/Contents/MacOS"
    mkdir -p "$APP_DIR/Contents/Resources"
    cp "build/bin/Explorateur S3" "$APP_DIR/Contents/MacOS/Explorateur S3"
    cp "build/darwin/icon.icns" "$APP_DIR/Contents/Resources/iconfile.icns"
    
    # Génération valide du Info.plist sans templates non résolus
    python3 -c '
import json, plistlib

with open("wails.json") as f:
    wcfg = json.load(f)

info = wcfg.get("info", {})
name = wcfg.get("name", "Explorateur S3")
outputfilename = wcfg.get("outputfilename", name)

plist = {
    "CFBundlePackageType": "APPL",
    "CFBundleName": info.get("productName", name),
    "CFBundleExecutable": outputfilename,
    "CFBundleIdentifier": "fr.explorateur-s3.app",
    "CFBundleVersion": info.get("productVersion", "1.0.0"),
    "CFBundleGetInfoString": info.get("comments", name),
    "CFBundleShortVersionString": info.get("productVersion", "1.0.0"),
    "CFBundleIconFile": "iconfile",
    "LSMinimumSystemVersion": "10.13.0",
    "NSHighResolutionCapable": True,
    "NSHumanReadableCopyright": info.get("copyright", "Open Source - Licence MIT"),
}

with open("build/bin/Explorateur S3.app/Contents/Info.plist", "wb") as f:
    plistlib.dump(plist, f)
'

    # Nettoyage et signature propre hors d'iCloud (pour éviter les attributs detritus fpfs/FinderInfo)
    TMP_SIGN_DIR="$(mktemp -d)"
    cp -R "$APP_DIR" "$TMP_SIGN_DIR/"
    dot_clean -m "$TMP_SIGN_DIR/Explorateur S3.app" 2>/dev/null || true
    xattr -cr "$TMP_SIGN_DIR/Explorateur S3.app" 2>/dev/null || true
    codesign --force --deep --sign - "$TMP_SIGN_DIR/Explorateur S3.app"
    rm -rf "$APP_DIR"
    ditto "$TMP_SIGN_DIR/Explorateur S3.app" "$APP_DIR"
    rm -rf "$TMP_SIGN_DIR"
    
    # Forcer macOS à rafraîchir le cache d'icône pour ce bundle
    touch "$APP_DIR"
    touch "$APP_DIR/Contents/Info.plist"
    echo ""
    echo "==> Application prête : $APP_DIR"
    echo "    Vous pouvez la glisser dans /Applications ou la lancer avec : open \"$APP_DIR\""
else
    "$WAILS_BIN" build "$@"
fi
