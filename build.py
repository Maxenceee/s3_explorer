"""Construit l'Explorateur S3 (Nuitka sous Windows, PyInstaller sous macOS/Linux)
et produit une archive prête à distribuer.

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


def build_windows_nuitka(dist: str, version: str) -> None:
    """Compile en C natif avec Nuitka + MSVC (évite les faux positifs du bootloader PyInstaller)."""
    v_str = ".".join(str(x) for x in parse_version_tuple(version))
    os.makedirs(dist, exist_ok=True)

    cmd = [
        sys.executable, "-m", "nuitka",
        "--standalone",
        "--assume-yes-for-downloads",
        "--windows-console-mode=disable",
        "--enable-plugin=tk-inter",
        "--include-data-dir=assets=assets",
        "--include-package-data=customtkinter",
        f"--windows-icon-from-ico={os.path.join('assets', 'app.ico')}",
        "--windows-company-name=PFSF - Equipe Technique",
        f"--windows-product-name={APP}",
        "--windows-file-description=Explorateur S3 - Client de bureau pour stockages S3",
        f"--windows-file-version={v_str}",
        f"--windows-product-version={v_str}",
        f"--output-dir={dist}",
        f"--output-filename={APP}.exe",
    ]
    if importlib.util.find_spec("tkinterdnd2"):
        cmd.append("--include-package=tkinterdnd2")
    cmd.append("s3_explorer.py")

    run(cmd)

    nuitka_out = os.path.join(dist, "s3_explorer.dist")
    target_dir = os.path.join(dist, APP)
    if os.path.exists(target_dir):
        shutil.rmtree(target_dir)
    os.rename(nuitka_out, target_dir)


def build_unix_pyinstaller(system: str) -> None:
    """Construit l'application avec PyInstaller sous macOS et Linux."""
    cmd = [
        sys.executable, "-m", "PyInstaller",
        "--noconfirm",
        "--clean",
        "--noupx",
        "--onedir",
        "--windowed",
        "--name", APP,
        "--add-data", "assets:assets",
        "--collect-data", "customtkinter",
    ]
    if importlib.util.find_spec("tkinterdnd2"):
        cmd += ["--collect-all", "tkinterdnd2"]
    if system == "macos":
        cmd += [
            "--icon", os.path.join("assets", "app.icns"),
            "--osx-bundle-identifier", BUNDLE_ID,
        ]
    cmd.append("s3_explorer.py")
    run(cmd)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--version",
        default=os.environ.get("APP_VERSION", "dev"),
        help="numéro de version mis dans le nom de l'archive (ex. 1.2.0)",
    )
    version = parser.parse_args().version.lstrip("vV") or "dev"
    system, arch = target()
    dist = os.path.join(ROOT, "dist")

    if system == "windows":
        build_windows_nuitka(dist, version)
    else:
        build_unix_pyinstaller(system)

    base = os.path.join(dist, f"Explorateur-S3-{version}-{system}-{arch}")
    if system == "macos":
        shutil.rmtree(os.path.join(dist, APP), ignore_errors=True)
        archive = base + ".zip"
        if os.path.exists(archive):
            os.remove(archive)
        run(["ditto", "-c", "-k", "--keepParent", os.path.join(dist, f"{APP}.app"), archive])
    elif system == "windows":
        archive = shutil.make_archive(base, "zip", root_dir=dist, base_dir=APP)
    else:
        archive = shutil.make_archive(base, "gztar", root_dir=dist, base_dir=APP)

    print(f"\nArchive prête : {archive}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
