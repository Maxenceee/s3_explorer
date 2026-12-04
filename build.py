"""Construit l'Explorateur S3 avec PyInstaller et produit une archive prête à distribuer.

Utilisé à la fois en local (build_windows.bat, build_macos.sh) et par la CI GitHub / GitLab.

    python build.py --version 1.2.0

Résultat dans dist/ :
    Explorateur-S3-<version>-windows-x64.zip
    Explorateur-S3-<version>-macos-arm64.zip   (ou macos-x64 sur un Mac Intel)
    Explorateur-S3-<version>-linux-x64.tar.gz
"""

from __future__ import annotations

import argparse
import importlib.util
import os
import platform
import shutil
import subprocess
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
APP = "Explorateur S3"
BUNDLE_ID = "fr.explorateur-s3.app"


def target() -> tuple[str, str]:
    system = {"darwin": "macos", "win32": "windows"}.get(sys.platform, "linux")
    machine = platform.machine().lower()
    arch = {"amd64": "x64", "x86_64": "x64", "arm64": "arm64", "aarch64": "arm64"}.get(machine, machine)
    return system, arch


def run(cmd: list[str]) -> None:
    print("+", " ".join(f'"{c}"' if " " in c else c for c in cmd), flush=True)
    subprocess.run(cmd, cwd=ROOT, check=True)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--version", default=os.environ.get("APP_VERSION", "dev"),
                        help="numéro de version mis dans le nom de l'archive (ex. 1.2.0)")
    version = parser.parse_args().version.lstrip("vV") or "dev"
    system, arch = target()
    dist = os.path.join(ROOT, "dist")

    sep = ";" if os.name == "nt" else ":"
    cmd = [sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--onedir", "--windowed",
           "--name", APP,
           "--add-data", f"assets{sep}assets",
           "--collect-data", "customtkinter"]
    if importlib.util.find_spec("tkinterdnd2"):
        cmd += ["--collect-all", "tkinterdnd2"]
    if system == "windows":
        cmd += ["--icon", os.path.join("assets", "app.ico")]
    elif system == "macos":
        cmd += ["--icon", os.path.join("assets", "app.icns"), "--osx-bundle-identifier", BUNDLE_ID]
    cmd.append("s3_explorer.py")
    run(cmd)

    base = os.path.join(dist, f"Explorateur-S3-{version}-{system}-{arch}")
    if system == "macos":
        # PyInstaller laisse aussi une version « brute » en ligne de commande : inutile
        shutil.rmtree(os.path.join(dist, APP), ignore_errors=True)
        archive = base + ".zip"
        if os.path.exists(archive):
            os.remove(archive)
        # ditto conserve les attributs et liens symboliques du .app (zip de Python ne le fait pas)
        run(["ditto", "-c", "-k", "--keepParent", os.path.join(dist, f"{APP}.app"), archive])
    elif system == "windows":
        archive = shutil.make_archive(base, "zip", root_dir=dist, base_dir=APP)
    else:
        archive = shutil.make_archive(base, "gztar", root_dir=dist, base_dir=APP)

    print(f"\nArchive prête : {archive}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
