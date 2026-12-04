"""
Construit l'Explorateur S3 avec PyInstaller et produit une archive prête à distribuer.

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
import re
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


def parse_version_tuple(version: str) -> tuple[int, int, int, int]:
    """Convertit une chaîne de version (ex. '1.2.0' ou 'dev-42') en tuple Windows (major, minor, patch, build)."""
    nums = [int(n) for n in re.findall(r"\d+", version)]
    while len(nums) < 4:
        nums.append(0)
    return tuple(nums[:4])  # type: ignore[return-value]


def write_windows_version_file(filepath: str, version: str) -> None:
    """Génère le fichier VSVersionInfo pour enrichir les métadonnées PE de l'exécutable Windows
    et réduire les faux positifs des passerelles antivirus heuristiques.
    """
    v_tuple = parse_version_tuple(version)
    v_str = ".".join(str(x) for x in v_tuple)
    content = f"""# UTF-8
VSVersionInfo(
  ffi=FixedFileInfo(
    filevers={v_tuple},
    prodvers={v_tuple},
    mask=0x3f,
    flags=0x0,
    OS=0x40004,
    fileType=0x1,
    subtype=0x0,
    date=(0, 0)
  ),
  kids=[
    StringFileInfo(
      [
        StringTable(
          u'040C04B0',
          [
            StringStruct(u'CompanyName', u'PFSF - Equipe Technique'),
            StringStruct(u'FileDescription', u'Explorateur S3 - Client de bureau pour stockages S3'),
            StringStruct(u'FileVersion', u'{v_str}'),
            StringStruct(u'InternalName', u'{APP}'),
            StringStruct(u'LegalCopyright', u'Open Source - Licence MIT'),
            StringStruct(u'OriginalFilename', u'{APP}.exe'),
            StringStruct(u'ProductName', u'{APP}'),
            StringStruct(u'ProductVersion', u'{v_str}')
          ]
        )
      ]
    ),
    VarFileInfo([VarStruct(u'Translation', [1036, 1200])])
  ]
)
"""
    with open(filepath, "w", encoding="utf-8") as f:
        f.write(content)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--version", default=os.environ.get("APP_VERSION", "dev"),
                        help="numéro de version mis dans le nom de l'archive (ex. 1.2.0)")
    version = parser.parse_args().version.lstrip("vV") or "dev"
    system, arch = target()
    dist = os.path.join(ROOT, "dist")
    build_dir = os.path.join(ROOT, "build")
    os.makedirs(build_dir, exist_ok=True)

    sep = ";" if os.name == "nt" else ":"
    cmd = [
        sys.executable, "-m", "PyInstaller",
        "--noconfirm",
        "--clean",
        "--noupx",
        "--onedir",
        "--windowed",
        "--name", APP,
        "--add-data", f"assets{sep}assets",
        "--collect-data", "customtkinter",
    ]
    if importlib.util.find_spec("tkinterdnd2"):
        cmd += ["--collect-all", "tkinterdnd2"]

    if system == "windows":
        version_file = os.path.join(build_dir, "version_info.txt")
        write_windows_version_file(version_file, version)
        cmd += [
            "--icon", os.path.join("assets", "app.ico"),
            "--version-file", version_file,
        ]
    elif system == "macos":
        cmd += [
            "--icon", os.path.join("assets", "app.icns"),
            "--osx-bundle-identifier", BUNDLE_ID,
        ]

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
