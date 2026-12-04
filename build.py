"""
Construit l'Explorateur S3 avec Nuitka et produit une archive prête à distribuer.

Nuitka compile le code Python en C puis en binaire natif. Contrairement à PyInstaller,
il n'y a ni interpréteur embarqué extrait dans un dossier temporaire au lancement, ni
« stub » auto-décompressant : c'est exactement ce schéma d'extraction-puis-exécution que
les moteurs antivirus heuristiques signalent. Le binaire produit par Nuitka est signalé
beaucoup moins souvent (sans garantie : une passerelle d'entreprise peut toujours bloquer).

On reste en mode --standalone (un dossier), PAS --onefile : le mode fichier unique de Nuitka
recrée un stub auto-extractible qui déclenche les mêmes faux positifs.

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
COMPANY = "PFSF"
DESCRIPTION = "Explorateur S3 - client de bureau pour stockages S3"
COPYRIGHT = "Open Source - Licence MIT"


def target() -> tuple[str, str]:
    system = {"darwin": "macos", "win32": "windows"}.get(sys.platform, "linux")
    machine = platform.machine().lower()
    arch = {"amd64": "x64", "x86_64": "x64", "arm64": "arm64", "aarch64": "arm64"}.get(machine, machine)
    return system, arch


def run(cmd: list[str]) -> None:
    print("+", " ".join(f'"{c}"' if " " in c else c for c in cmd), flush=True)
    subprocess.run(cmd, cwd=ROOT, check=True)


def numeric_version(version: str) -> str:
    """Nuitka --file-version attend un format numérique X.Y.Z ; 'dev-5' devient '5.0.0', 'dev' -> '0.0.0'."""
    nums = re.findall(r"\d+", version)[:4]
    while len(nums) < 3:
        nums.append("0")
    return ".".join(nums)


def find_output(dist: str, suffix: str) -> str:
    """Nuitka nomme ses sorties d'après le module (s3_explorer.dist / s3_explorer.app).
    On récupère le dossier produit sans présumer de son nom exact."""
    matches = [d for d in os.listdir(dist) if d.endswith(suffix)]
    if not matches:
        raise SystemExit(f"Sortie Nuitka introuvable (*{suffix}) dans {dist}")
    return os.path.join(dist, matches[0])


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--version",
        default=os.environ.get("APP_VERSION", "dev"),
        help="numéro de version mis dans le nom de l'archive (ex. 1.2.0)",
    )
    version = parser.parse_args().version.lstrip("vV") or "dev"
    num_version = numeric_version(version)
    system, arch = target()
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

    print(f"\nArchive prête : {archive}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
