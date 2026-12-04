"""Construit l'Explorateur S3 et produit un exécutable prêt à l'emploi.

Deux modes :

  --mode local    (rapide, pour tester sur sa propre machine)
      PyInstaller en --onefile : un seul exécutable, pas de compilation C, build en secondes.
      C'est le mode de tous les jours. L'exe produit peut être signalé par un antivirus — sans
      importance en local.

  --mode release  (lent, pour distribuer)
      Nuitka en --standalone : compile en binaire natif. Plusieurs minutes (parfois >10 la
      première fois), mais bien moins signalé par les antivirus. C'est ce que lance la CI,
      et le seul mode dont le résultat soit fait pour être distribué.

    python build.py --mode local
    python build.py --mode release --version 1.2.0

Résultat dans dist/ :
  local    : Explorateur S3.exe / Explorateur S3.app / Explorateur S3   (exécutable brut)
  release  : Explorateur-S3-<version>-<système>-<arch>.zip (ou .tar.gz sous Linux)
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
COMPANY = "PFSF"
DESCRIPTION = "Explorateur S3 - client de bureau pour stockages S3"
COPYRIGHT = "Open Source - Licence MIT"
SEP = ";" if os.name == "nt" else ":"   # séparateur SRC/DEST de --add-data (PyInstaller)


def target() -> tuple[str, str]:
    system = {"darwin": "macos", "win32": "windows"}.get(sys.platform, "linux")
    machine = platform.machine().lower()
    arch = {"amd64": "x64", "x86_64": "x64", "arm64": "arm64", "aarch64": "arm64"}.get(machine, machine)
    return system, arch


def run(cmd: list[str]) -> None:
    print("+", " ".join(f'"{c}"' if " " in c else c for c in cmd), flush=True)
    subprocess.run(cmd, cwd=ROOT, check=True)


def require(module: str, pip_name: str, mode: str) -> None:
    if importlib.util.find_spec(module) is None:
        raise SystemExit(
            f"Le module « {module} » est absent (nécessaire au mode {mode}).\n"
            f"Installez-le :  python -m pip install {pip_name}"
        )


def numeric_version(version: str) -> str:
    """Format numérique X.Y.Z attendu par les métadonnées : 'dev-5' -> '5.0.0', 'dev' -> '0.0.0'."""
    nums = re.findall(r"\d+", version)[:4]
    while len(nums) < 3:
        nums.append("0")
    return ".".join(nums)


def find_output(dist: str, suffix: str) -> str:
    """Nuitka nomme ses sorties d'après le module (s3_explorer.dist / s3_explorer.app).
    On récupère ce qui a été produit sans présumer du nom exact."""
    matches = [d for d in os.listdir(dist) if d.endswith(suffix)]
    if not matches:
        raise SystemExit(f"Sortie Nuitka introuvable (*{suffix}) dans {dist}")
    return os.path.join(dist, matches[0])


# ─────────────────────────────────────────────────────────────────────────
#  Mode local : PyInstaller --onefile (rapide)
# ─────────────────────────────────────────────────────────────────────────

def build_local(system: str) -> int:
    require("PyInstaller", "pyinstaller", "local")
    cmd = [
        sys.executable, "-m", "PyInstaller",
        "--noconfirm",
        "--onefile",
        "--windowed",
        "--name", APP,
        "--add-data", f"assets{SEP}assets",
        "--collect-data", "customtkinter",
    ]
    if importlib.util.find_spec("tkinterdnd2"):
        cmd += ["--collect-all", "tkinterdnd2"]
    if system == "windows":
        cmd += ["--icon", os.path.join("assets", "app.ico")]
    elif system == "macos":
        cmd += ["--icon", os.path.join("assets", "app.icns"),
                "--osx-bundle-identifier", BUNDLE_ID]
    cmd.append("s3_explorer.py")
    run(cmd)

    dist = os.path.join(ROOT, "dist")
    exe = os.path.join(dist, f"{APP}.exe" if system == "windows" else APP)
    app = os.path.join(dist, f"{APP}.app")
    produced = app if (system == "macos" and os.path.isdir(app)) else exe
    print(f"\nBuild local prêt : {produced}")
    print("(exécutable de test — pour distribuer, utilisez : python build.py --mode release)")
    return 0


# ─────────────────────────────────────────────────────────────────────────
#  Mode release : Nuitka --standalone (binaire natif)
# ─────────────────────────────────────────────────────────────────────────

def build_release(system: str, arch: str, version: str) -> int:
    require("nuitka", '"nuitka>=2.4"', "release")
    num_version = numeric_version(version)
    dist = os.path.join(ROOT, "dist")
    os.makedirs(dist, exist_ok=True)

    cmd = [
        sys.executable, "-m", "nuitka",
        "--standalone",                       # un dossier autonome (jamais --onefile : son stub est signalé)
        "--assume-yes-for-downloads",         # laisse Nuitka récupérer ses outils sans poser de question
        "--enable-plugin=tk-inter",           # prise en charge de tkinter / customtkinter
        "--include-package=customtkinter",
        "--include-package-data=customtkinter",   # thèmes .json et polices .otf de customtkinter
        "--include-package-data=botocore",        # modèles de services S3 (indispensable à boto3)
        "--include-package-data=boto3",
        "--include-package-data=certifi",         # certificats TLS (connexion HTTPS vérifiée)
        "--include-data-dir=assets=assets",       # nos icônes
        f"--output-dir={dist}",
        f"--company-name={COMPANY}",
        f"--product-name={APP}",
        f"--file-version={num_version}",
        f"--product-version={num_version}",
        f"--file-description={DESCRIPTION}",
        f"--copyright={COPYRIGHT}",
    ]
    if importlib.util.find_spec("tkinterdnd2"):
        cmd += ["--include-package=tkinterdnd2", "--include-package-data=tkinterdnd2"]

    if system == "windows":
        cmd += [
            "--windows-console-mode=disable",
            f"--windows-icon-from-ico={os.path.join('assets', 'app.ico')}",
            f"--output-filename={APP}.exe",
        ]
    elif system == "macos":
        cmd += [
            "--macos-create-app-bundle",
            f"--macos-app-icon={os.path.join('assets', 'app.icns')}",
            f"--macos-app-name={APP}",
            f"--macos-signed-app-name={BUNDLE_ID}",
            "--macos-app-mode=gui",
        ]
    else:
        cmd += [f"--output-filename={APP}"]

    cmd.append("s3_explorer.py")
    run(cmd)

    base = os.path.join(dist, f"Explorateur-S3-{version}-{system}-{arch}")
    if system == "macos":
        produced = find_output(dist, ".app")
        app_path = os.path.join(dist, f"{APP}.app")
        if os.path.abspath(produced) != os.path.abspath(app_path):
            if os.path.isdir(app_path):
                shutil.rmtree(app_path)
            os.rename(produced, app_path)
        archive = base + ".zip"
        if os.path.exists(archive):
            os.remove(archive)
        # ditto conserve les attributs et liens symboliques du .app (le zip de Python ne le fait pas)
        run(["ditto", "-c", "-k", "--keepParent", app_path, archive])
    else:
        produced = find_output(dist, ".dist")
        folder = os.path.join(dist, APP)
        if os.path.abspath(produced) != os.path.abspath(folder):
            if os.path.isdir(folder):
                shutil.rmtree(folder)
            os.rename(produced, folder)
        fmt = "zip" if system == "windows" else "gztar"
        archive = shutil.make_archive(base, fmt, root_dir=dist, base_dir=APP)

    print(f"\nArchive release prête : {archive}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Construit l'Explorateur S3.")
    parser.add_argument("--mode", choices=["local", "release"], default="local",
                        help="local = PyInstaller onefile (rapide) ; release = Nuitka natif (lent, distribuable)")
    parser.add_argument("--version", default=os.environ.get("APP_VERSION", "dev"),
                        help="numéro de version mis dans le nom de l'archive release (ex. 1.2.0)")
    args = parser.parse_args()
    version = args.version.lstrip("vV") or "dev"
    system, arch = target()

    print(f"== Explorateur S3 — build {args.mode} ({system}-{arch}) ==", flush=True)
    if args.mode == "local":
        return build_local(system)
    return build_release(system, arch, version)


if __name__ == "__main__":
    sys.exit(main())
