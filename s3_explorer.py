"""
Explorateur S3 — client de bureau pour stockages compatibles S3
(Ceph, MinIO, Dell EMC ECS, AWS…).

Interface claire inspirée de macOS : barre latérale comptes / buckets,
liste en colonnes triable, inspecteur avec aperçu, panneau d'activité.

Dépendances : customtkinter, boto3, pillow
Optionnel    : tkinterdnd2 (glisser-déposer de fichiers depuis le bureau)
"""

from __future__ import annotations

import base64
import configparser
import hashlib
import io
import json
import os
import queue
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import traceback
import uuid
import darkdetect
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

import tkinter as tk
import tkinter.font as tkfont
from tkinter import filedialog, ttk

import boto3
from boto3.s3.transfer import TransferConfig
from botocore.client import Config
import customtkinter as ctk
from PIL import Image, ImageDraw, ImageOps, ImageTk
import urllib3

try:  # Glisser-déposer : facultatif
    from tkinterdnd2 import DND_FILES, TkinterDnD

    HAS_DND = True
except Exception:  # pragma: no cover
    HAS_DND = False

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
ctk.set_appearance_mode("Light")
ctk.set_default_color_theme("blue")


def _native_cursor(self, *args, **kwargs):
    """customtkinter affiche une « main » au survol des boutons : ce n'est pas
    le comportement natif (macOS / Windows gardent la flèche). On la neutralise."""
    return None


for _cls_name in ("CTkButton", "CTkCheckBox", "CTkSwitch", "CTkRadioButton",
                  "CTkOptionMenu", "CTkComboBox", "CTkSegmentedButton"):
    _cls = getattr(ctk, _cls_name, None)
    if _cls is not None and hasattr(_cls, "_set_cursor"):
        _cls._set_cursor = _native_cursor

# ═══════════════════════════════════════════════════════════════════════
#  Constantes
# ═══════════════════════════════════════════════════════════════════════

APP_NAME = "Explorateur S3"
MAX_WORKERS = 4
PREVIEW_TEXT_BYTES = 128 * 1024
PREVIEW_IMAGE_MAX = 20 * 1024 * 1024
SHARE_LINK_SECONDS = 7 * 24 * 3600

IS_MAC = sys.platform == "darwin"
IS_WIN = os.name == "nt"
MOD = "Command" if IS_MAC else "Control"
KEY_LABEL = "⌘" if IS_MAC else "Ctrl+"
RIGHT_CLICK = ("<Button-2>", "<Control-Button-1>") if IS_MAC else ("<Button-3>",)


def _app_dir() -> str:
    """Dossier qui contient l'application : le script, le .exe (Windows) ou le .app (macOS)."""
    if getattr(sys, "frozen", False):
        exe_dir = os.path.dirname(os.path.abspath(sys.executable))
        if IS_MAC and exe_dir.endswith(".app/Contents/MacOS"):
            return os.path.dirname(os.path.dirname(os.path.dirname(exe_dir)))
        return exe_dir
    return os.path.dirname(os.path.abspath(__file__))


APP_ID = "fr.explorateur-s3.app"           # identifiant du bundle macOS
PORTABLE_DIR_MAC = "explorateur-s3-portable-data"


def _user_data_dir() -> str:
    """Emplacement standard des données de l'application, selon le système :
    macOS   ~/Library/Application Support/fr.explorateur-s3.app
    Windows %LOCALAPPDATA%\\Explorateur S3   (reste sur la machine, ne suit pas le profil itinérant)
    Linux   $XDG_CONFIG_HOME/explorateur-s3  (par défaut ~/.config/explorateur-s3)"""
    if IS_MAC:
        return os.path.join(os.path.expanduser("~/Library/Application Support"), APP_ID)
    if IS_WIN:
        base = os.environ.get("LOCALAPPDATA") or os.path.join(os.path.expanduser("~"), "AppData", "Local")
        return os.path.join(base, APP_NAME)
    base = os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")
    return os.path.join(base, "explorateur-s3")


def _portable_dir() -> str | None:
    """Mode portable facultatif, sur le modèle de VS Code : il s'active seulement si
    l'utilisateur crée lui-même le dossier.
    Windows / Linux : dossier « data » dans le dossier de l'application.
    macOS : dossier « explorateur-s3-portable-data » à côté du .app."""
    name = PORTABLE_DIR_MAC if IS_MAC else "data"
    path = os.path.join(_app_dir(), name)
    return path if os.path.isdir(path) else None


def _profiles_file() -> str:
    portable = _portable_dir()
    if portable:
        return os.path.join(portable, "profiles.json")
    path = os.path.join(_user_data_dir(), "profiles.json")
    legacy = os.path.expanduser("~/.s3_explorer_profiles.json")  # emplacement du prototype
    if not os.path.exists(path) and os.path.exists(legacy):
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            shutil.move(legacy, path)
        except Exception:
            return legacy
    return path


def resource_path(*parts: str) -> str:
    """Chemin d'un fichier fourni avec l'app (fonctionne aussi une fois empaquetée par PyInstaller)."""
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, *parts)


PROFILES_FILE = _profiles_file()
PORTABLE = _portable_dir() is not None


class C:
    """Palette dynamique inspirée d'Apple (macOS Clair / Sombre)."""

    LIGHT = {
        "WINDOW": "#FFFFFF",
        "SIDEBAR": "#F5F5F7",
        "SURFACE": "#F5F5F7",
        "CONTROL": "#EDEDF0",
        "CONTROL_HOVER": "#E3E3E8",
        "HOVER": "#F0F0F3",
        "SIDEBAR_HOVER": "#EAEAEE",
        "SIDEBAR_SELECTED": "#E2E2E7",
        "SELECTION": "#DCE9FB",
        "SEPARATOR": "#E5E5EA",
        "TEXT": "#1D1D1F",
        "TEXT_2": "#6E6E73",
        "TEXT_3": "#8E8E93",
        "TEXT_4": "#C7C7CC",
        "ACCENT": "#0071E3",
        "ACCENT_HOVER": "#0062C4",
        "DANGER": "#FF3B30",
        "DANGER_HOVER": "#E0342A",
        "SUCCESS": "#34C759",
        "WARNING": "#FF9F0A",
        "TOAST": "#2C2C2E",
        "SCROLL": "#D1D1D6",
        "SCROLL_HOVER": "#AEAEB2",
    }

    DARK = {
        "WINDOW": "#1E1E1E",
        "SIDEBAR": "#252526",
        "SURFACE": "#2A2A2D",
        "CONTROL": "#323236",
        "CONTROL_HOVER": "#3E3E42",
        "HOVER": "#2D2D30",
        "SIDEBAR_HOVER": "#2E2E32",
        "SIDEBAR_SELECTED": "#37373D",
        "SELECTION": "#0A3A6E",
        "SEPARATOR": "#38383D",
        "TEXT": "#F5F5F7",
        "TEXT_2": "#A1A1A6",
        "TEXT_3": "#8E8E93",
        "TEXT_4": "#5A5A5E",
        "ACCENT": "#0A84FF",
        "ACCENT_HOVER": "#409CFF",
        "DANGER": "#FF453A",
        "DANGER_HOVER": "#FF6961",
        "SUCCESS": "#30D158",
        "WARNING": "#FF9F0A",
        "TOAST": "#3A3A3C",
        "SCROLL": "#48484A",
        "SCROLL_HOVER": "#636366",
    }

    mode = "light"

    @classmethod
    def apply(cls, mode: str):
        cls.mode = "dark" if mode == "dark" else "light"
        palette = cls.DARK if cls.mode == "dark" else cls.LIGHT
        for k, v in palette.items():
            setattr(cls, k, v)
        ctk.set_appearance_mode("Dark" if cls.mode == "dark" else "Light")


C.apply("light")


class S:
    """Système de tailles unique : toute l'interface s'y réfère."""

    CAPTION = 11          # légendes, en-têtes de section, barre d'état
    BODY = 13             # texte courant, listes, boutons
    TITLE = 15            # titres (inspecteur, dialogues, états vides)
    ICON_SM = 13          # icônes dans les petits boutons (+, ×, copier)
    ICON = 16             # icônes de barre d'outils, barre latérale, lignes
    ICON_HERO = 56        # icônes des états vides
    CONTROL = 28          # hauteur de TOUS les contrôles (boutons, champs, lignes)
    SMALL_CONTROL = 22    # petits boutons icône
    TOOL_W = 32           # largeur des boutons icône de la barre d'outils
    RADIUS = 7
    PAD = 16              # marge des panneaux
    GAP = 8               # espacement entre éléments
    SIDEBAR_W, SIDEBAR_MIN, SIDEBAR_MAX = 220, 170, 380
    INSPECTOR_W, INSPECTOR_MIN = 380, 260
    LIST_MIN = 340
    SPLIT = 7             # zone de saisie des séparateurs redimensionnables
    WINDOW_MIN = (640, 440)
    DOCK_SIDEBAR_AT = 780  # en dessous, la barre latérale passe en surimpression


class F:
    """Polices, initialisées une fois la fenêtre créée."""

    family = "TkDefaultFont"
    mono = "TkFixedFont"


def init_fonts(root) -> None:
    families = set(tkfont.families(root))

    def first(candidates, fallback):
        for name in candidates:
            if name in families:
                return name
        return fallback

    if IS_MAC:
        default = tkfont.nametofont("TkDefaultFont").actual().get("family", "Helvetica Neue")
        F.family = first(("SF Pro Text", "SF Pro"), default)
        F.mono = first(("SF Mono", "Menlo"), "Monaco")
    elif IS_WIN:
        F.family = first(("Segoe UI Variable Text", "Segoe UI"), "Arial")
        F.mono = first(("Cascadia Mono", "Consolas"), "Courier New")
    else:
        F.family = first(("Inter", "Cantarell", "Ubuntu", "Noto Sans", "DejaVu Sans"), "Helvetica")
        F.mono = first(("JetBrains Mono", "DejaVu Sans Mono", "Noto Sans Mono"), "Courier")

    F.body = ctk.CTkFont(family=F.family, size=S.BODY)
    F.body_bold = ctk.CTkFont(family=F.family, size=S.BODY, weight="bold")
    F.small = ctk.CTkFont(family=F.family, size=S.CAPTION)
    F.small_bold = ctk.CTkFont(family=F.family, size=S.CAPTION, weight="bold")
    F.title = ctk.CTkFont(family=F.family, size=S.TITLE, weight="bold")
    F.code = ctk.CTkFont(family=F.mono, size=S.CAPTION + 1)


# ═══════════════════════════════════════════════════════════════════════
#  Outils S3 (inchangés sur le fond : compatibilité Ceph / ECS / MinIO)
# ═══════════════════════════════════════════════════════════════════════


def build_s3_boto_config() -> Config:
    """Configure botocore pour les serveurs S3 compatibles (Ceph, MinIO, ECS…)."""
    base_kwargs = {
        "signature_version": "s3v4",
        "s3": {"addressing_style": "path"},
        "connect_timeout": 8,
        "read_timeout": 60,
        "retries": {"max_attempts": 3, "mode": "standard"},
        "max_pool_connections": 32,
    }
    try:
        return Config(
            **base_kwargs,
            request_checksum_calculation="when_required",
            response_checksum_validation="when_required",
        )
    except TypeError:
        return Config(**base_kwargs)


def _inject_content_md5_on_delete_objects(request, **kwargs):
    """Injecte le header Content-MD5 exigé par Dell EMC ECS sur DeleteObjects."""
    if "Content-MD5" not in request.headers and request.body is not None:
        body = request.body.encode("utf-8") if isinstance(request.body, str) else request.body
        request.headers["Content-MD5"] = base64.b64encode(hashlib.md5(body).digest()).decode("ascii")


def create_s3_client(creds: dict, verify_ssl: bool):
    """Crée un client boto3. Une session dédiée évite les accès concurrents
    à la session par défaut (non thread-safe). Le client, lui, est partageable."""
    session = boto3.session.Session()
    client = session.client(
        "s3",
        aws_access_key_id=creds["aws_access_key_id"],
        aws_secret_access_key=creds["aws_secret_access_key"],
        endpoint_url=creds["endpoint_url"],
        region_name=creds["region_name"],
        verify=verify_ssl,
        config=build_s3_boto_config(),
    )
    client.meta.events.register("before-sign.s3.DeleteObjects", _inject_content_md5_on_delete_objects)
    return client


TRANSFER_CONFIG = TransferConfig(max_concurrency=4, multipart_threshold=16 * 1024 * 1024)


def parse_s3cfg_content(content: str) -> dict:
    """Parse le contenu brut d'un .s3cfg, même sans en-tête [default]."""
    if not any(line.strip().startswith("[") for line in content.splitlines()):
        content = "[default]\n" + content
    config = configparser.ConfigParser(strict=False, interpolation=None)
    config.read_string(content)
    if not config.sections():
        raise ValueError("Aucune section trouvée dans le fichier.")
    section = "default" if "default" in config else config.sections()[0]
    cfg = config[section]

    access_key = cfg.get("access_key", "").strip()
    secret_key = cfg.get("secret_key", "").strip()
    host_base = cfg.get("host_base", "s3.amazonaws.com").strip()
    use_https = cfg.get("use_https", "True").strip().lower() == "true"
    region = cfg.get("bucket_location", "us-east-1").strip()

    if not access_key or not secret_key:
        raise ValueError("access_key ou secret_key introuvable dans le fichier.")

    protocol = "https" if use_https else "http"
    endpoint_url = host_base if host_base.startswith("http") else f"{protocol}://{host_base}"
    return {
        "aws_access_key_id": access_key,
        "aws_secret_access_key": secret_key,
        "endpoint_url": endpoint_url,
        "region_name": region or "us-east-1",
    }


def build_s3cfg(creds: dict) -> str:
    """Reconstitue un .s3cfg minimal à partir des champs du formulaire."""
    url = creds["endpoint_url"].strip()
    use_https = not url.lower().startswith("http://")
    host = re.sub(r"^https?://", "", url, flags=re.I).rstrip("/")
    return ("[default]\n"
            f"access_key = {creds['aws_access_key_id']}\n"
            f"secret_key = {creds['aws_secret_access_key']}\n"
            f"host_base = {host}\n"
            f"host_bucket = {host}\n"
            f"use_https = {'True' if use_https else 'False'}\n"
            f"bucket_location = {creds.get('region_name') or 'us-east-1'}\n")


ERROR_MESSAGES = {
    "AccessDenied": "Accès refusé.",
    "403": "Accès refusé.",
    "404": "Élément introuvable.",
    "NoSuchKey": "Fichier introuvable (déjà supprimé ?).",
    "NoSuchBucket": "Ce bucket n’existe pas ou plus.",
    "InvalidAccessKeyId": "Clé d’accès inconnue du serveur.",
    "SignatureDoesNotMatch": "Clé secrète incorrecte.",
    "RequestTimeTooSkewed": "L’horloge de cet ordinateur est décalée par rapport au serveur.",
    "SlowDown": "Le serveur limite les requêtes, réessayez dans un instant.",
    "BucketNotEmpty": "Le bucket n’est pas vide.",
}


def friendly_error(exc: Exception) -> str:
    try:
        from botocore.exceptions import (
            ClientError,
            ConnectTimeoutError,
            EndpointConnectionError,
            ReadTimeoutError,
            SSLError,
        )
    except Exception:  # pragma: no cover
        return str(exc)
    if isinstance(exc, ClientError):
        err = exc.response.get("Error", {})
        code, msg = err.get("Code", ""), err.get("Message", "")
        return ERROR_MESSAGES.get(code) or (f"{code} — {msg}" if msg else code) or str(exc)
    if isinstance(exc, SSLError):
        return ("Certificat TLS refusé. Si le serveur utilise un certificat interne, "
                "désactivez la vérification TLS pour ce compte (clic droit sur le compte).")
    if isinstance(exc, (EndpointConnectionError, ConnectTimeoutError)):
        return "Serveur injoignable. Vérifiez l’adresse du serveur et votre connexion."
    if isinstance(exc, ReadTimeoutError):
        return "Le serveur met trop de temps à répondre."
    return str(exc) or exc.__class__.__name__


# ═══════════════════════════════════════════════════════════════════════
#  Formatage
# ═══════════════════════════════════════════════════════════════════════

MONTHS = ["janv.", "févr.", "mars", "avr.", "mai", "juin",
          "juil.", "août", "sept.", "oct.", "nov.", "déc."]


def format_size(n) -> str:
    if n is None:
        return "—"
    if n < 1024:
        return f"{n} octet" + ("s" if n > 1 else "")
    value = float(n)
    for unit in ("Ko", "Mo", "Go", "To", "Po"):
        value /= 1024
        if value < 1024 or unit == "Po":
            text = f"{value:.1f}".rstrip("0").rstrip(".")
            return f"{text.replace('.', ',')} {unit}"
    return f"{n} octets"


def format_count(n: int) -> str:
    return f"{n:,}".replace(",", " ")


def plural(n: int, word: str, word_pl: str | None = None) -> str:
    return f"{format_count(n)} {word if n <= 1 else (word_pl or word + 's')}"


def format_date(dt) -> str:
    if dt is None:
        return "—"
    try:
        local = dt.astimezone()
    except Exception:
        local = dt
    today = datetime.now().date()
    d = local.date()
    hm = local.strftime("%H:%M")
    if d == today:
        return f"Aujourd’hui à {hm}"
    if (today - d).days == 1:
        return f"Hier à {hm}"
    return f"{d.day} {MONTHS[d.month - 1]} {d.year} à {hm}"


def natural_key(text: str):
    """Tri « naturel » à la Finder : fichier2 avant fichier10."""
    return [(0, int(part), "") if part.isdigit() else (1, 0, part)
            for part in re.split(r"(\d+)", text.lower()) if part]


def ellipsize(text: str, max_len: int) -> str:
    return text if len(text) <= max_len else text[: max_len - 1] + "…"


def safe_relpath(rel: str) -> str | None:
    """Neutralise les clés S3 contenant « .. » ou des chemins absolus."""
    parts = [p for p in rel.replace("\\", "/").split("/") if p not in ("", ".", "..")]
    return os.path.join(*parts) if parts else None


IMAGE_EXT = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".tif", ".tiff"}
BINARY_EXT = {
    ".pdf", ".zip", ".gz", ".tgz", ".tar", ".7z", ".rar", ".bz2", ".xz", ".zst",
    ".mp4", ".mov", ".mkv", ".avi", ".webm", ".mp3", ".wav", ".flac", ".m4a", ".aac",
    ".docx", ".doc", ".xlsx", ".xls", ".pptx", ".ppt", ".parquet", ".heic", ".iso",
    ".exe", ".dmg", ".bin", ".so", ".dll", ".jar", ".class", ".pyc", ".sqlite", ".db",
}

KINDS = {
    ".png": ("Image PNG", "file_image"), ".jpg": ("Image JPEG", "file_image"),
    ".jpeg": ("Image JPEG", "file_image"), ".gif": ("Image GIF", "file_image"),
    ".webp": ("Image WebP", "file_image"), ".bmp": ("Image BMP", "file_image"),
    ".tif": ("Image TIFF", "file_image"), ".tiff": ("Image TIFF", "file_image"),
    ".heic": ("Image HEIC", "file_image"), ".svg": ("Image SVG", "file_image"),
    ".pdf": ("Document PDF", "file_pdf"),
    ".txt": ("Texte", "file_text"), ".md": ("Markdown", "file_text"),
    ".log": ("Journal", "file_text"), ".rtf": ("Texte RTF", "file_text"),
    ".doc": ("Document Word", "file_text"), ".docx": ("Document Word", "file_text"),
    ".ppt": ("Présentation", "file_text"), ".pptx": ("Présentation", "file_text"),
    ".xls": ("Classeur Excel", "file_data"), ".xlsx": ("Classeur Excel", "file_data"),
    ".csv": ("CSV", "file_data"), ".tsv": ("TSV", "file_data"),
    ".parquet": ("Parquet", "file_data"), ".sqlite": ("Base SQLite", "file_data"),
    ".json": ("JSON", "file_code"), ".xml": ("XML", "file_code"),
    ".yaml": ("YAML", "file_code"), ".yml": ("YAML", "file_code"),
    ".toml": ("TOML", "file_code"), ".ini": ("Configuration", "file_code"),
    ".cfg": ("Configuration", "file_code"), ".conf": ("Configuration", "file_code"),
    ".py": ("Python", "file_code"), ".js": ("JavaScript", "file_code"),
    ".ts": ("TypeScript", "file_code"), ".html": ("HTML", "file_code"),
    ".css": ("CSS", "file_code"), ".sh": ("Script shell", "file_code"),
    ".sql": ("SQL", "file_code"), ".java": ("Java", "file_code"),
    ".go": ("Go", "file_code"), ".rs": ("Rust", "file_code"),
    ".zip": ("Archive ZIP", "file_archive"), ".gz": ("Archive GZ", "file_archive"),
    ".tgz": ("Archive TGZ", "file_archive"), ".tar": ("Archive TAR", "file_archive"),
    ".7z": ("Archive 7Z", "file_archive"), ".rar": ("Archive RAR", "file_archive"),
    ".bz2": ("Archive BZ2", "file_archive"), ".xz": ("Archive XZ", "file_archive"),
    ".zst": ("Archive ZST", "file_archive"),
    ".mp4": ("Vidéo MPEG-4", "file_media"), ".mov": ("Vidéo QuickTime", "file_media"),
    ".mkv": ("Vidéo MKV", "file_media"), ".avi": ("Vidéo AVI", "file_media"),
    ".webm": ("Vidéo WebM", "file_media"), ".mp3": ("Audio MP3", "file_media"),
    ".wav": ("Audio WAV", "file_media"), ".flac": ("Audio FLAC", "file_media"),
    ".m4a": ("Audio M4A", "file_media"), ".aac": ("Audio AAC", "file_media"),
}


def ext_of(name: str) -> str:
    return os.path.splitext(name)[1].lower()


def kind_of(name: str) -> tuple[str, str]:
    ext = ext_of(name)
    if ext in KINDS:
        return KINDS[ext]
    return (f"Fichier {ext[1:].upper()}" if ext else "Document"), "file_generic"


# ═══════════════════════════════════════════════════════════════════════
#  Icônes vectorielles dessinées à la volée (aucun fichier externe)
# ═══════════════════════════════════════════════════════════════════════


try:  # Icônes Lucide pré-rendues (fichier s3_explorer_icons.py, à placer à côté de ce script)
    from s3_explorer_icons import ICONS as _ICON_DATA
except Exception:  # pragma: no cover
    _ICON_DATA = {}


class Icons:
    """Icônes Lucide (https://lucide.dev, licence ISC) pré-rendues en 128 px puis réduites
    à la taille exacte demandée ; les icônes monochromes sont recolorées à la volée.
    Si le fichier d'icônes est absent, des icônes dessinées par le code servent de secours."""

    SS = 4

    def __init__(self):
        self._ctk: dict = {}
        self._tk: dict = {}
        self._src: dict = {}

    def _source(self, name: str):
        if name not in self._src:
            entry = _ICON_DATA.get(name)
            if entry is None:
                self._src[name] = None
            else:
                kind, data = entry
                img = Image.open(io.BytesIO(base64.b64decode(data)))
                img.load()
                self._src[name] = (kind, img)
        return self._src[name]

    # -- API ---------------------------------------------------------------
    def pil(self, name: str, px: int, color: str = C.TEXT_2) -> Image.Image:
        px = max(1, int(px))
        src = self._source(name)
        if src is not None:
            kind, img = src
            if kind == "mask":
                alpha = img.convert("L").resize((px, px), Image.LANCZOS)
                out = Image.new("RGBA", (px, px), color)
                out.putalpha(alpha)
                return out
            # redimensionnement en alpha prémultiplié : pas de liseré sombre sur les bords
            return img.convert("RGBa").resize((px, px), Image.LANCZOS).convert("RGBA")
        return self._draw(name, px, color)

    def _draw(self, name: str, px: int, color: str) -> Image.Image:
        w = px * self.SS
        img = Image.new("RGBA", (w, w), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        painter = getattr(self, f"_p_{name}", None) or self._p_file_generic
        painter(d, w, color, max(2, round(w * 0.085)))
        return img.resize((px, px), Image.LANCZOS)

    def ctk(self, name: str, size: int, color: str = C.TEXT_2) -> ctk.CTkImage:
        key = (name, size, color)
        if key not in self._ctk:
            img = self.pil(name, size * 2, color)  # 2x pour les écrans Retina / HiDPI
            self._ctk[key] = ctk.CTkImage(light_image=img, dark_image=img, size=(size, size))
        return self._ctk[key]

    def tk(self, name: str, px: int, color: str = C.TEXT_2) -> ImageTk.PhotoImage:
        key = (name, px, color)
        if key not in self._tk:
            self._tk[key] = ImageTk.PhotoImage(self.pil(name, px, color))
        return self._tk[key]

    def clear_cache(self):
        self._ctk.clear()
        self._tk.clear()

    # -- Primitives ----------------------------------------------------------
    @staticmethod
    def _xy(w, pts):
        return [(x * w, y * w) for x, y in pts]

    def _line(self, d, w, pts, color, lw):
        d.line(self._xy(w, pts), fill=color, width=lw, joint="curve")
        r = lw / 2
        for x, y in self._xy(w, [pts[0], pts[-1]]):
            d.ellipse([x - r, y - r, x + r, y + r], fill=color)

    def _rrect(self, d, w, box, radius, **kw):
        x0, y0, x1, y1 = box
        d.rounded_rectangle([x0 * w, y0 * w, x1 * w, y1 * w], radius=radius * w, **kw)

    # -- Icônes colorées (fichiers & dossiers) --------------------------------
    def _p_folder(self, d, w, color, lw):
        back, front = "#4AA3EE", "#7EC1F7"
        self._rrect(d, w, (0.06, 0.18, 0.46, 0.40), 0.06, fill=back)
        self._rrect(d, w, (0.06, 0.25, 0.94, 0.84), 0.07, fill=back)
        self._rrect(d, w, (0.06, 0.34, 0.94, 0.84), 0.07, fill=front)

    def _page(self, d, w):
        x0, y0, x1, y1, f = 0.20, 0.07, 0.80, 0.93, 0.20
        pts = self._xy(w, [(x0, y0), (x1 - f, y0), (x1, y0 + f), (x1, y1), (x0, y1)])
        d.polygon(pts, fill="#FFFFFF", outline="#BDBDC2", width=max(1, round(w * 0.03)))
        fold = self._xy(w, [(x1 - f, y0), (x1 - f, y0 + f), (x1, y0 + f)])
        d.polygon(fold, fill="#E5E5EA", outline="#BDBDC2", width=max(1, round(w * 0.03)))

    def _bars(self, d, w, color, rows):
        h = w * 0.045
        for y, x0, x1 in rows:
            d.rounded_rectangle([x0 * w, y * w - h / 2, x1 * w, y * w + h / 2], radius=h / 2, fill=color)

    def _p_file_generic(self, d, w, color, lw):
        self._page(d, w)
        self._bars(d, w, "#D1D1D6", [(0.50, 0.32, 0.68), (0.62, 0.32, 0.68), (0.74, 0.32, 0.56)])

    def _p_file_text(self, d, w, color, lw):
        self._page(d, w)
        self._bars(d, w, "#8E8E93", [(0.40, 0.32, 0.68), (0.51, 0.32, 0.68),
                                     (0.62, 0.32, 0.68), (0.73, 0.32, 0.54)])

    def _p_file_code(self, d, w, color, lw):
        self._page(d, w)
        self._bars(d, w, "#AF52DE", [(0.40, 0.32, 0.56), (0.51, 0.38, 0.68),
                                     (0.62, 0.38, 0.62), (0.73, 0.32, 0.50)])

    def _p_file_data(self, d, w, color, lw):
        self._page(d, w)
        g = "#30B158"
        t = max(1, round(w * 0.03))
        x0, x1, y0, y1 = 0.30 * w, 0.70 * w, 0.38 * w, 0.78 * w
        d.rectangle([x0, y0, x1, y1], outline=g, width=t)
        for k in (1, 2):
            yy = y0 + (y1 - y0) * k / 3
            d.line([(x0, yy), (x1, yy)], fill=g, width=t)
        d.line([((x0 + x1) / 2, y0), ((x0 + x1) / 2, y1)], fill=g, width=t)
        d.rectangle([x0, y0, x1, y0 + (y1 - y0) / 3], fill=g)

    def _p_file_image(self, d, w, color, lw):
        self._page(d, w)
        d.polygon(self._xy(w, [(0.28, 0.80), (0.44, 0.54), (0.55, 0.69),
                               (0.62, 0.60), (0.73, 0.80)]), fill="#34C759")
        d.ellipse([0.56 * w, 0.36 * w, 0.68 * w, 0.48 * w], fill="#FF9F0A")

    def _p_file_pdf(self, d, w, color, lw):
        self._page(d, w)
        self._rrect(d, w, (0.27, 0.56, 0.73, 0.80), 0.04, fill="#FF3B30")
        self._bars(d, w, "#D1D1D6", [(0.40, 0.32, 0.68)])

    def _p_file_archive(self, d, w, color, lw):
        self._page(d, w)
        g = "#8E8E93"
        for i in range(6):
            y = 0.18 + i * 0.075
            x = 0.46 if i % 2 == 0 else 0.52
            d.rectangle([x * w, y * w, (x + 0.06) * w, (y + 0.05) * w], fill=g)
        self._rrect(d, w, (0.44, 0.64, 0.60, 0.80), 0.03, outline=g, width=max(1, round(w * 0.035)))

    def _p_file_media(self, d, w, color, lw):
        self._page(d, w)
        d.polygon(self._xy(w, [(0.42, 0.44), (0.42, 0.74), (0.66, 0.59)]), fill="#FF2D55")

    # -- Icônes « trait » monochromes ----------------------------------------
    def _p_chevron_left(self, d, w, c, lw):
        self._line(d, w, [(0.62, 0.20), (0.36, 0.50), (0.62, 0.80)], c, lw)

    def _p_chevron_right(self, d, w, c, lw):
        self._line(d, w, [(0.38, 0.20), (0.64, 0.50), (0.38, 0.80)], c, lw)

    def _p_chevron_up(self, d, w, c, lw):
        self._line(d, w, [(0.20, 0.62), (0.50, 0.36), (0.80, 0.62)], c, lw)

    def _p_search(self, d, w, c, lw):
        d.ellipse([0.16 * w, 0.16 * w, 0.66 * w, 0.66 * w], outline=c, width=lw)
        self._line(d, w, [(0.61, 0.61), (0.84, 0.84)], c, lw)

    def _p_plus(self, d, w, c, lw):
        self._line(d, w, [(0.50, 0.20), (0.50, 0.80)], c, lw)
        self._line(d, w, [(0.20, 0.50), (0.80, 0.50)], c, lw)

    def _tray(self, d, w, c, lw):
        self._line(d, w, [(0.18, 0.60), (0.18, 0.84), (0.82, 0.84), (0.82, 0.60)], c, lw)

    def _p_upload(self, d, w, c, lw):
        self._tray(d, w, c, lw)
        self._line(d, w, [(0.50, 0.66), (0.50, 0.14)], c, lw)
        self._line(d, w, [(0.31, 0.33), (0.50, 0.14), (0.69, 0.33)], c, lw)

    def _p_download(self, d, w, c, lw):
        self._tray(d, w, c, lw)
        self._line(d, w, [(0.50, 0.14), (0.50, 0.66)], c, lw)
        self._line(d, w, [(0.31, 0.47), (0.50, 0.66), (0.69, 0.47)], c, lw)

    def _p_refresh(self, d, w, c, lw):
        d.arc([0.18 * w, 0.18 * w, 0.82 * w, 0.82 * w], start=-50, end=250, fill=c, width=lw)
        d.polygon(self._xy(w, [(0.56, 0.08), (0.76, 0.24), (0.52, 0.32)]), fill=c)

    def _p_trash(self, d, w, c, lw):
        self._line(d, w, [(0.18, 0.27), (0.82, 0.27)], c, lw)
        self._line(d, w, [(0.39, 0.27), (0.39, 0.15), (0.61, 0.15), (0.61, 0.27)], c, lw)
        self._line(d, w, [(0.27, 0.27), (0.31, 0.86), (0.69, 0.86), (0.73, 0.27)], c, lw)
        self._line(d, w, [(0.44, 0.42), (0.45, 0.72)], c, lw)
        self._line(d, w, [(0.56, 0.42), (0.55, 0.72)], c, lw)

    def _p_folder_plus(self, d, w, c, lw):
        self._line(d, w, [(0.10, 0.80), (0.10, 0.22), (0.38, 0.22), (0.46, 0.32),
                          (0.90, 0.32), (0.90, 0.80), (0.10, 0.80)], c, lw)
        self._line(d, w, [(0.50, 0.44), (0.50, 0.70)], c, lw)
        self._line(d, w, [(0.37, 0.57), (0.63, 0.57)], c, lw)

    def _p_bucket(self, d, w, c, lw):
        d.ellipse([0.18 * w, 0.12 * w, 0.82 * w, 0.32 * w], outline=c, width=lw)
        self._line(d, w, [(0.18, 0.22), (0.26, 0.80)], c, lw)
        self._line(d, w, [(0.82, 0.22), (0.74, 0.80)], c, lw)
        d.arc([0.26 * w, 0.70 * w, 0.74 * w, 0.90 * w], start=0, end=180, fill=c, width=lw)

    def _p_drive(self, d, w, c, lw):
        self._rrect(d, w, (0.12, 0.30, 0.88, 0.72), 0.10, outline=c, width=lw)
        self._line(d, w, [(0.24, 0.51), (0.48, 0.51)], c, lw)
        d.ellipse([0.68 * w, 0.46 * w, 0.78 * w, 0.56 * w], fill=c)

    def _p_copy(self, d, w, c, lw):
        self._rrect(d, w, (0.16, 0.12, 0.62, 0.64), 0.08, outline=c, width=lw)
        self._rrect(d, w, (0.36, 0.34, 0.84, 0.88), 0.08, fill="#FFFFFF", outline=c, width=lw)

    def _p_share(self, d, w, c, lw):
        self._line(d, w, [(0.36, 0.36), (0.20, 0.36), (0.20, 0.86), (0.80, 0.86),
                          (0.80, 0.36), (0.64, 0.36)], c, lw)
        self._line(d, w, [(0.50, 0.60), (0.50, 0.10)], c, lw)
        self._line(d, w, [(0.34, 0.25), (0.50, 0.10), (0.66, 0.25)], c, lw)

    def _p_open(self, d, w, c, lw):
        self._line(d, w, [(0.46, 0.18), (0.18, 0.18), (0.18, 0.82), (0.82, 0.82), (0.82, 0.54)], c, lw)
        self._line(d, w, [(0.46, 0.54), (0.84, 0.16)], c, lw)
        self._line(d, w, [(0.58, 0.16), (0.84, 0.16), (0.84, 0.42)], c, lw)

    def _p_xmark(self, d, w, c, lw):
        self._line(d, w, [(0.28, 0.28), (0.72, 0.72)], c, lw)
        self._line(d, w, [(0.72, 0.28), (0.28, 0.72)], c, lw)

    def _p_ellipsis(self, d, w, c, lw):
        for x in (0.25, 0.50, 0.75):
            d.ellipse([(x - 0.07) * w, 0.43 * w, (x + 0.07) * w, 0.57 * w], fill=c)

    def _p_sidebar_right(self, d, w, c, lw):
        self._rrect(d, w, (0.10, 0.18, 0.90, 0.82), 0.10, outline=c, width=lw)
        self._line(d, w, [(0.62, 0.18), (0.62, 0.82)], c, lw)

    def _p_sidebar_left(self, d, w, c, lw):
        self._rrect(d, w, (0.10, 0.18, 0.90, 0.82), 0.10, outline=c, width=lw)
        self._line(d, w, [(0.38, 0.18), (0.38, 0.82)], c, lw)

    def _p_activity(self, d, w, c, lw):
        d.ellipse([0.12 * w, 0.12 * w, 0.88 * w, 0.88 * w], outline=c, width=lw)
        self._line(d, w, [(0.50, 0.28), (0.50, 0.66)], c, lw)
        self._line(d, w, [(0.35, 0.52), (0.50, 0.67), (0.65, 0.52)], c, lw)

    def _p_pencil(self, d, w, c, lw):
        self._line(d, w, [(0.22, 0.78), (0.26, 0.60), (0.66, 0.20), (0.80, 0.34), (0.40, 0.74), (0.22, 0.78)], c, lw)

    def _p_eye(self, d, w, c, lw):
        d.arc([0.08 * w, 0.22 * w, 0.92 * w, 1.02 * w], start=200, end=340, fill=c, width=lw)
        d.arc([0.08 * w, -0.02 * w, 0.92 * w, 0.78 * w], start=20, end=160, fill=c, width=lw)
        d.ellipse([0.37 * w, 0.37 * w, 0.63 * w, 0.63 * w], outline=c, width=lw)

    def _p_link(self, d, w, c, lw):
        self._p_share(d, w, c, lw)

    def _p_moon(self, d, w, c, lw):
        d.arc([0.18 * w, 0.16 * w, 0.84 * w, 0.82 * w], start=40, end=290, fill=c, width=lw)
        d.arc([0.34 * w, 0.12 * w, 0.88 * w, 0.66 * w], start=70, end=260, fill=c, width=lw)

    def _p_sun(self, d, w, c, lw):
        d.ellipse([0.30 * w, 0.30 * w, 0.70 * w, 0.70 * w], outline=c, width=lw)
        for pts in [
            [(0.50, 0.10), (0.50, 0.20)], [(0.50, 0.80), (0.50, 0.90)],
            [(0.10, 0.50), (0.20, 0.50)], [(0.80, 0.50), (0.90, 0.50)],
            [(0.22, 0.22), (0.29, 0.29)], [(0.71, 0.71), (0.78, 0.78)],
            [(0.78, 0.22), (0.71, 0.29)], [(0.29, 0.71), (0.22, 0.78)],
        ]:
            self._line(d, w, pts, c, lw)

    # -- Pastilles d'état ----------------------------------------------------
    def _disc(self, d, w, fill):
        d.ellipse([0.06 * w, 0.06 * w, 0.94 * w, 0.94 * w], fill=fill)

    def _p_status_done(self, d, w, c, lw):
        self._disc(d, w, C.SUCCESS)
        self._line(d, w, [(0.30, 0.52), (0.44, 0.66), (0.70, 0.36)], "#FFFFFF", lw)

    def _p_status_error(self, d, w, c, lw):
        self._disc(d, w, C.DANGER)
        self._line(d, w, [(0.50, 0.26), (0.50, 0.56)], "#FFFFFF", lw)
        d.ellipse([0.44 * w, 0.66 * w, 0.56 * w, 0.78 * w], fill="#FFFFFF")

    def _p_status_cancel(self, d, w, c, lw):
        self._disc(d, w, C.TEXT_4)
        self._line(d, w, [(0.30, 0.50), (0.70, 0.50)], "#FFFFFF", lw)

    def _p_status_queued(self, d, w, c, lw):
        d.ellipse([0.10 * w, 0.10 * w, 0.90 * w, 0.90 * w], outline=C.TEXT_4, width=lw)

    def _p_status_running(self, d, w, c, lw):
        d.ellipse([0.10 * w, 0.10 * w, 0.90 * w, 0.90 * w], outline=C.SEPARATOR, width=lw)
        d.arc([0.10 * w, 0.10 * w, 0.90 * w, 0.90 * w], start=-90, end=90, fill=C.ACCENT, width=lw)

    def _p_alert(self, d, w, c, lw):
        d.polygon(self._xy(w, [(0.50, 0.08), (0.94, 0.88), (0.06, 0.88)]), fill=c)
        self._line(d, w, [(0.50, 0.38), (0.50, 0.62)], "#FFFFFF", lw)
        d.ellipse([0.45 * w, 0.70 * w, 0.55 * w, 0.80 * w], fill="#FFFFFF")


# ═══════════════════════════════════════════════════════════════════════
#  File de tâches (téléchargements, imports, suppressions…)
# ═══════════════════════════════════════════════════════════════════════


class TaskCancelled(Exception):
    pass


class Task:
    def __init__(self, label: str, fn, on_done=None, success_toast: bool = True):
        self.id = uuid.uuid4().hex[:8]
        self.label = label
        self.fn = fn
        self.on_done = on_done
        self.success_toast = success_toast
        self.status = "queued"  # queued | running | done | error | cancelled
        self.detail = "En attente"
        self.progress: float | None = None
        self.cancel_event = threading.Event()

    @property
    def active(self) -> bool:
        return self.status in ("queued", "running")

    def check(self):
        if self.cancel_event.is_set():
            raise TaskCancelled()


class TaskManager:
    """Exécute les tâches sur un pool de threads ; l'UI est notifiée via `on_change`
    (appelé depuis les threads) et `post` (exécution différée dans le thread UI)."""

    def __init__(self, max_workers: int, on_change, post):
        self.executor = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="s3task")
        self.on_change = on_change
        self.post = post
        self.tasks: dict[str, Task] = {}
        self._lock = threading.Lock()

    def submit(self, task: Task) -> Task:
        with self._lock:
            self.tasks[task.id] = task
        self.on_change(task.id)
        self.executor.submit(self._run, task)
        return task

    def _run(self, task: Task):
        if task.cancel_event.is_set():
            task.status, task.detail = "cancelled", "Annulé"
            self.on_change(task.id)
            return
        task.status, task.detail = "running", "Démarrage…"
        self.on_change(task.id)

        def report(detail=None, progress=None):
            task.check()
            if detail is not None:
                task.detail = detail
            task.progress = progress
            self.on_change(task.id)

        try:
            result = task.fn(task, report)
            task.status, task.detail, task.progress = "done", result or "Terminé", 1.0
        except TaskCancelled:
            task.status, task.detail = "cancelled", "Annulé"
        except Exception as exc:
            if task.cancel_event.is_set():
                task.status, task.detail = "cancelled", "Annulé"
            else:
                traceback.print_exc()
                task.status, task.detail = "error", friendly_error(exc)
        self.on_change(task.id)
        self.post(self._finished, task)

    def _finished(self, task: Task):
        if task.on_done:
            try:
                task.on_done(task)
            except Exception:
                traceback.print_exc()

    def cancel(self, task_id: str):
        task = self.tasks.get(task_id)
        if task and task.active:
            task.cancel_event.set()
            if task.status == "queued":
                task.detail = "Annulation…"
            self.on_change(task_id)

    def clear_finished(self) -> list[str]:
        with self._lock:
            removed = [tid for tid, t in self.tasks.items() if not t.active]
            for tid in removed:
                del self.tasks[tid]
        return removed

    def active_count(self) -> int:
        return sum(1 for t in list(self.tasks.values()) if t.active)

    def shutdown(self):
        for t in list(self.tasks.values()):
            t.cancel_event.set()
        try:
            self.executor.shutdown(wait=False, cancel_futures=True)
        except TypeError:  # Python < 3.9
            self.executor.shutdown(wait=False)


class TransferProgress:
    """Callback boto3 : agrège les octets transférés et limite la fréquence d'affichage."""

    def __init__(self, task: Task, report, total: int, verb: str):
        self.task, self.report, self.total, self.verb = task, report, max(total, 0), verb
        self.done = 0
        self._last = 0.0
        self._lock = threading.Lock()

    def __call__(self, n: int):
        self.task.check()
        with self._lock:
            self.done += n
            now = time.monotonic()
            if now - self._last < 0.15 and self.done < self.total:
                return
            self._last = now
            done = self.done
        frac = done / self.total if self.total else None
        self.report(f"{self.verb} {format_size(done)} sur {format_size(self.total)}", frac)


# ═══════════════════════════════════════════════════════════════════════
#  Stockage des comptes
# ═══════════════════════════════════════════════════════════════════════


class ProfileStore:
    """Même format que le prototype (compatibilité ascendante)."""

    def __init__(self, path: str):
        self.path = path
        self.data = self._load()

    def _load(self) -> dict:
        if os.path.exists(self.path):
            try:
                with open(self.path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                if isinstance(data, dict) and isinstance(data.get("profiles"), dict):
                    data.setdefault("last_profile", None)
                    data.setdefault("ui", {})
                    return data
            except Exception:
                traceback.print_exc()
        return {"last_profile": None, "profiles": {}, "ui": {}}

    @property
    def profiles(self) -> dict:
        return self.data["profiles"]

    def save(self):
        """Écriture atomique, fichier lisible uniquement par l'utilisateur."""
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        tmp = self.path + ".tmp"
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(self.data, f, indent=2, ensure_ascii=False)
        os.replace(tmp, self.path)
        if not IS_WIN:
            os.chmod(self.path, 0o600)


# ═══════════════════════════════════════════════════════════════════════
#  Composants d'interface réutilisables
# ═══════════════════════════════════════════════════════════════════════


class Tooltip:
    def __init__(self, widget, text: str, delay: int = 600):
        self.widget, self.text, self.delay = widget, text, delay
        self.tip = None
        self.job = None
        widget.bind("<Enter>", self._schedule, add="+")
        widget.bind("<Leave>", self._hide, add="+")
        widget.bind("<ButtonPress>", self._hide, add="+")

    def _schedule(self, _=None):
        self._cancel()
        self.job = self.widget.after(self.delay, self._show)

    def _cancel(self):
        if self.job:
            try:
                self.widget.after_cancel(self.job)
            except Exception:
                pass
            self.job = None

    def _show(self):
        self.job = None
        if self.tip or not self.text or not self.widget.winfo_exists():
            return
        tw = tk.Toplevel(self.widget)
        tw.wm_overrideredirect(True)
        if IS_MAC:
            try:
                tw.tk.call("::tk::unsupported::MacWindowStyle", "style", tw._w, "help", "noActivates")
            except tk.TclError:
                pass
        tk.Label(tw, text=self.text, bg="#FFFFFF", fg=C.TEXT, font=(F.family, -11),
                 padx=8, pady=4, relief="solid", bd=1, highlightthickness=0).pack()
        tw.update_idletasks()
        x = self.widget.winfo_rootx() + self.widget.winfo_width() // 2 - tw.winfo_width() // 2
        y = self.widget.winfo_rooty() + self.widget.winfo_height() + 6
        tw.geometry(f"+{max(0, x)}+{y}")
        self.tip = tw

    def _hide(self, _=None):
        self._cancel()
        if self.tip:
            self.tip.destroy()
            self.tip = None


class IconButton(ctk.CTkButton):
    """Bouton icône seul. Tailles : 'tool' (barre d'outils) ou 'small'."""

    def __init__(self, master, icons: Icons, name: str, command, tooltip: str | None = None,
                 kind: str = "tool", color: str = C.TEXT_2, hover: str = C.HOVER):
        if kind == "tool":
            w, h, icon = S.TOOL_W, S.CONTROL, S.ICON
        else:
            w, h, icon = S.SMALL_CONTROL, S.SMALL_CONTROL, S.ICON_SM
        self._img_on = icons.ctk(name, icon, color)
        self._img_off = icons.ctk(name, icon, C.TEXT_4)
        super().__init__(master, text="", image=self._img_on, width=w, height=h,
                         fg_color="transparent", hover_color=hover, corner_radius=S.RADIUS,
                         border_spacing=0, command=command)
        self.tooltip = Tooltip(self, tooltip) if tooltip else None

    def set_enabled(self, enabled: bool):
        self.configure(state="normal" if enabled else "disabled",
                       image=self._img_on if enabled else self._img_off)


def pill(master, text: str, command, style: str = "secondary", width: int = 0, image=None):
    styles = {
        "primary": (C.ACCENT, C.ACCENT_HOVER, "#FFFFFF"),
        "secondary": (C.CONTROL, C.CONTROL_HOVER, C.TEXT),
        "danger": (C.DANGER, C.DANGER_HOVER, "#FFFFFF"),
        "danger_soft": (C.CONTROL, C.CONTROL_HOVER, C.DANGER),
        "link": ("transparent", C.HOVER, C.ACCENT),
    }
    fg, hover, txt = styles[style]
    return ctk.CTkButton(master, text=text, command=command, fg_color=fg, hover_color=hover,
                         text_color=txt, text_color_disabled=C.TEXT_4, font=F.body,
                         corner_radius=S.RADIUS, height=S.CONTROL, width=width or 60,
                         image=image, compound="left", border_spacing=6)


def separator(master, orient: str = "h", color: str = C.SEPARATOR):
    if orient == "h":
        return tk.Frame(master, height=1, bg=color, bd=0, highlightthickness=0)
    return tk.Frame(master, width=1, bg=color, bd=0, highlightthickness=0)


class Splitter(tk.Frame):
    """Séparateur vertical redimensionnable : trait de 1 px, zone de saisie plus large,
    curseur de redimensionnement, double-clic pour revenir à la taille par défaut.
    Sur macOS le panneau suit la souris en direct ; sous Windows/Linux, où le rafraîchissement
    de customtkinter laisse des traces, un repère bleu suit la souris et la taille est
    appliquée au relâchement."""

    CURSOR = "resizeleftright" if IS_MAC else "sb_h_double_arrow"

    def __init__(self, master, on_drag, on_reset, width_px: int, line: str = "center",
                 bg: str = C.WINDOW, live: bool | None = None, on_done=None):
        super().__init__(master, width=width_px, bg=bg, bd=0, highlightthickness=0)
        try:
            self.configure(cursor=self.CURSOR)
        except tk.TclError:
            self.configure(cursor="sb_h_double_arrow")
        self.on_drag, self.on_reset, self.on_done = on_drag, on_reset, on_done
        self.live = IS_MAC if live is None else live
        self._ghost = None
        self._pending = None
        self._job = None
        self.line = tk.Frame(self, width=1, bg=C.SEPARATOR, bd=0, highlightthickness=0,
                             cursor=self["cursor"])
        relx, anchor = {"left": (0.0, "nw"), "right": (1.0, "ne")}.get(line, (0.5, "n"))
        self.line.place(relx=relx, rely=0, relheight=1, anchor=anchor)
        for w in (self, self.line):
            w.bind("<ButtonPress-1>", self._press)
            w.bind("<B1-Motion>", self._motion)
            w.bind("<ButtonRelease-1>", self._release)
            w.bind("<Double-Button-1>", lambda e: self._reset())
            w.bind("<Enter>", lambda e: self.line.configure(bg=C.TEXT_4))
            w.bind("<Leave>", lambda e: self.line.configure(bg=C.SEPARATOR))

    def _press(self, event):
        if not self.live:
            top = self.winfo_toplevel()
            self._ghost = tk.Frame(top, width=2, bg=C.ACCENT, bd=0, highlightthickness=0)
            self._place_ghost(event.x_root)

    def _place_ghost(self, x_root):
        top = self.winfo_toplevel()
        self._ghost.place(x=x_root - top.winfo_rootx(), y=0, relheight=1)
        self._ghost.lift()

    def _motion(self, event):
        if self.live:
            self._pending = event.x_root
            if self._job is None:
                self._job = self.after(16, self._flush)
        elif self._ghost is not None:
            self._place_ghost(event.x_root)

    def _flush(self):
        self._job = None
        if self._pending is not None:
            x, self._pending = self._pending, None
            self.on_drag(x)

    def _release(self, event):
        if self._ghost is not None:
            self._ghost.destroy()
            self._ghost = None
            self.on_drag(event.x_root)
        elif self.live:
            self._pending = event.x_root
            self._flush()
        if self.on_done:
            self.on_done()

    def _reset(self):
        self.on_reset()
        if self.on_done:
            self.on_done()


class Sheet(ctk.CTkToplevel):
    """Boîte de dialogue modale sobre (confirmation, saisie, erreur)."""

    def __init__(self, master, icons: Icons, title: str, message: str = "", primary: str = "OK",
                 secondary: str | None = "Annuler", destructive: bool = False,
                 entry_value: str | None = None, entry_select_stem: bool = False, icon: str | None = None):
        super().__init__(master)
        self.result = None
        self._select_stem = entry_select_stem
        self.withdraw()
        self.title("")
        self.configure(fg_color=C.WINDOW)
        self.resizable(False, False)
        self.transient(master.winfo_toplevel())

        body = ctk.CTkFrame(self, fg_color="transparent")
        body.pack(padx=24, pady=(22, 20), fill="both", expand=True)
        if icon:
            color = C.DANGER if destructive else (C.WARNING if icon == "alert" else C.ACCENT)
            ctk.CTkLabel(body, text="", image=icons.ctk(icon, 40, color)).pack(anchor="w", pady=(0, 12))
        ctk.CTkLabel(body, text=title, font=F.title, text_color=C.TEXT, anchor="w",
                     justify="left", wraplength=360).pack(anchor="w", fill="x")
        if message:
            ctk.CTkLabel(body, text=message, font=F.body, text_color=C.TEXT_2, anchor="w",
                         justify="left", wraplength=360).pack(anchor="w", fill="x", pady=(6, 0))
        self.entry = None
        if entry_value is not None:
            self.entry = ctk.CTkEntry(body, width=360, height=S.CONTROL, font=F.body,
                                      corner_radius=S.RADIUS, border_width=1, border_color=C.SEPARATOR,
                                      fg_color=C.WINDOW, text_color=C.TEXT)
            self.entry.pack(fill="x", pady=(16, 0))
            self.entry.insert(0, entry_value)
        buttons = ctk.CTkFrame(body, fg_color="transparent")
        buttons.pack(fill="x", pady=(22, 0))
        pill(buttons, primary, self._ok, "danger" if destructive else "primary", width=96).pack(side="right")
        if secondary:
            pill(buttons, secondary, self._cancel, "secondary", width=96).pack(side="right", padx=(0, S.GAP))
        self.bind("<Return>", lambda e: self._ok())
        self.bind("<KP_Enter>", lambda e: self._ok())
        self.bind("<Escape>", lambda e: self._cancel())
        self.protocol("WM_DELETE_WINDOW", self._cancel)
        self.after(20, self._present)

    def _present(self):
        present_centered(self)
        if self.entry:
            self.entry.focus_force()
            text = self.entry.get()
            stem = os.path.splitext(text)[0]
            end = len(stem) if self._select_stem and stem else len(text)
            self.entry.select_range(0, end)
            self.entry.icursor(end)
        else:
            self.focus_force()

    def _ok(self):
        self.result = self.entry.get().strip() if self.entry else True
        self.destroy()

    def _cancel(self):
        self.result = None
        self.destroy()

    @classmethod
    def ask(cls, master, icons, **kwargs):
        sheet = cls(master, icons, **kwargs)
        master.wait_window(sheet)
        return sheet.result


def present_centered(win, grab: bool = True):
    win.update_idletasks()
    top = win.master.winfo_toplevel()
    x = top.winfo_rootx() + (top.winfo_width() - win.winfo_reqwidth()) // 2
    y = top.winfo_rooty() + max(40, (top.winfo_height() - win.winfo_reqheight()) // 3)
    win.geometry(f"+{max(0, x)}+{max(0, y)}")
    win.deiconify()
    win.lift()
    if grab:
        try:
            win.grab_set()
        except tk.TclError:
            pass


class AccountSheet(ctk.CTkToplevel):
    """Formulaire de compte : saisie manuelle ou import d'un .s3cfg, avec test de connexion."""

    FIELDS = (
        ("name", "Nom", "Mon stockage", False),
        ("endpoint", "Serveur", "https://s3.exemple.fr", False),
        ("access", "Clé d’accès", "", False),
        ("secret", "Clé secrète", "", True),
        ("region", "Région", "us-east-1 (facultatif)", False),
    )

    def __init__(self, app, title: str, primary: str, name: str = "", creds: dict | None = None,
                 verify: bool = False):
        super().__init__(app)
        self.app = app
        self.result = None
        self._force = False
        self._busy = False
        self.withdraw()
        self.title("")
        self.configure(fg_color=C.WINDOW)
        self.resizable(False, False)
        self.transient(app)

        body = ctk.CTkFrame(self, fg_color="transparent")
        body.pack(padx=28, pady=(24, 22), fill="both", expand=True)
        body.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(body, text=title, font=F.title, text_color=C.TEXT, anchor="w").grid(
            row=0, column=0, columnspan=2, sticky="w")
        ctk.CTkLabel(body, text="Saisissez les informations de connexion ou importez un fichier .s3cfg.",
                     font=F.body, text_color=C.TEXT_2, anchor="w", justify="left", wraplength=420).grid(
            row=1, column=0, columnspan=2, sticky="w", pady=(4, 14))

        imp = ctk.CTkFrame(body, fg_color=C.SURFACE, corner_radius=10)
        imp.grid(row=2, column=0, columnspan=2, sticky="ew", pady=(0, 18))
        imp.grid_columnconfigure(1, weight=1)
        pill(imp, "Importer un .s3cfg…", self._import, "secondary",
             image=app.icons.ctk("download", S.ICON_SM, C.TEXT)).grid(row=0, column=0, padx=12, pady=12)
        ctk.CTkLabel(imp, text="Fichier caché ? Dans la fenêtre de choix,\n"
                               + ("⌘⇧. affiche les fichiers cachés." if IS_MAC else "affichez les fichiers cachés."),
                     font=F.small, text_color=C.TEXT_3, anchor="w", justify="left").grid(
            row=0, column=1, sticky="w", padx=(0, 12))

        self.entries: dict[str, ctk.CTkEntry] = {}
        for i, (key, label, placeholder, secret) in enumerate(self.FIELDS):
            ctk.CTkLabel(body, text=label, font=F.body, text_color=C.TEXT_2, anchor="e", width=96).grid(
                row=3 + i, column=0, sticky="e", padx=(0, 12), pady=4)
            entry = ctk.CTkEntry(body, width=300, height=S.CONTROL, font=F.body, corner_radius=S.RADIUS,
                                 border_width=1, border_color=C.SEPARATOR, fg_color=C.WINDOW,
                                 text_color=C.TEXT, placeholder_text=placeholder,
                                 placeholder_text_color=C.TEXT_4, show="•" if secret else "")
            entry.grid(row=3 + i, column=1, sticky="ew", pady=4)
            entry.bind("<KeyRelease>", self._on_edit)
            self.entries[key] = entry

        self.tls = ctk.CTkCheckBox(body, text="Vérifier le certificat TLS du serveur", font=F.body,
                                   text_color=C.TEXT, checkbox_width=16, checkbox_height=16,
                                   corner_radius=4, border_width=1, border_color=C.TEXT_4,
                                   fg_color=C.ACCENT, hover_color=C.ACCENT_HOVER, command=self._on_edit)
        self.tls.grid(row=3 + len(self.FIELDS), column=1, sticky="w", pady=(8, 0))
        ctk.CTkLabel(body, text="À désactiver seulement pour un serveur interne à certificat auto-signé.",
                     font=F.small, text_color=C.TEXT_3, anchor="w").grid(
            row=4 + len(self.FIELDS), column=1, sticky="w", pady=(2, 0))

        self.status = ctk.CTkLabel(body, text="", font=F.small, text_color=C.TEXT_3, anchor="w",
                                   justify="left", wraplength=420)
        self.status.grid(row=5 + len(self.FIELDS), column=0, columnspan=2, sticky="ew", pady=(14, 0))

        buttons = ctk.CTkFrame(body, fg_color="transparent")
        buttons.grid(row=6 + len(self.FIELDS), column=0, columnspan=2, sticky="ew", pady=(16, 0))
        self.primary_label = primary
        self.btn_primary = pill(buttons, primary, self._submit, "primary", width=150)
        self.btn_primary.pack(side="right")
        pill(buttons, "Annuler", self._cancel, "secondary", width=96).pack(side="right", padx=(0, S.GAP))

        if creds:
            self._fill(name, creds)
        elif name:
            self.entries["name"].insert(0, name)
        if verify:
            self.tls.select()

        self.bind("<Return>", lambda e: self._submit())
        self.bind("<Escape>", lambda e: self._cancel())
        self.protocol("WM_DELETE_WINDOW", self._cancel)
        self.after(20, self._present)

    def _present(self):
        present_centered(self)
        first_empty = next((e for e in self.entries.values() if not e.get()), self.entries["name"])
        first_empty.focus_force()

    def _set(self, key, value):
        entry = self.entries[key]
        entry.delete(0, "end")
        if value:
            entry.insert(0, value)

    def _fill(self, name, creds):
        self._set("name", name)
        self._set("endpoint", creds.get("endpoint_url", ""))
        self._set("access", creds.get("aws_access_key_id", ""))
        self._set("secret", creds.get("aws_secret_access_key", ""))
        region = creds.get("region_name", "")
        self._set("region", "" if region == "us-east-1" else region)

    def _say(self, text, kind="info"):
        color = {"info": C.TEXT_3, "error": C.DANGER, "ok": "#248A3D"}[kind]
        self.status.configure(text=text, text_color=color)

    def _on_edit(self, *_):
        if self._force:
            self._force = False
            self.btn_primary.configure(text=self.primary_label)

    def _import(self):
        path = filedialog.askopenfilename(parent=self, title="Choisir un fichier .s3cfg",
                                          initialdir=os.path.expanduser("~"))
        if not path:
            return
        try:
            with open(path, "r", encoding="utf-8", errors="replace") as f:
                creds = parse_s3cfg_content(f.read())
        except Exception as exc:
            self._say(f"Fichier non reconnu : {exc}", "error")
            return
        name = self.entries["name"].get().strip()
        if not name:
            base = os.path.splitext(os.path.basename(path))[0].lstrip(".")
            name = base if base and base != "s3cfg" else re.sub(r"^https?://", "", creds["endpoint_url"])
        self._fill(name, creds)
        self._on_edit()
        self._say(f"Informations importées depuis {os.path.basename(path)}.", "ok")

    def _collect(self):
        v = {k: e.get().strip() for k, e in self.entries.items()}
        if not v["endpoint"]:
            raise ValueError("Indiquez l’adresse du serveur.")
        if not v["access"] or not v["secret"]:
            raise ValueError("Indiquez la clé d’accès et la clé secrète.")
        endpoint = v["endpoint"] if re.match(r"^https?://", v["endpoint"], re.I) else "https://" + v["endpoint"]
        creds = {"aws_access_key_id": v["access"], "aws_secret_access_key": v["secret"],
                 "endpoint_url": endpoint.rstrip("/"), "region_name": v["region"] or "us-east-1"}
        name = v["name"] or re.sub(r"^https?://", "", creds["endpoint_url"])
        return name, creds, bool(self.tls.get())

    def _submit(self):
        if self._busy:
            return
        try:
            name, creds, verify = self._collect()
        except ValueError as exc:
            self._say(str(exc), "error")
            return
        if self._force:
            self.result = (name, creds, verify)
            self.destroy()
            return
        self._busy = True
        self.btn_primary.configure(text="Connexion…", state="disabled")
        self._say("Test de la connexion au serveur…")

        def worker():
            try:
                n = len(create_s3_client(creds, verify).list_buckets().get("Buckets", []))
                self.app.post(self._tested, True, f"Connexion réussie · {plural(n, 'bucket')}", (name, creds, verify))
            except Exception as exc:
                self.app.post(self._tested, False, friendly_error(exc), None)

        threading.Thread(target=worker, daemon=True).start()

    def _tested(self, ok, message, result):
        if not self.winfo_exists():
            return
        self._busy = False
        if ok:
            self.result = result
            self.destroy()
            return
        self._say(f"Connexion impossible : {message}", "error")
        self._force = True
        self.btn_primary.configure(text="Enregistrer quand même", state="normal")

    def _cancel(self):
        self.result = None
        self.destroy()


class Toast:
    """Notification discrète en bas de la fenêtre."""

    def __init__(self, root):
        self.root = root
        self.frame = None
        self.job = None

    def show(self, text: str, kind: str = "info", duration: int = 2800):
        self.hide()
        dot = {"info": None, "success": C.SUCCESS, "error": C.DANGER}.get(kind)
        frame = ctk.CTkFrame(self.root, fg_color=C.TOAST, corner_radius=10)
        if dot:
            ctk.CTkFrame(frame, width=8, height=8, corner_radius=4, fg_color=dot).pack(side="left", padx=(14, 0))
        ctk.CTkLabel(frame, text=ellipsize(text, 110), font=F.body, text_color="#FFFFFF").pack(
            side="left", padx=(10 if dot else 16, 16), pady=8)
        frame.place(relx=0.5, rely=1.0, y=-48, anchor="s")
        frame.lift()
        self.frame = frame
        self.job = self.root.after(duration, self.hide)

    def hide(self):
        if self.job:
            try:
                self.root.after_cancel(self.job)
            except Exception:
                pass
            self.job = None
        if self.frame:
            self.frame.destroy()
            self.frame = None


class PreviewView:
    """Zone d'aperçu réutilisable (inspecteur et Coup d'œil). L'image est recalculée
    à chaque redimensionnement pour toujours occuper toute la place disponible."""

    def __init__(self, app, box, icon_size: int = 72, upscale: bool = False):
        self.app, self.box = app, box
        self.icon_size = icon_size
        self.upscale = upscale
        self.img = None
        self.label = None
        self._ref = None
        self._job = None
        box.bind("<Configure>", self._on_resize, add="+")

    def alive(self) -> bool:
        try:
            return bool(self.box.winfo_exists())
        except tk.TclError:
            return False

    def clear(self):
        for w in self.box.winfo_children():
            w.destroy()
        self.img = self.label = self._ref = None

    def icon(self, name: str, caption: str | None = None):
        self.clear()
        holder = ctk.CTkFrame(self.box, fg_color="transparent")
        holder.place(relx=0.5, rely=0.5, anchor="center")
        ctk.CTkLabel(holder, text="", image=self.app.icons.ctk(name, self.icon_size)).pack()
        if caption:
            ctk.CTkLabel(holder, text=caption, font=F.small, text_color=C.TEXT_3, justify="center",
                         wraplength=260).pack(pady=(10, 0))

    def loading(self, name: str):
        self.icon(name)
        bar = ctk.CTkProgressBar(self.box, mode="indeterminate", width=80, height=3,
                                 progress_color=C.ACCENT, fg_color=C.SEPARATOR)
        bar.place(relx=0.5, rely=1.0, y=-18, anchor="s")
        bar.start()

    def image(self, img):
        self.clear()
        self.img = img
        self.label = ctk.CTkLabel(self.box, text="")
        self.label.place(relx=0.5, rely=0.5, anchor="center")
        self._fit()

    def text(self, text: str, truncated: bool):
        self.clear()
        tb = ctk.CTkTextbox(self.box, font=F.code, fg_color=C.SURFACE, text_color=C.TEXT, wrap="none",
                            border_width=0, corner_radius=0, scrollbar_button_color=C.SCROLL,
                            scrollbar_button_hover_color=C.SCROLL_HOVER)
        tb.pack(fill="both", expand=True, padx=8, pady=(8, 0 if truncated else 8))
        tb.insert("1.0", text)
        tb.configure(state="disabled")
        try:
            tb.xview_moveto(0)
            tb.yview_moveto(0)
        except Exception:
            pass
        if truncated:
            ctk.CTkLabel(self.box, text=f"Aperçu limité aux {PREVIEW_TEXT_BYTES // 1024} premiers Ko",
                         font=F.small, text_color=C.TEXT_3).pack(pady=4)

    def _on_resize(self, _event=None):
        if self.img is None:
            return
        if self._job:
            self.box.after_cancel(self._job)
        self._job = self.box.after(60, self._fit)

    def _fit(self):
        self._job = None
        if self.img is None or not self.alive() or not self.label:
            return
        s = self.app._ui_scale()
        avail_w = self.box.winfo_width() / s - 24
        avail_h = self.box.winfo_height() / s - 24
        if avail_w < 40 or avail_h < 40:
            self.box.after(80, self._fit)
            return
        limit = 4.0 if self.upscale else 1.0
        ratio = min(avail_w / self.img.width, avail_h / self.img.height, limit)
        size = (max(1, int(self.img.width * ratio)), max(1, int(self.img.height * ratio)))
        hi = self.img.copy()
        hi.thumbnail((size[0] * 2, size[1] * 2), Image.LANCZOS)
        self._ref = ctk.CTkImage(light_image=hi, dark_image=hi, size=size)
        self.label.configure(image=self._ref)


class QuickLook(ctk.CTkToplevel):
    """« Coup d'œil » façon Finder : grand aperçu, barre d'espace pour ouvrir/fermer."""

    def __init__(self, app):
        super().__init__(app)
        self.app = app
        self.title("Coup d’œil")
        self.configure(fg_color=C.WINDOW)
        self.transient(app)
        self.minsize(420, 320)
        # Les tailles passées à geometry() sont en unités logiques (CTk les multiplie par le
        # zoom d'affichage) ; les positions restent en pixels physiques.
        s = app._ui_scale()
        aw, ah = app.winfo_width(), app.winfo_height()
        w_px = min(max(int(aw * 0.75), int(560 * s)), app.winfo_screenwidth() - 40)
        h_px = min(max(int(ah * 0.8), int(420 * s)), app.winfo_screenheight() - 80)
        x = app.winfo_rootx() + (aw - w_px) // 2
        y = app.winfo_rooty() + (ah - h_px) // 2
        self.geometry(f"{int(w_px / s)}x{int(h_px / s)}+{max(0, x)}+{max(0, y)}")
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(2, weight=1)

        bar = ctk.CTkFrame(self, fg_color=C.WINDOW, corner_radius=0)
        bar.grid(row=0, column=0, sticky="ew")
        bar.grid_columnconfigure(0, weight=1)
        self.title_lbl = ctk.CTkLabel(bar, text="", font=F.body_bold, text_color=C.TEXT, anchor="w")
        self.title_lbl.grid(row=0, column=0, sticky="ew", padx=(S.PAD, S.GAP), pady=(10, 0))
        self.sub_lbl = ctk.CTkLabel(bar, text="", font=F.small, text_color=C.TEXT_3, anchor="w")
        self.sub_lbl.grid(row=1, column=0, sticky="ew", padx=(S.PAD, S.GAP), pady=(0, 10))
        self.btn_open = pill(bar, "Ouvrir", self._open, "secondary")
        self.btn_open.grid(row=0, column=1, rowspan=2, padx=(0, S.GAP))
        IconButton(bar, app.icons, "xmark", self.close, "Fermer (Espace)").grid(
            row=0, column=2, rowspan=2, padx=(0, 12))
        separator(self).grid(row=1, column=0, sticky="ew")
        box = ctk.CTkFrame(self, fg_color=C.SURFACE, corner_radius=0)
        box.grid(row=2, column=0, sticky="nsew")
        self.view = PreviewView(app, box, icon_size=128, upscale=True)
        self.item = None

        for seq in ("<space>", "<Escape>"):
            self.bind(seq, lambda e: self.close())
        self.bind("<Up>", lambda e: app._step_selection(-1))
        self.bind("<Down>", lambda e: app._step_selection(1))
        self.bind("<Return>", lambda e: self._open())
        self.protocol("WM_DELETE_WINDOW", self.close)
        self.after(30, self.focus_force)

    def show(self, it: dict | None):
        self.item = it
        if it is None:
            self.title_lbl.configure(text="Aucune sélection")
            self.sub_lbl.configure(text="")
            self.view.clear()
            return
        self.title_lbl.configure(text=ellipsize(it["name"], 90))
        if it["type"] == "folder":
            self.sub_lbl.configure(text="Dossier")
            self.view.icon("folder")
            return
        self.sub_lbl.configure(text=f"{it['kind']} · {format_size(it['size'])} · {format_date(it['modified'])}")
        self.app._load_preview(it, self.view)

    def _open(self):
        if self.item:
            self.app.open_item(self.item)

    def close(self):
        self.app.quicklook = None
        self.destroy()
        try:
            self.app.tree.focus_set()
        except tk.TclError:
            pass


# ═══════════════════════════════════════════════════════════════════════
#  Application
# ═══════════════════════════════════════════════════════════════════════

_BASES = (ctk.CTk, TkinterDnD.DnDWrapper) if HAS_DND else (ctk.CTk,)


class S3ExplorerApp(*_BASES):
    COLUMNS = ("modified", "size", "kind")

    def __init__(self):
        super().__init__()
        self.dnd_ready = False
        if HAS_DND:
            try:
                self.TkdndVersion = TkinterDnD._require(self)
                self.dnd_ready = True
            except Exception:
                pass

        self.store = ProfileStore(PROFILES_FILE)
        ui = self.store.data.get("ui", {})
        default_theme = "dark" if darkdetect.isDark() else "light"
        C.apply(ui.get("theme", default_theme))

        init_fonts(self)
        self.icons = Icons()

        self.title(APP_NAME)
        self.configure(fg_color=C.WINDOW)
        self._set_window_icon()
        self.minsize(*S.WINDOW_MIN)
        self._restore_geometry(ui)

        # --- État -----------------------------------------------------------
        self.profile_name: str | None = None
        self.creds: dict | None = None
        self.client = None
        self.buckets: list[str] = []
        self.bucket: str | None = None
        self.prefix = ""
        self.history: list[tuple[str, str]] = []
        self.hist_i = -1
        self.scroll_memory: dict = {}
        self.items: list[dict] = []
        self.item_by_iid: dict[str, dict] = {}
        self.sort_col, self.sort_desc = "name", False
        self.search_query = ""
        self.inspector_pref = bool(ui.get("inspector", True))   # souhait de l'utilisateur
        self.sidebar_pref = bool(ui.get("sidebar", True))
        self.inspector_visible = False                          # état réel (selon la place)
        self.sidebar_mode = "docked"                            # docked | hidden | overlay
        self._layout_job = None
        self._cols = None
        self._crumb_max = 4
        self._connecting = None
        self._sb_visible = False
        self.sidebar_w = int(min(S.SIDEBAR_MAX, max(S.SIDEBAR_MIN, ui.get("sidebar_w", S.SIDEBAR_W))))
        self.inspector_w = int(max(S.INSPECTOR_MIN, ui.get("inspector_w", S.INSPECTOR_W)))
        self.activity_visible = False
        self.quicklook: QuickLook | None = None
        self._list_token = 0
        self._preview_token = 0
        self._bucket_token = 0
        self._insp_job = None
        self._search_job = None
        self._typeahead = ("", 0.0)
        self._wrap_labels: list = []
        self._preview_cache: dict = {}
        self._cache_lock = threading.Lock()
        self._temp_root = tempfile.mkdtemp(prefix="s3explorer-")
        self._closing = False
        self._loading = False

        # --- File UI thread-safe ---------------------------------------------
        self._ui_queue: queue.Queue = queue.Queue()
        self._dirty_tasks: set[str] = set()
        self._dirty_lock = threading.Lock()
        self.tasks = TaskManager(MAX_WORKERS, self._mark_task_dirty, self.post)
        self.task_rows: dict[str, dict] = {}

        self.toast = Toast(self)
        self.menu = self._make_menu()

        self._build_ui()
        self._bind_shortcuts()
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        if IS_MAC:
            try:
                self.createcommand("tk::mac::Quit", self._on_close)
            except Exception:
                pass

        self.bind_all("<Button-1>", self._maybe_close_sidebar_overlay, add="+")
        self.bind("<Escape>", lambda e: self._set_sidebar_mode("hidden") if self.sidebar_mode == "overlay" else None,
                  add="+")
        self.after(40, self._drain_ui_queue)
        self.after(60, self._init_profiles)
        self.after(120, self._apply_layout)

    # ─────────────────────────────────────────────────────────────────────
    #  Infrastructure
    # ─────────────────────────────────────────────────────────────────────

    def post(self, fn, *args):
        """Planifie un appel dans le thread de l'interface (appelable depuis tout thread)."""
        self._ui_queue.put((fn, args))

    def _mark_task_dirty(self, task_id: str):
        with self._dirty_lock:
            self._dirty_tasks.add(task_id)

    def _drain_ui_queue(self):
        if self._closing:
            return
        for _ in range(300):
            try:
                fn, args = self._ui_queue.get_nowait()
            except queue.Empty:
                break
            try:
                fn(*args)
            except Exception:
                traceback.print_exc()
        with self._dirty_lock:
            dirty, self._dirty_tasks = self._dirty_tasks, set()
        for tid in dirty:
            self._render_task(tid)
        if dirty:
            self._update_activity_button()
        self.after(40, self._drain_ui_queue)

    def _ui_scale(self) -> float:
        try:
            return float(ctk.ScalingTracker.get_window_scaling(self))
        except Exception:
            return 1.0

    def _px(self, v: float) -> int:
        return int(round(v * self._ui_scale()))

    def _set_window_icon(self):
        """Icône de fenêtre / barre des tâches (sur macOS, le .app utilise app.icns)."""
        try:
            if IS_WIN:
                ico = resource_path("assets", "app.ico")
                if os.path.exists(ico):
                    self.iconbitmap(ico)  # empêche aussi customtkinter d'imposer son icône
            else:
                png = resource_path("assets", "app.png")
                if os.path.exists(png):
                    img = Image.open(png).resize((256, 256), Image.LANCZOS)
                    self._window_icon = ImageTk.PhotoImage(img)
                    self.iconphoto(True, self._window_icon)
        except Exception:
            traceback.print_exc()

    def _restore_geometry(self, ui: dict):
        """Taille de départ adaptée à l'écran. Les tailles sont logiques (CTk applique le zoom
        Windows), les positions physiques. Une position enregistrée sur un écran qui n'est
        plus branché est ignorée : la fenêtre est recentrée."""
        s = self._ui_scale()
        screen_w, screen_h = self.winfo_screenwidth(), self.winfo_screenheight()
        max_w = max(S.WINDOW_MIN[0], int(screen_w * 0.94 / s))
        max_h = max(S.WINDOW_MIN[1], int((screen_h - 60) * 0.94 / s))
        w, h = min(1320, max_w), min(840, max_h)
        x = y = None
        m = re.match(r"^(\d+)x(\d+)\+(-?\d+)\+(-?\d+)$", str(ui.get("geometry") or ""))
        if m:
            w, h = min(int(m.group(1)), max_w), min(int(m.group(2)), max_h)
            gx, gy = int(m.group(3)), int(m.group(4))
            vx, vy = self.winfo_vrootx(), self.winfo_vrooty()
            vw = max(self.winfo_vrootwidth(), screen_w)
            vh = max(self.winfo_vrootheight(), screen_h)
            if vx - 50 <= gx <= vx + vw - 200 and vy <= gy <= vy + vh - 120:
                x, y = gx, gy
        w, h = max(w, S.WINDOW_MIN[0]), max(h, S.WINDOW_MIN[1])
        if x is None:
            x = max(0, (screen_w - int(w * s)) // 2)
            y = max(0, (screen_h - int(h * s)) // 3)
        self.geometry(f"{w}x{h}+{x}+{y}")
        if IS_WIN and ui.get("zoomed"):
            self.after(80, lambda: self.state("zoomed"))

    def _set_scaling(self, new_widget_scaling, new_window_scaling):
        """Appelé par customtkinter quand la fenêtre change d'écran / de zoom (Windows)."""
        parent = getattr(super(), "_set_scaling", None)
        if parent:
            parent(new_widget_scaling, new_window_scaling)
        if hasattr(self, "tree"):
            self.after(120, self._on_dpi_change)

    def _on_dpi_change(self):
        """Les éléments hors customtkinter (liste, icônes, séparateurs) ne suivent pas le zoom
        tout seuls : on les recalcule."""
        self._style_tree()
        self._size_columns()
        for split in (self.sidebar_split, self.insp_split):
            split.configure(width=self._px(S.SPLIT))
        self.list_wrap.grid_columnconfigure(1, minsize=self._px(14))
        self._render_items(select_keys=[it["key"] for it in self.selected_items()],
                           scroll=self.tree.yview()[0])
        self._schedule_layout()

    def _schedule_layout(self, _event=None):
        if self._layout_job:
            self.after_cancel(self._layout_job)
        self._layout_job = self.after(30, self._apply_layout)

    def _apply_layout(self):
        """Mise en page adaptative : barre latérale, aperçu, colonnes, recherche et fil d'Ariane
        s'ajustent à la largeur réellement disponible."""
        self._layout_job = None
        if not hasattr(self, "activity_panel") or self._closing:
            return
        s = self._ui_scale()
        W = self.winfo_width() / s
        H = self.winfo_height() / s
        if W < 100:
            return
        # 1. Barre latérale : ancrée si la fenêtre est assez large, sinon ouvrable en surimpression
        if self.sidebar_pref and W >= S.DOCK_SIDEBAR_AT:
            self._set_sidebar_mode("docked")
        elif self.sidebar_mode != "overlay":
            self._set_sidebar_mode("hidden")
        side = self.sidebar_w + S.SPLIT if self.sidebar_mode == "docked" else 0
        avail = W - side
        # 2. Aperçu : affiché seulement s'il reste assez de place pour la liste
        room = avail - S.LIST_MIN - S.SPLIT
        show_insp = self.inspector_pref and room >= S.INSPECTOR_MIN
        insp_w = 0
        if show_insp:
            insp_w = int(min(self.inspector_w, room))
            if int(float(self.inspector.cget("width"))) != insp_w:
                self.inspector.configure(width=insp_w)
        self._set_inspector_shown(show_insp)
        list_w = avail - (insp_w + S.SPLIT if show_insp else 0)
        # 3. Colonnes de la liste
        if list_w >= 620:
            cols = ("modified", "size", "kind")
        elif list_w >= 500:
            cols = ("modified", "size")
        elif list_w >= 400:
            cols = ("size",)
        else:
            cols = ()
        if cols != self._cols:
            self._cols = cols
            self.tree.configure(displaycolumns=cols)
        # 4. Barre d'outils
        search_w = 220 if W >= 1100 else 170 if W >= 860 else 130
        if int(float(self.search_box.cget("width"))) != search_w:
            self.search_box.configure(width=search_w)
        crumbs = 4 if list_w + insp_w >= 900 else 3 if list_w + insp_w >= 620 else 2
        if crumbs != self._crumb_max:
            self._crumb_max = crumbs
            self._render_breadcrumb()
        # 5. Panneau d'activité moins haut sur les petits écrans
        act_h = 130 if H < 640 else 180
        if int(float(self.activity_panel.cget("height"))) != act_h:
            self.activity_panel.configure(height=act_h)

    def _set_inspector_shown(self, show: bool):
        if show == self.inspector_visible:
            return
        self.inspector_visible = show
        if show:
            self.insp_split.grid(row=0, column=1, sticky="ns")
            self.inspector.grid(row=0, column=2, sticky="nsew")
            self._render_inspector()
        else:
            self.insp_split.grid_remove()
            self.inspector.grid_remove()
            self._clear_inspector()

    def _set_sidebar_mode(self, mode: str):
        if mode == self.sidebar_mode:
            return
        self.sidebar_mode = mode
        self.sidebar.place_forget()
        self.sidebar.grid_remove()
        self.sidebar_split.grid_remove()
        self.sidebar_border.place_forget()
        if mode == "docked":
            self.sidebar.grid()
            self.sidebar_split.grid()
        elif mode == "overlay":
            self.sidebar.place(x=0, y=0, relheight=1.0)
            self.sidebar_border.place(relx=1.0, rely=0, relheight=1.0, anchor="ne")
            self.sidebar.lift()

    def toggle_sidebar(self):
        if self.sidebar_mode == "docked":
            self.sidebar_pref = False
            self._set_sidebar_mode("hidden")
        elif self.sidebar_mode == "overlay":
            self._set_sidebar_mode("hidden")
        elif self.winfo_width() / self._ui_scale() >= S.DOCK_SIDEBAR_AT:
            self.sidebar_pref = True
            self._set_sidebar_mode("docked")
        else:
            self._set_sidebar_mode("overlay")
        self._schedule_layout()

    def _maybe_close_sidebar_overlay(self, event):
        if self.sidebar_mode != "overlay":
            return
        widget = str(event.widget)
        if widget.startswith(str(self.sidebar)) or widget.startswith(str(self.btn_sidebar)):
            return
        self._set_sidebar_mode("hidden")

    def _close_sidebar_overlay(self):
        if self.sidebar_mode == "overlay":
            self._set_sidebar_mode("hidden")

    def _sidebar_chars(self) -> int:
        return max(10, int((self.sidebar_w - 64) / 7.0))

    def _make_menu(self) -> tk.Menu:
        if IS_MAC:
            return tk.Menu(self, tearoff=0)
        return tk.Menu(self, tearoff=0, bg=C.WINDOW, fg=C.TEXT, activebackground=C.ACCENT,
                       activeforeground="#FFFFFF", disabledforeground=C.TEXT_4, bd=1,
                       relief="flat", font=(F.family, -S.BODY))

    def _fill_menu(self, entries):
        self.menu.delete(0, "end")
        for entry in entries:
            if entry is None:
                self.menu.add_separator()
                continue
            label, command, *rest = entry
            kwargs = {"label": label, "command": command}
            if rest and rest[0]:
                kwargs["accelerator"] = rest[0]
            if command is None:
                kwargs["state"] = "disabled"
            self.menu.add_command(**kwargs)

    def _popup(self, event, entries):
        self._fill_menu(entries)
        try:
            self.menu.tk_popup(event.x_root, event.y_root)
        finally:
            self.menu.grab_release()

    def _popup_under(self, widget, entries):
        self._fill_menu(entries)
        try:
            self.menu.tk_popup(widget.winfo_rootx(), widget.winfo_rooty() + widget.winfo_height() + 2)
        finally:
            self.menu.grab_release()

    def _bind_right_click(self, widget, callback):
        for seq in RIGHT_CLICK:
            try:
                widget.bind(seq, callback, add="+")
            except TypeError:
                widget.bind(seq, callback)

    def _copy(self, text: str, toast: str = "Copié dans le presse-papiers"):
        self.clipboard_clear()
        self.clipboard_append(text)
        self.toast.show(toast)

    def _wrap(self, label, margin: int):
        """Enregistre un libellé dont la largeur de retour à la ligne suit celle de l'inspecteur."""
        self._wrap_labels.append((label, margin))
        return label

    # ─────────────────────────────────────────────────────────────────────
    #  Construction de l'interface
    # ─────────────────────────────────────────────────────────────────────

    def _build_ui(self):
        self.grid_columnconfigure(2, weight=1)
        self.grid_rowconfigure(0, weight=1)
        self._build_sidebar()
        self.sidebar_split = Splitter(self, self._drag_sidebar, self._reset_sidebar, self._px(S.SPLIT),
                                      line="left", on_done=self._sidebar_resized)
        self.sidebar_split.grid(row=0, column=1, sticky="ns")
        main = ctk.CTkFrame(self, fg_color=C.WINDOW, corner_radius=0)
        main.grid(row=0, column=2, sticky="nsew")
        main.grid_columnconfigure(0, weight=1)
        main.grid_rowconfigure(2, weight=1)
        self.main = main
        self._build_toolbar(main)
        separator(main).grid(row=1, column=0, sticky="ew")
        self._build_content(main)
        self._build_activity(main)
        self._build_statusbar(main)
        self._update_toolbar_state()

    # --- Redimensionnement des panneaux ---------------------------------------
    def _drag_sidebar(self, x_root: int):
        w = (x_root - self.sidebar.winfo_rootx()) / self._ui_scale()
        self.sidebar_w = int(min(S.SIDEBAR_MAX, max(S.SIDEBAR_MIN, w)))
        self.sidebar.configure(width=self.sidebar_w)

    def _reset_sidebar(self):
        self.sidebar_w = S.SIDEBAR_W
        self.sidebar.configure(width=self.sidebar_w)

    def _sidebar_resized(self):
        self._render_accounts()
        self._render_buckets()
        self._schedule_layout()

    def _inspector_max(self) -> int:
        width = self.content.winfo_width() / self._ui_scale()
        return int(max(S.INSPECTOR_MIN, width - S.LIST_MIN - S.SPLIT))

    def _drag_inspector(self, x_root: int):
        right = self.inspector.winfo_rootx() + self.inspector.winfo_width()
        w = (right - x_root) / self._ui_scale()
        self.inspector_w = int(max(S.INSPECTOR_MIN, min(w, self._inspector_max())))
        self.inspector.configure(width=self.inspector_w)

    def _reset_inspector(self):
        self.inspector_w = min(S.INSPECTOR_W, self._inspector_max())
        self.inspector.configure(width=self.inspector_w)

    def _on_content_resize(self, _event=None):
        self._schedule_layout()

    def _on_inspector_resize(self, event):
        width = event.width / self._ui_scale()
        for label, margin in list(self._wrap_labels):
            try:
                if label.winfo_exists():
                    label.configure(wraplength=max(80, int(width - margin)))
            except tk.TclError:
                pass

    # --- Barre latérale ------------------------------------------------------
    def _build_sidebar(self):
        sb = ctk.CTkFrame(self, fg_color=C.SIDEBAR, corner_radius=0, width=self.sidebar_w)
        sb.grid(row=0, column=0, sticky="nsew")
        sb.grid_propagate(False)
        sb.grid_columnconfigure(0, weight=1)
        sb.grid_rowconfigure(4, weight=1)
        self.sidebar = sb
        self.sidebar_border = tk.Frame(sb, width=1, bg=C.SEPARATOR, bd=0, highlightthickness=0)

        def section(row, text, pady):
            head = ctk.CTkFrame(sb, fg_color="transparent", height=S.SMALL_CONTROL)
            head.grid(row=row, column=0, sticky="ew", padx=(S.PAD, 10), pady=pady)
            head.grid_columnconfigure(0, weight=1)
            ctk.CTkLabel(head, text=text, font=F.small_bold, text_color=C.TEXT_3, anchor="w",
                         height=S.SMALL_CONTROL).grid(row=0, column=0, sticky="w")
            return head

        head = section(0, "Comptes", (14, 2))
        IconButton(head, self.icons, "plus", self.add_profile, "Ajouter un compte", kind="small",
                   color=C.TEXT_3, hover=C.SIDEBAR_HOVER).grid(row=0, column=1)
        self.accounts_frame = ctk.CTkFrame(sb, fg_color="transparent")
        self.accounts_frame.grid(row=1, column=0, sticky="ew", padx=S.GAP)

        head2 = section(3, "Buckets", (16, 2))
        self.bucket_count_lbl = ctk.CTkLabel(head2, text="", font=F.small, text_color=C.TEXT_3,
                                             height=S.SMALL_CONTROL)
        self.bucket_count_lbl.grid(row=0, column=1, padx=(0, 6))

        self.buckets_frame = ctk.CTkScrollableFrame(
            sb, fg_color=C.SIDEBAR, corner_radius=0, scrollbar_button_color=C.SIDEBAR,
            scrollbar_button_hover_color=C.SCROLL)
        self.buckets_frame.grid(row=4, column=0, sticky="nsew", padx=(2, 0))
        self.bucket_buttons: dict[str, ctk.CTkButton] = {}

        status = ctk.CTkFrame(sb, fg_color="transparent")
        status.grid(row=5, column=0, sticky="ew", padx=S.PAD, pady=(S.GAP, 12))
        status.grid_columnconfigure(1, weight=1)
        self.conn_dot = ctk.CTkFrame(status, width=8, height=8, corner_radius=4, fg_color=C.TEXT_4)
        self.conn_dot.grid(row=0, column=0, padx=(0, S.GAP))
        self.conn_lbl = ctk.CTkLabel(status, text="Non connecté", font=F.small, text_color=C.TEXT_3,
                                     anchor="w", justify="left")
        self.conn_lbl.grid(row=0, column=1, sticky="ew")

    def _sidebar_item(self, master, text, icon, command, selected=False):
        chars = self._sidebar_chars()
        btn = ctk.CTkButton(
            master, text=ellipsize(text, chars), image=self.icons.ctk(icon, S.ICON, C.ACCENT), compound="left",
            anchor="w", font=F.body, text_color=C.TEXT, height=S.CONTROL, corner_radius=S.RADIUS,
            fg_color=C.SIDEBAR_SELECTED if selected else "transparent",
            hover_color=C.SIDEBAR_SELECTED if selected else C.SIDEBAR_HOVER,
            border_spacing=6, command=command)
        if len(text) > chars:
            Tooltip(btn, text, delay=700)
        return btn

    def _render_accounts(self):
        for w in self.accounts_frame.winfo_children():
            w.destroy()
        names = list(self.store.profiles.keys())
        if not names:
            pill(self.accounts_frame, "Ajouter un compte…", self.add_profile, "link").pack(anchor="w")
            return
        for name in names:
            btn = self._sidebar_item(self.accounts_frame, name, "drive",
                                     lambda n=name: self.activate_profile(n),
                                     selected=(name == self.profile_name))
            btn.pack(fill="x", pady=1)
            self._bind_right_click(btn, lambda e, n=name: self._account_menu(e, n))

    def _render_buckets(self):
        for w in self.buckets_frame.winfo_children():
            w.destroy()
        self.bucket_buttons.clear()
        self.bucket_count_lbl.configure(text=str(len(self.buckets)) if self.buckets else "")
        for name in self.buckets:
            btn = self._sidebar_item(self.buckets_frame, name, "bucket",
                                     lambda n=name: self.open_bucket(n), selected=(name == self.bucket))
            btn.pack(fill="x", pady=1, padx=(6, 6))
            self._bind_right_click(btn, lambda e, n=name: self._popup(e, [
                ("Ouvrir", lambda: self.open_bucket(n)),
                ("Copier le chemin S3", lambda: self._copy(f"s3://{n}/", "Chemin copié")),
            ]))
            self.bucket_buttons[name] = btn

    def _highlight_bucket(self):
        for name, btn in self.bucket_buttons.items():
            sel = name == self.bucket
            btn.configure(fg_color=C.SIDEBAR_SELECTED if sel else "transparent",
                          hover_color=C.SIDEBAR_SELECTED if sel else C.SIDEBAR_HOVER)

    def _set_connection(self, state: str, text: str):
        colors = {"idle": C.TEXT_4, "busy": C.WARNING, "ok": C.SUCCESS, "error": C.DANGER}
        self.conn_dot.configure(fg_color=colors.get(state, C.TEXT_4))
        self.conn_lbl.configure(text=ellipsize(text, 34), text_color=C.DANGER if state == "error" else C.TEXT_3)

    # --- Barre d'outils --------------------------------------------------------
    def _build_toolbar(self, main):
        tb = ctk.CTkFrame(main, fg_color=C.WINDOW, corner_radius=0)
        tb.grid(row=0, column=0, sticky="ew")
        tb.grid_columnconfigure(1, weight=1)

        nav = ctk.CTkFrame(tb, fg_color="transparent")
        nav.grid(row=0, column=0, padx=(10, 4), pady=10)
        self.btn_sidebar = IconButton(nav, self.icons, "sidebar_left", self.toggle_sidebar,
                                      "Afficher / masquer la barre latérale")
        self.btn_sidebar.pack(side="left")
        separator(nav, "v").pack(side="left", fill="y", padx=4, pady=6)
        self.btn_back = IconButton(nav, self.icons, "chevron_left", self.go_back, f"Précédent  {KEY_LABEL}[")
        self.btn_back.pack(side="left")
        self.btn_fwd = IconButton(nav, self.icons, "chevron_right", self.go_forward, f"Suivant  {KEY_LABEL}]")
        self.btn_fwd.pack(side="left")
        self.btn_up = IconButton(nav, self.icons, "chevron_up", self.go_up, f"Dossier parent  {KEY_LABEL}↑")
        self.btn_up.pack(side="left")

        # Fil d'Ariane : hauteur fixe, ne pousse jamais les autres éléments (il est rogné à droite)
        self.crumbs = ctk.CTkFrame(tb, fg_color="transparent", height=S.CONTROL, width=100)
        self.crumbs.grid(row=0, column=1, sticky="ew", padx=(4, S.GAP))
        self.crumbs.pack_propagate(False)

        # Recherche : largeur fixe, le bouton d'effacement est superposé (pas de décalage)
        search = ctk.CTkFrame(tb, fg_color=C.CONTROL, corner_radius=S.RADIUS, height=S.CONTROL, width=220)
        search.grid(row=0, column=2, padx=(0, S.GAP))
        search.grid_propagate(False)
        search.grid_rowconfigure(0, weight=1)
        search.grid_columnconfigure(1, weight=1)
        ctk.CTkLabel(search, text="", image=self.icons.ctk("search", S.ICON_SM, C.TEXT_3), width=S.ICON_SM).grid(
            row=0, column=0, padx=(10, 2))
        self.search_entry = ctk.CTkEntry(
            search, placeholder_text="Rechercher", height=S.CONTROL - 4, border_width=0,
            fg_color=C.CONTROL, text_color=C.TEXT, placeholder_text_color=C.TEXT_3, font=F.body)
        self.search_entry.grid(row=0, column=1, sticky="ew", padx=(0, 26))
        self.search_clear = IconButton(search, self.icons, "xmark", self._clear_search, kind="small",
                                       color=C.TEXT_3, hover=C.CONTROL_HOVER)
        self.search_entry.bind("<KeyRelease>", self._on_search_key)
        self.search_entry.bind("<Escape>", lambda e: self._clear_search())
        self.search_entry.bind("<Return>", lambda e: self._focus_list(select_first=True))
        self.search_entry.bind("<Down>", lambda e: self._focus_list(select_first=True))
        self.search_box = search

        actions = ctk.CTkFrame(tb, fg_color="transparent")
        actions.grid(row=0, column=3, padx=(0, 10))
        self.btn_new_folder = IconButton(actions, self.icons, "folder_plus", self.new_folder,
                                         f"Nouveau dossier  {KEY_LABEL}⇧N")
        self.btn_new_folder.pack(side="left")
        self.btn_upload = IconButton(actions, self.icons, "upload", self._upload_menu, "Importer…")
        self.btn_upload.pack(side="left")
        self.btn_refresh = IconButton(actions, self.icons, "refresh", self.refresh, f"Actualiser  {KEY_LABEL}R")
        self.btn_refresh.pack(side="left")
        separator(actions, "v").pack(side="left", fill="y", padx=6, pady=6)
        self.btn_inspector = IconButton(actions, self.icons, "sidebar_right", self.toggle_inspector,
                                        f"Afficher / masquer l’aperçu  {KEY_LABEL}I")
        self.btn_inspector.pack(side="left")

        icon_theme = "sun" if C.mode == "dark" else "moon"
        self.btn_theme = IconButton(actions, self.icons, icon_theme, self._toggle_theme,
                                    "Basculer mode clair / sombre")
        self.btn_theme.pack(side="left")

    def _upload_menu(self):
        self._popup_under(self.btn_upload, [
            ("Importer des fichiers…", self.upload_dialog, f"{KEY_LABEL}U"),
            ("Importer un dossier…", self.upload_folder_dialog),
        ])

    def _render_breadcrumb(self):
        for w in self.crumbs.winfo_children():
            w.destroy()
        if not self.bucket:
            text = self.profile_name or APP_NAME
            ctk.CTkLabel(self.crumbs, text=ellipsize(text, 40), font=F.body_bold, text_color=C.TEXT,
                         height=S.CONTROL).pack(side="left", padx=6)
            return
        segments = [(self.bucket, "")]
        acc = ""
        for part in [p for p in self.prefix.split("/") if p]:
            acc += part + "/"
            segments.append((part, acc))
        m = self._crumb_max
        hidden, shown = [], segments
        if len(segments) > m:
            if m <= 2:
                hidden, shown = segments[:-1], [("…", None), segments[-1]]
            else:
                keep = m - 2
                hidden, shown = segments[1:-keep], [segments[0], ("…", None)] + segments[-keep:]
        max_chars = 32 if m >= 4 else 22

        for i, (label, pfx) in enumerate(shown):
            if i:
                ctk.CTkLabel(self.crumbs, text="", width=12, height=S.CONTROL,
                             image=self.icons.ctk("chevron_right", 10, C.TEXT_4)).pack(side="left")
            last = i == len(shown) - 1
            btn = ctk.CTkButton(
                self.crumbs, text=ellipsize(label, max_chars), height=S.CONTROL, width=10, corner_radius=S.RADIUS,
                font=F.body_bold if last else F.body, text_color=C.TEXT if last else C.TEXT_2,
                fg_color="transparent", hover_color=C.HOVER, border_spacing=4,
                image=self.icons.ctk("bucket", S.ICON_SM, C.TEXT_2) if pfx == "" else None, compound="left")
            btn.pack(side="left")
            if pfx is None:
                btn.configure(command=lambda b=btn: self._popup_under(
                    b, [(lbl, (lambda p=p: self.navigate(self.bucket, p))) for lbl, p in hidden]))
            elif not last:
                btn.configure(command=lambda p=pfx: self.navigate(self.bucket, p))
            if pfx is not None:
                self._bind_right_click(btn, lambda e, p=pfx: self._popup(e, [
                    ("Copier le chemin S3", lambda: self._copy(f"s3://{self.bucket}/{p}", "Chemin copié")),
                ]))

    def _update_toolbar_state(self):
        has_bucket = self.bucket is not None
        self.btn_back.set_enabled(self.hist_i > 0)
        self.btn_fwd.set_enabled(0 <= self.hist_i < len(self.history) - 1)
        self.btn_up.set_enabled(bool(has_bucket and self.prefix))
        for b in (self.btn_new_folder, self.btn_upload, self.btn_refresh):
            b.set_enabled(has_bucket)

    def _toggle_theme(self):
        new_mode = "light" if C.mode == "dark" else "dark"
        C.apply(new_mode)
        self.store.data.setdefault("ui", {})["theme"] = new_mode
        self._save_store()

        # Sauvegarder l'état de la vue courante
        sel_keys = [it["key"] for it in self.selected_items()]
        scroll = self.tree.yview()[0] if hasattr(self, "tree") else 0.0
        was_activity = self.activity_visible

        # Purger le cache d'icônes et reconstruire les widgets
        self.icons.clear_cache()
        self._close_quicklook()
        self.toast.hide()
        for w in self.winfo_children():
            w.destroy()

        self.configure(fg_color=C.WINDOW)
        self.menu = self._make_menu()
        self.task_rows.clear()
        self._sb_visible = False
        self._cols = None

        self._build_ui()
        self._render_accounts()
        self._render_buckets()
        self._render_breadcrumb()
        self._update_toolbar_state()
        self._update_activity_button()

        for tid in self.tasks.tasks:
            self._render_task(tid)
        if was_activity:
            self.activity_visible = False
            self.toggle_activity(True)

        if self.bucket:
            self._render_items(select_keys=sel_keys, scroll=scroll)
        elif not self.store.profiles:
            self._show_welcome()

        self._apply_layout()

    # --- Contenu : liste + inspecteur -------------------------------------------
    def _build_content(self, main):
        content = ctk.CTkFrame(main, fg_color=C.WINDOW, corner_radius=0)
        content.grid(row=2, column=0, sticky="nsew")
        content.grid_rowconfigure(0, weight=1)
        content.grid_columnconfigure(0, weight=1, minsize=self._px(S.LIST_MIN))
        self.content = content

        list_wrap = ctk.CTkFrame(content, fg_color=C.WINDOW, corner_radius=0)
        list_wrap.grid(row=0, column=0, sticky="nsew")
        list_wrap.grid_rowconfigure(0, weight=1)
        list_wrap.grid_columnconfigure(0, weight=1)
        self.list_wrap = list_wrap
        self._style_tree()
        self.tree = ttk.Treeview(list_wrap, style="S3.Treeview", columns=self.COLUMNS,
                                 show=("tree", "headings"), selectmode="extended", takefocus=True)
        self._size_columns()
        self._update_headings()
        self.tree.grid(row=0, column=0, sticky="nsew", padx=(S.GAP, 0))
        self.tree_sb = ctk.CTkScrollbar(list_wrap, command=self.tree.yview, width=10, fg_color=C.WINDOW,
                                        button_color=C.SCROLL, button_hover_color=C.SCROLL_HOVER)
        self.tree_sb.grid(row=0, column=1, sticky="ns", padx=(2, 2), pady=4)
        self.tree_sb.grid_remove()
        list_wrap.grid_columnconfigure(1, minsize=self._px(14))
        self.tree.configure(yscrollcommand=self._tree_yscroll)

        self.tree.bind("<<TreeviewSelect>>", self._on_selection)
        self.tree.bind("<Double-1>", self._on_double_click)
        self.tree.bind("<Button-1>", self._on_tree_click, add="+")
        self.tree.bind("<Return>", lambda e: self.open_selection())
        self.tree.bind("<KP_Enter>", lambda e: self.open_selection())
        self.tree.bind("<space>", lambda e: (self.toggle_quicklook(), "break")[1])
        self.tree.bind("<BackSpace>", self._on_backspace)
        self.tree.bind("<Delete>", lambda e: self.delete_selection())
        self.tree.bind("<KeyPress>", self._on_typeahead, add="+")
        self._bind_right_click(self.tree, self._on_tree_right_click)
        if self.dnd_ready and hasattr(self.tree, "drop_target_register"):
            try:
                self.tree.drop_target_register(DND_FILES)
                self.tree.dnd_bind("<<Drop>>", self._on_drop)
            except Exception:
                traceback.print_exc()

        self.overlay = ctk.CTkFrame(list_wrap, fg_color=C.WINDOW, corner_radius=0)

        # Inspecteur (largeur pilotée par le séparateur)
        self.insp_split = Splitter(content, self._drag_inspector, self._reset_inspector, self._px(S.SPLIT),
                                   on_done=self._schedule_layout)
        self.inspector = ctk.CTkFrame(content, fg_color=C.WINDOW, corner_radius=0, width=self.inspector_w)
        self.inspector.grid_propagate(False)
        self.inspector.grid_rowconfigure(0, weight=1)
        self.inspector.grid_columnconfigure(0, weight=1)
        self.insp_body = ctk.CTkFrame(self.inspector, fg_color=C.WINDOW, corner_radius=0)
        self.insp_body.grid(row=0, column=0, sticky="nsew")
        self.insp_body.bind("<Configure>", self._on_inspector_resize, add="+")
        content.bind("<Configure>", self._on_content_resize, add="+")

    def _size_columns(self):
        px = self._px
        self.tree.column("#0", width=px(300), minwidth=px(150), stretch=True, anchor="w")
        self.tree.column("modified", width=px(160), minwidth=px(110), stretch=False, anchor="w")
        self.tree.column("size", width=px(90), minwidth=px(70), stretch=False, anchor="e")
        self.tree.column("kind", width=px(120), minwidth=px(80), stretch=False, anchor="w")

    def _tree_yscroll(self, first, last):
        """La barre de défilement n'apparaît que lorsqu'elle sert."""
        self.tree_sb.set(first, last)
        needed = not (float(first) <= 0.0 and float(last) >= 1.0)
        if needed != self._sb_visible:
            self._sb_visible = needed
            if needed:
                self.tree_sb.grid()
            else:
                self.tree_sb.grid_remove()

    def _style_tree(self):
        s = self._ui_scale()
        style = ttk.Style(self)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass
        body = (F.family, -round(S.BODY * s))
        head = (F.family, -round(S.CAPTION * s))
        style.configure("S3.Treeview", background=C.WINDOW, fieldbackground=C.WINDOW,
                        foreground=C.TEXT, rowheight=round(S.CONTROL * s), borderwidth=0, relief="flat",
                        font=body, bordercolor=C.WINDOW, lightcolor=C.WINDOW, darkcolor=C.WINDOW)
        style.map("S3.Treeview", background=[("selected", C.SELECTION)],
                  foreground=[("selected", C.TEXT)])
        style.layout("S3.Treeview", [("S3.Treeview.treearea", {"sticky": "nswe"})])
        style.configure("S3.Treeview.Heading", background=C.WINDOW, foreground=C.TEXT_3, font=head,
                        relief="flat", borderwidth=0, padding=(6, round(6 * s)),
                        bordercolor=C.SEPARATOR, lightcolor=C.WINDOW, darkcolor=C.WINDOW)
        style.map("S3.Treeview.Heading", background=[("active", C.HOVER), ("pressed", C.CONTROL)],
                  foreground=[("active", C.TEXT_2)], relief=[("pressed", "flat"), ("active", "flat")])
        try:
            style.layout("Item", [("Treeitem.padding", {"sticky": "nswe", "children": [
                ("Treeitem.image", {"side": "left", "sticky": ""}),
                ("Treeitem.text", {"side": "left", "sticky": ""}),
            ]})])
            style.configure("Item", padding=(4, 0))
        except tk.TclError:
            pass
        self.row_icon_px = round(S.ICON * s)

    def _update_headings(self):
        labels = {"#0": "Nom", "modified": "Modifié le", "size": "Taille", "kind": "Type"}
        keys = {"#0": "name", "modified": "modified", "size": "size", "kind": "kind"}
        for col, label in labels.items():
            arrow = ""
            if keys[col] == self.sort_col:
                arrow = "  ↓" if self.sort_desc else "  ↑"
            anchor = "e" if col == "size" else "w"
            self.tree.heading(col, text=f"{label}{arrow}", anchor=anchor,
                              command=lambda k=keys[col]: self.sort_by(k))

    def _show_overlay(self, icon: str | None, title: str, subtitle: str = "",
                      button: tuple | None = None, spinner: bool = False, icon_color: str = C.TEXT_4,
                      button_style: str = "primary"):
        for w in self.overlay.winfo_children():
            w.destroy()
        box = ctk.CTkFrame(self.overlay, fg_color="transparent")
        box.place(relx=0.5, rely=0.42, anchor="center")
        if icon:
            ctk.CTkLabel(box, text="", image=self.icons.ctk(icon, S.ICON_HERO, icon_color)).pack(pady=(0, 14))
        ctk.CTkLabel(box, text=title, font=F.title, text_color=C.TEXT, wraplength=420,
                     justify="center").pack()
        if subtitle:
            ctk.CTkLabel(box, text=subtitle, font=F.body, text_color=C.TEXT_2, wraplength=420,
                         justify="center").pack(pady=(6, 0))
        if spinner:
            bar = ctk.CTkProgressBar(box, mode="indeterminate", width=140, height=3,
                                     progress_color=C.ACCENT, fg_color=C.SEPARATOR)
            bar.pack(pady=(14, 0))
            bar.start()
        if button:
            pill(box, button[0], button[1], button_style).pack(pady=(18, 0))
        self.overlay.place(relx=0, rely=0, relwidth=1, relheight=1)
        self.overlay.lift()

    def _hide_overlay(self):
        for w in self.overlay.winfo_children():
            w.destroy()
        self.overlay.place_forget()

    # --- Panneau d'activité --------------------------------------------------------
    def _build_activity(self, main):
        panel = ctk.CTkFrame(main, fg_color=C.WINDOW, corner_radius=0, height=180)
        panel.grid_propagate(False)
        panel.grid_columnconfigure(0, weight=1)
        panel.grid_rowconfigure(2, weight=1)
        separator(panel).grid(row=0, column=0, sticky="ew")
        head = ctk.CTkFrame(panel, fg_color="transparent")
        head.grid(row=1, column=0, sticky="ew", padx=(S.PAD, 10), pady=(6, 0))
        ctk.CTkLabel(head, text="Activité", font=F.body_bold, text_color=C.TEXT,
                     height=S.CONTROL).pack(side="left")
        IconButton(head, self.icons, "xmark", self.toggle_activity, f"Fermer  {KEY_LABEL}J",
                   kind="small").pack(side="right")
        pill(head, "Effacer les terminées", self._clear_finished_tasks, "link").pack(side="right", padx=(0, 4))
        self.activity_list = ctk.CTkScrollableFrame(
            panel, fg_color=C.WINDOW, corner_radius=0,
            scrollbar_button_color=C.SCROLL, scrollbar_button_hover_color=C.SCROLL_HOVER)
        self.activity_list.grid(row=2, column=0, sticky="nsew", padx=4, pady=(0, 6))
        self.activity_empty = ctk.CTkLabel(self.activity_list, text="Aucune activité récente",
                                           font=F.small, text_color=C.TEXT_3)
        self.activity_empty.pack(pady=24)
        self.activity_panel = panel

    def _render_task(self, tid: str):
        task = self.tasks.tasks.get(tid)
        row = self.task_rows.get(tid)
        if task is None:
            if row:
                row["frame"].destroy()
                del self.task_rows[tid]
            return
        if row is None:
            self.activity_empty.pack_forget()
            frame = ctk.CTkFrame(self.activity_list, fg_color="transparent")
            frame.grid_columnconfigure(1, weight=1)
            icon = ctk.CTkLabel(frame, text="", width=S.ICON)
            icon.grid(row=0, column=0, rowspan=2, padx=(10, 10), sticky="n", pady=(2, 0))
            ctk.CTkLabel(frame, text=ellipsize(task.label, 80), font=F.body, text_color=C.TEXT,
                         anchor="w").grid(row=0, column=1, sticky="ew")
            detail = ctk.CTkLabel(frame, text="", font=F.small, text_color=C.TEXT_3, anchor="w",
                                  justify="left")
            detail.grid(row=1, column=1, sticky="ew")
            bar = ctk.CTkProgressBar(frame, height=3, progress_color=C.ACCENT, fg_color=C.SEPARATOR)
            cancel = IconButton(frame, self.icons, "xmark", lambda t=tid: self.tasks.cancel(t),
                                "Annuler", kind="small", color=C.TEXT_3)
            cancel.grid(row=0, column=2, rowspan=2, padx=(S.GAP, S.GAP))
            slaves = [c for c in self.activity_list.pack_slaves() if c is not self.activity_empty]
            if slaves:
                frame.pack(fill="x", pady=4, before=slaves[0])
            else:
                frame.pack(fill="x", pady=4)
            row = {"frame": frame, "icon": icon, "detail": detail, "bar": bar, "cancel": cancel,
                   "mode": None, "status": None}
            self.task_rows[tid] = row

        icon_name = {"queued": "status_queued", "running": "status_running", "done": "status_done",
                     "error": "status_error", "cancelled": "status_cancel"}[task.status]
        if row["status"] != task.status:
            row["icon"].configure(image=self.icons.ctk(icon_name, S.ICON))
            row["status"] = task.status
        row["detail"].configure(text=ellipsize(task.detail, 140),
                                text_color=C.DANGER if task.status == "error" else C.TEXT_3)
        bar = row["bar"]
        if task.status == "running":
            if task.progress is None:
                if row["mode"] != "indeterminate":
                    bar.configure(mode="indeterminate")
                    bar.grid(row=2, column=1, sticky="ew", pady=(4, 2))
                    bar.start()
                    row["mode"] = "indeterminate"
            else:
                if row["mode"] != "determinate":
                    bar.stop()
                    bar.configure(mode="determinate")
                    bar.grid(row=2, column=1, sticky="ew", pady=(4, 2))
                    row["mode"] = "determinate"
                bar.set(max(0.0, min(1.0, task.progress)))
        elif row["mode"] is not None:
            bar.stop()
            bar.grid_remove()
            row["mode"] = None
        if task.active:
            row["cancel"].grid()
        else:
            row["cancel"].grid_remove()

    def _clear_finished_tasks(self):
        for tid in self.tasks.clear_finished():
            self._render_task(tid)
        if not self.task_rows:
            self.activity_empty.pack(pady=24)
        self._update_activity_button()

    def toggle_activity(self, show: bool | None = None):
        show = (not self.activity_visible) if show is None else show
        if show == self.activity_visible:
            return
        self.activity_visible = show
        if show:
            self.activity_panel.grid(row=3, column=0, sticky="ew")
        else:
            self.activity_panel.grid_remove()

    # --- Barre d'état ----------------------------------------------------------------
    def _build_statusbar(self, main):
        separator(main).grid(row=4, column=0, sticky="ew")
        bar = ctk.CTkFrame(main, fg_color=C.WINDOW, corner_radius=0)
        bar.grid(row=5, column=0, sticky="ew")
        bar.grid_columnconfigure(0, weight=1)
        self.status_lbl = ctk.CTkLabel(bar, text="", font=F.small, text_color=C.TEXT_3, anchor="w",
                                       height=S.SMALL_CONTROL)
        self.status_lbl.grid(row=0, column=0, sticky="w", padx=S.PAD, pady=3)
        self.activity_btn = ctk.CTkButton(
            bar, text="Activité", font=F.small, text_color=C.TEXT_2, fg_color="transparent",
            hover_color=C.HOVER, height=S.SMALL_CONTROL, width=10, corner_radius=6, compound="left",
            image=self.icons.ctk("activity", S.ICON_SM, C.TEXT_2), command=self.toggle_activity)
        self.activity_btn.grid(row=0, column=1, padx=S.GAP, pady=3)
        Tooltip(self.activity_btn, f"Afficher l’activité  {KEY_LABEL}J")

    def _update_activity_button(self):
        n = self.tasks.active_count()
        if n:
            self.activity_btn.configure(text=f"{plural(n, 'tâche')} en cours", text_color=C.ACCENT,
                                        image=self.icons.ctk("activity", S.ICON_SM, C.ACCENT))
        else:
            self.activity_btn.configure(text="Activité", text_color=C.TEXT_2,
                                        image=self.icons.ctk("activity", S.ICON_SM, C.TEXT_2))

    def _update_status(self):
        if not self.bucket:
            self.status_lbl.configure(text="")
            return
        visible = self.tree.get_children()
        sel = self.tree.selection()
        if sel:
            sel_items = [self.item_by_iid[i] for i in sel if i in self.item_by_iid]
            size = sum(it["size"] or 0 for it in sel_items)
            text = f"{format_count(len(sel))} sur {plural(len(visible), 'élément')} sélectionné" + (
                "s" if len(sel) > 1 else "")
            if size:
                text += f" · {format_size(size)}"
            if len(sel) == 1:
                text += "  —  Espace : coup d’œil"
        else:
            files = [self.item_by_iid[i] for i in visible if self.item_by_iid[i]["type"] == "file"]
            text = plural(len(visible), "élément")
            if files:
                text += f" · {format_size(sum(f['size'] or 0 for f in files))}"
            if self.search_query:
                text += f" · filtre « {self.search_query} »"
        self.status_lbl.configure(text=text)

    def _update_title(self):
        parts = [APP_NAME]
        if self.bucket:
            parts.insert(0, f"{self.bucket}/{self.prefix}".rstrip("/"))
        self.title(" — ".join(parts))

    # ─────────────────────────────────────────────────────────────────────
    #  Raccourcis clavier
    # ─────────────────────────────────────────────────────────────────────

    def _bind_shortcuts(self):
        def bind(seq, fn):
            try:
                self.bind(f"<{MOD}-{seq}>", lambda e: (fn(), "break")[1])
            except tk.TclError:
                pass

        bind("r", self.refresh)
        bind("f", self._focus_search)
        bind("u", self.upload_dialog)
        bind("i", self.toggle_inspector)
        bind("y", self.toggle_quicklook)
        bind("bracketleft", self.go_back)
        bind("bracketright", self.go_forward)
        bind("Up", self.go_up)
        bind("Down", self.open_selection)
        bind("Shift-N", self.new_folder)
        bind("Shift-n", self.new_folder)
        bind("o", self.open_selection)
        bind("d", self.download_selection)
        bind("j", lambda: self.toggle_activity())
        self.tree.bind(f"<{MOD}-a>", lambda e: (self.select_all(), "break")[1])
        self.tree.bind(f"<{MOD}-c>", lambda e: (self.copy_paths(), "break")[1])
        self.tree.bind(f"<{MOD}-BackSpace>", lambda e: (self.delete_selection(), "break")[1])

    def _focus_search(self):
        if self.bucket:
            self.search_entry.focus_set()
        else:
            self.toast.show("Choisissez d’abord un bucket")

    # ─────────────────────────────────────────────────────────────────────
    #  Comptes
    # ─────────────────────────────────────────────────────────────────────

    def _init_profiles(self):
        profiles = self.store.profiles
        default_cfg = os.path.expanduser("~/.s3cfg")
        if not profiles and os.path.exists(default_cfg):
            try:
                with open(default_cfg, "r", encoding="utf-8", errors="replace") as f:
                    raw = f.read()
                parse_s3cfg_content(raw)
                profiles["Défaut (~/.s3cfg)"] = {"raw_cfg": raw, "source_path": default_cfg}
                self.store.data["last_profile"] = "Défaut (~/.s3cfg)"
                self._save_store()
            except Exception:
                traceback.print_exc()

        self._render_accounts()
        last = self.store.data.get("last_profile")
        if last in profiles:
            self.activate_profile(last)
        elif profiles:
            self.activate_profile(next(iter(profiles)))
        else:
            self._show_welcome()

    def _show_welcome(self):
        self._render_breadcrumb()
        self._show_overlay(
            "bucket", "Bienvenue dans l’Explorateur S3",
            "Ajoutez un compte : saisissez l’adresse du serveur et vos clés,\n"
            "ou importez un fichier .s3cfg. "
            + ("Mode portable : les identifiants sont enregistrés à côté de l’application."
               if PORTABLE else "Les identifiants restent sur cet ordinateur."),
            button=("Ajouter un compte…", self.add_profile), icon_color=C.ACCENT)
        self._set_connection("idle", "Non connecté")

    def _save_store(self):
        try:
            self.store.save()
        except Exception as exc:
            self.toast.show(f"Impossible d’enregistrer les comptes : {exc}", "error")

    def add_profile(self):
        sheet = AccountSheet(self, "Ajouter un compte S3", "Ajouter")
        self.wait_window(sheet)
        if not sheet.result:
            return
        name, creds, verify = sheet.result
        if name in self.store.profiles:
            ok = Sheet.ask(self, self.icons, title=f"Remplacer « {name} » ?",
                           message="Un compte porte déjà ce nom.", primary="Remplacer", icon="alert")
            if not ok:
                return
        self.store.profiles[name] = {"raw_cfg": build_s3cfg(creds), "verify_ssl": verify}
        self._save_store()
        self.toast.show(f"Compte « {name} » ajouté", "success")
        self.activate_profile(name, force=True)

    def edit_profile(self, name: str):
        entry = self.store.profiles.get(name)
        if not entry:
            return
        try:
            creds = parse_s3cfg_content(entry["raw_cfg"])
        except Exception:
            creds = None
        sheet = AccountSheet(self, "Modifier le compte", "Enregistrer", name=name, creds=creds,
                             verify=bool(entry.get("verify_ssl", False)))
        self.wait_window(sheet)
        if not sheet.result:
            return
        new_name, creds, verify = sheet.result
        if new_name != name and new_name in self.store.profiles:
            self.toast.show("Un autre compte porte déjà ce nom", "error")
            return
        updated = dict(entry, raw_cfg=build_s3cfg(creds), verify_ssl=verify)
        updated.pop("source_path", None)
        self.store.data["profiles"] = {(new_name if k == name else k): (updated if k == name else v)
                                       for k, v in self.store.profiles.items()}
        if self.store.data.get("last_profile") == name:
            self.store.data["last_profile"] = new_name
        was_current = self.profile_name == name
        self._save_store()
        self.toast.show("Compte enregistré", "success")
        if was_current:
            self.profile_name = new_name
            self.activate_profile(new_name, force=True)
        else:
            self._render_accounts()

    def _account_menu(self, event, name: str):
        self._popup(event, [
            ("Se connecter", lambda: self.activate_profile(name, force=True)),
            ("Modifier…", lambda: self.edit_profile(name)),
            None,
            ("Supprimer le compte…", lambda: self.delete_profile(name)),
        ])

    def delete_profile(self, name: str):
        ok = Sheet.ask(self, self.icons, title=f"Supprimer le compte « {name} » ?",
                       message="Seule la configuration enregistrée dans l’application est supprimée. "
                               "Les données sur le serveur ne sont pas touchées.",
                       primary="Supprimer", destructive=True, icon="trash")
        if not ok:
            return
        del self.store.profiles[name]
        remaining = list(self.store.profiles)
        self.store.data["last_profile"] = remaining[0] if remaining else None
        self._save_store()
        if name == self.profile_name:
            if remaining:
                self.activate_profile(remaining[0], force=True)
            else:
                self._reset_workspace()
                self._render_accounts()
                self._show_welcome()
        else:
            self._render_accounts()

    def _reset_workspace(self):
        self.profile_name = None
        self.client = None
        self.creds = None
        self.buckets = []
        self.bucket = None
        self.prefix = ""
        self.history, self.hist_i = [], -1
        self.scroll_memory.clear()
        self.items, self.item_by_iid = [], {}
        self.search_query = ""
        self.tree.delete(*self.tree.get_children())
        self._close_quicklook()
        self._render_buckets()
        self._render_breadcrumb()
        self._render_inspector()
        self._update_toolbar_state()
        self._update_status()
        self._update_title()

    def activate_profile(self, name: str, force: bool = False):
        entry = self.store.profiles.get(name)
        if not entry:
            return
        self._close_sidebar_overlay()
        if name == self.profile_name and self.client and not force:
            return
        self._reset_workspace()
        self.profile_name = name
        self.store.data["last_profile"] = name
        self._save_store()
        self._render_accounts()
        self._render_breadcrumb()
        try:
            self.creds = parse_s3cfg_content(entry["raw_cfg"])
            self.client = create_s3_client(self.creds, bool(entry.get("verify_ssl", False)))
        except Exception as exc:
            self._set_connection("error", "Configuration invalide")
            self._show_overlay("alert", "Configuration invalide", friendly_error(exc),
                               button=("Modifier le compte…", lambda: self.edit_profile(name)),
                               icon_color=C.WARNING)
            return

        host = re.sub(r"^https?://", "", self.creds["endpoint_url"])
        self._bucket_token += 1
        token, client = self._bucket_token, self.client
        self._connecting = token
        self._set_connection("busy", f"Connexion à {host}…")
        self._show_overlay(None, "Connexion…", host, spinner=True,
                           button=("Annuler", lambda: self._cancel_connection(name)), button_style="secondary")
        self.after(6000, lambda: self._connection_slow(token, host, name))

        def worker():
            try:
                resp = client.list_buckets()
                names = sorted((b["Name"] for b in resp.get("Buckets", [])), key=natural_key)
                self.post(self._on_buckets, token, name, host, names)
            except Exception as exc:
                self.post(self._on_buckets_error, token, name, friendly_error(exc))

        threading.Thread(target=worker, daemon=True).start()

    def _connection_slow(self, token, host, name):
        if self._connecting != token:
            return
        self._show_overlay(None, "Le serveur ne répond pas encore…",
                           f"{host}\nVérifiez votre connexion, le VPN ou l’adresse du serveur.", spinner=True,
                           button=("Annuler", lambda: self._cancel_connection(name)), button_style="secondary")

    def _cancel_connection(self, name):
        self._bucket_token += 1
        self._connecting = None
        self._set_connection("idle", "Connexion annulée")
        self._show_overlay("drive", "Connexion annulée", "",
                           button=("Réessayer", lambda: self.activate_profile(name, force=True)))

    def _on_buckets(self, token, name, host, names):
        if token != self._bucket_token:
            return
        self._connecting = None
        self.buckets = names
        self._set_connection("ok", f"Connecté · {host}")
        self._render_buckets()
        if not names:
            self._show_overlay("bucket", "Aucun bucket", "Ce compte n’a accès à aucun bucket.")
            return
        last = self.store.profiles.get(name, {}).get("last_bucket")
        self.open_bucket(last if last in names else names[0])

    def _on_buckets_error(self, token, name, message):
        if token != self._bucket_token:
            return
        self._connecting = None
        self._set_connection("error", "Connexion impossible")
        self._show_overlay("alert", "Connexion impossible", message,
                           button=("Modifier le compte…", lambda: self.edit_profile(name)),
                           icon_color=C.WARNING)

    # ─────────────────────────────────────────────────────────────────────
    #  Navigation
    # ─────────────────────────────────────────────────────────────────────

    def open_bucket(self, name: str):
        self._close_sidebar_overlay()
        if self.profile_name in self.store.profiles:
            self.store.profiles[self.profile_name]["last_bucket"] = name
            self._save_store()
        self.navigate(name, "")

    def navigate(self, bucket: str, prefix: str, push: bool = True, select_key: str | None = None,
                 restore_scroll: bool = False):
        if self.bucket is not None:
            self.scroll_memory[(self.bucket, self.prefix)] = self.tree.yview()[0]
        if push and (not self.history or self.history[self.hist_i] != (bucket, prefix)):
            self.history = self.history[: self.hist_i + 1] + [(bucket, prefix)]
            self.hist_i = len(self.history) - 1
        bucket_changed = bucket != self.bucket
        self.bucket, self.prefix = bucket, prefix
        self._clear_search(silent=True)
        if bucket_changed:
            self._highlight_bucket()
        self._render_breadcrumb()
        self._update_toolbar_state()
        self._update_title()
        scroll = self.scroll_memory.get((bucket, prefix), 0.0) if restore_scroll else 0.0
        self.load_listing(select_keys=[select_key] if select_key else None, scroll=scroll)

    def go_back(self):
        if self.hist_i <= 0:
            return
        came_from = self.history[self.hist_i]
        self.hist_i -= 1
        b, p = self.history[self.hist_i]
        sel = came_from[1] if came_from[0] == b and came_from[1].startswith(p) else None
        if sel and sel != p:
            sel = p + sel[len(p):].split("/", 1)[0] + "/"
        self.navigate(b, p, push=False, select_key=sel, restore_scroll=True)

    def go_forward(self):
        if self.hist_i >= len(self.history) - 1:
            return
        self.hist_i += 1
        b, p = self.history[self.hist_i]
        self.navigate(b, p, push=False, restore_scroll=True)

    def go_up(self):
        if not self.bucket or not self.prefix:
            return
        parts = self.prefix.rstrip("/").split("/")
        parent = "/".join(parts[:-1]) + "/" if len(parts) > 1 else ""
        self.navigate(self.bucket, parent, select_key=self.prefix, restore_scroll=True)

    def refresh(self):
        if self.bucket:
            self.load_listing(select_keys=[it["key"] for it in self.selected_items()],
                              scroll=self.tree.yview()[0], quiet=True)
        elif self.profile_name:
            self.activate_profile(self.profile_name, force=True)

    def load_listing(self, select_keys=None, scroll: float = 0.0, quiet: bool = False):
        if not self.client or not self.bucket:
            return
        self._list_token += 1
        token = self._list_token
        bucket, prefix, client = self.bucket, self.prefix, self.client
        if not quiet:
            self._loading = True
            self.items = []
            self.tree.delete(*self.tree.get_children())
            self.item_by_iid = {}
            self._render_inspector()
            self._show_overlay(None, "Chargement…", spinner=True)
        else:
            self.status_lbl.configure(text="Actualisation…")

        def worker():
            try:
                folders, files = [], []
                paginator = client.get_paginator("list_objects_v2")
                for page in paginator.paginate(Bucket=bucket, Prefix=prefix, Delimiter="/"):
                    if token != self._list_token:
                        return
                    folders.extend(cp["Prefix"] for cp in page.get("CommonPrefixes", []))
                    files.extend(o for o in page.get("Contents", []) if o["Key"] != prefix)
                    n = len(folders) + len(files)
                    if n >= 2000 and not quiet:
                        self.post(self._listing_progress, token, n)
                self.post(self._on_listing, token, bucket, prefix, folders, files, select_keys, scroll)
            except Exception as exc:
                self.post(self._on_listing_error, token, friendly_error(exc))

        threading.Thread(target=worker, daemon=True).start()

    def _listing_progress(self, token, n):
        if token == self._list_token:
            self._show_overlay(None, "Chargement…", f"{format_count(n)} éléments", spinner=True)

    def _on_listing(self, token, bucket, prefix, folders, files, select_keys, scroll):
        if token != self._list_token or bucket != self.bucket or prefix != self.prefix:
            return
        self._loading = False
        items = []
        for p in folders:
            items.append({"type": "folder", "key": p, "name": p[len(prefix):].rstrip("/"),
                          "size": None, "modified": None, "kind": "Dossier", "icon": "folder"})
        for o in files:
            name = o["Key"][len(prefix):]
            kind, icon = kind_of(name)
            items.append({"type": "file", "key": o["Key"], "name": name, "size": o.get("Size", 0),
                          "modified": o.get("LastModified"), "kind": kind, "icon": icon,
                          "storage": o.get("StorageClass"), "etag": o.get("ETag")})
        self.items = items
        self._render_items(select_keys=select_keys, scroll=scroll)

    def _on_listing_error(self, token, message):
        if token != self._list_token:
            return
        self._loading = False
        self.tree.delete(*self.tree.get_children())
        self.item_by_iid = {}
        self._show_overlay("alert", "Impossible d’afficher ce dossier", message,
                           button=("Réessayer", lambda: self.load_listing()), icon_color=C.WARNING)
        self._update_status()

    def _render_items(self, select_keys=None, scroll: float = 0.0):
        if not self.bucket or self._loading:
            return
        q = self.search_query.lower()
        visible = [it for it in self.items if q in it["name"].lower()] if q else list(self.items)

        def key(it):
            c = self.sort_col
            if c == "size":
                return (it["size"] or 0, natural_key(it["name"]))
            if c == "modified":
                return (it["modified"].timestamp() if it["modified"] else 0, natural_key(it["name"]))
            if c == "kind":
                return (it["kind"].lower(), natural_key(it["name"]))
            return natural_key(it["name"])

        folders = [it for it in visible if it["type"] == "folder"]
        files = [it for it in visible if it["type"] == "file"]
        if self.sort_col in ("name", "kind"):
            folders.sort(key=key, reverse=self.sort_desc)
        else:
            folders.sort(key=lambda it: natural_key(it["name"]))
        files.sort(key=key, reverse=self.sort_desc)

        self.tree.delete(*self.tree.get_children())
        self.item_by_iid = {}
        iid_by_key = {}
        px = self.row_icon_px
        for i, it in enumerate(folders + files):
            iid = f"i{i}"
            self.item_by_iid[iid] = it
            iid_by_key[it["key"]] = iid
            self.tree.insert("", "end", iid=iid, text=f" {it['name']}",
                             image=self.icons.tk(it["icon"], px),
                             values=(format_date(it["modified"]),
                                     f"{format_size(it['size'])}  " if it["type"] == "file" else "—  ",
                                     it["kind"]))

        if not self.items:
            self._show_overlay("folder", "Ce dossier est vide",
                               "Glissez des fichiers ici ou importez-les." if self.dnd_ready
                               else "Importez des fichiers pour commencer.",
                               button=("Importer des fichiers…", self.upload_dialog))
        elif not visible:
            self._show_overlay("search", "Aucun résultat",
                               f"Aucun élément ne contient « {self.search_query} » dans ce dossier.")
        else:
            self._hide_overlay()

        targets = [iid_by_key[k] for k in (select_keys or []) if k in iid_by_key]
        if targets:
            self.tree.selection_set(targets)
            self.tree.focus(targets[0])
        self.tree.update_idletasks()
        self.tree.yview_moveto(scroll or 0.0)
        if targets:
            self.tree.see(targets[0])
        self._update_status()
        self._render_inspector()

    def sort_by(self, col: str):
        if self.sort_col == col:
            self.sort_desc = not self.sort_desc
        else:
            self.sort_col, self.sort_desc = col, col in ("modified", "size")
        self._update_headings()
        self._render_items(select_keys=[it["key"] for it in self.selected_items()])

    # --- Recherche -------------------------------------------------------------------
    def _on_search_key(self, event=None):
        if self._search_job:
            self.after_cancel(self._search_job)
        self._search_job = self.after(120, self._apply_search)

    def _apply_search(self):
        self._search_job = None
        if not self.bucket:
            return
        q = self.search_entry.get().strip()
        if q:
            self.search_clear.place(relx=1.0, x=-3, rely=0.5, anchor="e")
        else:
            self.search_clear.place_forget()
        if q != self.search_query:
            self.search_query = q
            self._render_items(select_keys=[it["key"] for it in self.selected_items()])

    def _clear_search(self, silent: bool = False):
        had = bool(self.search_query)
        if self.search_entry.get():
            self.search_entry.delete(0, "end")
        self.search_query = ""
        self.search_clear.place_forget()
        if not silent:
            self.tree.focus_set()
            if had:
                self._render_items(select_keys=[it["key"] for it in self.selected_items()])

    def _focus_list(self, select_first: bool = False):
        self.tree.focus_set()
        children = self.tree.get_children()
        if select_first and children and not self.tree.selection():
            self.tree.selection_set(children[0])
            self.tree.focus(children[0])
        return "break"

    # ─────────────────────────────────────────────────────────────────────
    #  Interactions dans la liste
    # ─────────────────────────────────────────────────────────────────────

    def selected_items(self) -> list[dict]:
        return [self.item_by_iid[i] for i in self.tree.selection() if i in self.item_by_iid]

    def select_all(self):
        self.tree.selection_set(self.tree.get_children())

    def _step_selection(self, delta: int):
        children = self.tree.get_children()
        if not children:
            return
        sel = self.tree.selection()
        idx = children.index(sel[0]) if sel and sel[0] in children else -1
        idx = max(0, min(len(children) - 1, idx + delta))
        self.tree.selection_set(children[idx])
        self.tree.focus(children[idx])
        self.tree.see(children[idx])

    def _on_tree_click(self, event):
        region = self.tree.identify_region(event.x, event.y)
        if region in ("heading", "separator"):
            return
        if not self.tree.identify_row(event.y):
            self.tree.selection_set(())
            self.tree.focus_set()

    def _on_double_click(self, event):
        if self.tree.identify_region(event.x, event.y) in ("heading", "separator"):
            return
        row = self.tree.identify_row(event.y)
        if row in self.item_by_iid:
            self.open_item(self.item_by_iid[row])

    def _on_backspace(self, event):
        if IS_MAC:
            return  # Finder : ⌘⌫ supprime, ⌫ seul ne fait rien
        self.go_up()
        return "break"

    def _on_typeahead(self, event):
        ch = event.char
        mods = 0x0004 | (0x0008 if IS_MAC else 0x20000 if IS_WIN else 0x0008)
        if not ch or not ch.isprintable() or ch.isspace() or event.state & mods:
            return
        buf, last = self._typeahead
        now = time.monotonic()
        buf = (buf if now - last < 1.0 else "") + ch.lower()
        self._typeahead = (buf, now)
        for iid in self.tree.get_children():
            if self.item_by_iid[iid]["name"].lower().startswith(buf):
                self.tree.selection_set(iid)
                self.tree.focus(iid)
                self.tree.see(iid)
                break
        return "break"

    def _on_selection(self, event=None):
        self._update_status()
        if self._insp_job:
            self.after_cancel(self._insp_job)
        self._insp_job = self.after(140, self._render_inspector)
        if self.quicklook:
            items = self.selected_items()
            self.quicklook.show(items[0] if len(items) == 1 else None)

    def _on_tree_right_click(self, event):
        row = self.tree.identify_row(event.y)
        if row and row not in self.tree.selection():
            self.tree.selection_set(row)
            self.tree.focus(row)
        items = self.selected_items() if row else []
        if not self.bucket:
            return
        if not items:
            self._popup(event, [
                ("Nouveau dossier…", self.new_folder, f"{KEY_LABEL}⇧N"),
                ("Importer des fichiers…", self.upload_dialog, f"{KEY_LABEL}U"),
                ("Importer un dossier…", self.upload_folder_dialog),
                None,
                ("Copier le chemin de ce dossier", lambda: self._copy(
                    f"s3://{self.bucket}/{self.prefix}", "Chemin copié")),
                ("Actualiser", self.refresh, f"{KEY_LABEL}R"),
            ])
            return
        single = items[0] if len(items) == 1 else None
        entries = [("Ouvrir", self.open_selection, f"{KEY_LABEL}O")]
        if single:
            entries.append(("Coup d’œil", self.toggle_quicklook, "Espace"))
        entries.append(("Télécharger…", self.download_selection, f"{KEY_LABEL}D"))
        entries.append(None)
        entries.append(("Copier le chemin S3" if single else "Copier les chemins S3", self.copy_paths,
                        f"{KEY_LABEL}C"))
        if single and single["type"] == "file":
            entries.append(("Copier un lien de partage (7 jours)", lambda: self.copy_share_link(single)))
            entries.append(("Renommer…", lambda: self.rename_file(single)))
        entries.append(None)
        entries.append(("Supprimer…", self.delete_selection, f"{KEY_LABEL}⌫" if IS_MAC else "Suppr"))
        self._popup(event, entries)

    def _on_drop(self, event):
        if not self.bucket:
            self.toast.show("Choisissez d’abord un bucket", "error")
            return
        paths = [p for p in self.tk.splitlist(event.data) if os.path.exists(p)]
        if paths:
            self.upload_paths(paths)

    # ─────────────────────────────────────────────────────────────────────
    #  Aperçu (inspecteur + Coup d'œil)
    # ─────────────────────────────────────────────────────────────────────

    def toggle_inspector(self):
        if self.inspector_visible:
            self.inspector_pref = False
        else:
            self.inspector_pref = True
            s = self._ui_scale()
            side = self.sidebar_w + S.SPLIT if self.sidebar_mode == "docked" else 0
            room = self.winfo_width() / s - side - S.LIST_MIN - S.SPLIT
            if room < S.INSPECTOR_MIN:
                self.toast.show("Fenêtre trop étroite pour l’aperçu : agrandissez-la, "
                                "ou utilisez Espace pour le coup d’œil.")
        self._apply_layout()

    def toggle_quicklook(self):
        if self.quicklook:
            self._close_quicklook()
            return
        items = self.selected_items()
        if len(items) != 1:
            self.toast.show("Sélectionnez un élément pour le coup d’œil")
            return
        self.quicklook = QuickLook(self)
        self.quicklook.show(items[0])

    def _close_quicklook(self):
        if self.quicklook:
            try:
                self.quicklook.close()
            except tk.TclError:
                self.quicklook = None

    def _cache_key(self, it):
        return (self.bucket, it["key"], it.get("etag"), it.get("size"))

    def _load_preview(self, it: dict, view: PreviewView, ctype_label=None):
        """Affiche l'aperçu d'un fichier dans `view` (cache + chargement en arrière-plan)."""
        key = self._cache_key(it)
        with self._cache_lock:
            cached = self._preview_cache.get(key)
        if cached:
            self._apply_preview(view, it, cached, ctype_label)
            return
        view.loading(it["icon"])
        client, bucket = self.client, self.bucket

        def worker():
            result = self._fetch_preview(client, bucket, it)
            with self._cache_lock:
                self._preview_cache[key] = result
                while len(self._preview_cache) > 24:
                    self._preview_cache.pop(next(iter(self._preview_cache)))
            self.post(self._apply_preview, view, it, result, ctype_label)

        threading.Thread(target=worker, daemon=True).start()

    def _fetch_preview(self, client, bucket, it) -> dict:
        key, size, ext = it["key"], it["size"] or 0, ext_of(it["name"])
        result = {"kind": "none", "ctype": "—"}
        try:
            head = client.head_object(Bucket=bucket, Key=key)
            ctype = (head.get("ContentType") or "").lower()
            result["ctype"] = head.get("ContentType") or "—"
            if ext in IMAGE_EXT:
                if size > PREVIEW_IMAGE_MAX:
                    result["message"] = "Image trop lourde pour l’aperçu (> 20 Mo)"
                    return result
                data = client.get_object(Bucket=bucket, Key=key)["Body"].read()
                img = ImageOps.exif_transpose(Image.open(io.BytesIO(data)))
                img.load()
                if img.mode not in ("RGB", "RGBA"):
                    img = img.convert("RGBA")
                img.thumbnail((2400, 2400), Image.LANCZOS)
                result.update(kind="image", image=img)
                return result
            if ext in BINARY_EXT or ctype.startswith(("image/", "video/", "audio/")):
                result["message"] = "Pas d’aperçu pour ce type de fichier"
                return result
            if size == 0:
                result["message"] = "Fichier vide"
                return result
            data = client.get_object(Bucket=bucket, Key=key,
                                     Range=f"bytes=0-{PREVIEW_TEXT_BYTES - 1}")["Body"].read()
            if b"\x00" in data[:4096]:
                result["message"] = "Fichier binaire : pas d’aperçu texte"
                return result
            result.update(kind="text", text=data.decode("utf-8", errors="replace"),
                          truncated=size > len(data))
        except Exception as exc:
            result["message"] = f"Aperçu indisponible : {friendly_error(exc)}"
        return result

    def _apply_preview(self, view: PreviewView, it, result, ctype_label=None):
        if not view.alive():
            return
        if ctype_label is not None:
            try:
                if ctype_label.winfo_exists():
                    ctype_label.configure(text=result.get("ctype", "—"))
            except tk.TclError:
                pass
        if result["kind"] == "image":
            view.image(result["image"])
        elif result["kind"] == "text":
            view.text(result["text"], result.get("truncated", False))
        else:
            view.icon(it["icon"], result.get("message"))

    # --- Inspecteur ------------------------------------------------------------------
    def _clear_inspector(self):
        self._preview_token += 1
        for w in self.insp_body.winfo_children():
            w.destroy()
        self._wrap_labels = []
        for i in range(8):
            self.insp_body.grid_rowconfigure(i, weight=0, minsize=0)
        self.insp_body.grid_columnconfigure(0, weight=1)

    def _render_inspector(self):
        self._insp_job = None
        if not self.inspector_visible:
            return
        self._clear_inspector()
        if not self.bucket:
            return
        items = self.selected_items()
        if not items:
            box = ctk.CTkFrame(self.insp_body, fg_color="transparent")
            box.place(relx=0.5, rely=0.45, anchor="center")
            ctk.CTkLabel(box, text="", image=self.icons.ctk("eye", 40, C.TEXT_4)).pack(pady=(0, 10))
            ctk.CTkLabel(box, text="Aucune sélection", font=F.body_bold, text_color=C.TEXT_3).pack()
            ctk.CTkLabel(box, text="Sélectionnez un fichier pour l’afficher ici.\n"
                                   "Espace ouvre un aperçu en grand.",
                         font=F.small, text_color=C.TEXT_3, justify="center").pack(pady=(4, 0))
            return
        if len(items) > 1:
            self._inspector_multi(items)
        elif items[0]["type"] == "folder":
            self._inspector_folder(items[0])
        else:
            self._inspector_file(items[0])
        width = self.insp_body.winfo_width() / self._ui_scale()
        if width > 10:
            for label, margin in self._wrap_labels:
                label.configure(wraplength=max(80, int(width - margin)))

    def _preview_box(self, row: int, grow: bool):
        box = ctk.CTkFrame(self.insp_body, fg_color=C.SURFACE, corner_radius=10)
        box.grid(row=row, column=0, sticky="nsew", padx=S.PAD, pady=(S.PAD, 12))
        box.grid_propagate(False)
        box.pack_propagate(False)
        self.insp_body.grid_rowconfigure(row, weight=1 if grow else 0,
                                         minsize=self._px(220 if grow else 150))
        return box

    def _insp_header(self, row: int, title: str, subtitle: str):
        b = self.insp_body
        self._wrap(ctk.CTkLabel(b, text=title, font=F.title, text_color=C.TEXT, anchor="w",
                                justify="left"), 2 * S.PAD).grid(row=row, column=0, sticky="ew", padx=S.PAD)
        ctk.CTkLabel(b, text=subtitle, font=F.small, text_color=C.TEXT_3, anchor="w").grid(
            row=row + 1, column=0, sticky="ew", padx=S.PAD, pady=(2, 0))

    def _insp_actions(self, row: int, buttons):
        frame = ctk.CTkFrame(self.insp_body, fg_color="transparent")
        frame.grid(row=row, column=0, sticky="ew", padx=S.PAD, pady=12)
        col = 0
        spacer_done = False
        for text, cmd, style in buttons:
            if style in ("more", "look") and not spacer_done:
                frame.grid_columnconfigure(col, weight=1)
                col += 1
                spacer_done = True
            if style == "more":
                btn = IconButton(frame, self.icons, "ellipsis", None, "Plus d’actions")
                btn.configure(command=lambda b=btn, c=cmd: c(b))
                btn.grid(row=0, column=col, padx=(2, 0))
            elif style == "look":
                IconButton(frame, self.icons, "eye", cmd, "Coup d’œil (Espace)").grid(
                    row=0, column=col, padx=(2, 0))
            else:
                pill(frame, text, cmd, style).grid(row=0, column=col, sticky="w",
                                                   padx=(0 if col == 0 else S.GAP, 0))
            col += 1

    def _insp_info(self, row: int, rows):
        frame = ctk.CTkFrame(self.insp_body, fg_color="transparent")
        frame.grid(row=row, column=0, sticky="new", padx=S.PAD, pady=(0, S.PAD))
        frame.grid_columnconfigure(1, weight=1)
        separator(frame).grid(row=0, column=0, columnspan=3, sticky="ew", pady=(0, 10))
        labels = {}
        for r, (label, value, copy_text) in enumerate(rows, start=1):
            ctk.CTkLabel(frame, text=label, font=F.small, text_color=C.TEXT_3, anchor="w", width=76).grid(
                row=r, column=0, sticky="w", pady=2)
            val = self._wrap(ctk.CTkLabel(frame, text=value, font=F.small, text_color=C.TEXT, anchor="w",
                                          justify="left"), 2 * S.PAD + 76 + 30)
            val.grid(row=r, column=1, sticky="ew", pady=2)
            labels[label] = val
            if copy_text:
                IconButton(frame, self.icons, "copy", lambda t=copy_text: self._copy(t, "Chemin copié"),
                           "Copier", kind="small", color=C.TEXT_3).grid(row=r, column=2, sticky="e")
        return labels

    def _inspector_file(self, it: dict):
        box = self._preview_box(0, grow=True)
        view = PreviewView(self, box, icon_size=72)
        self._insp_header(1, it["name"], f"{it['kind']} · {format_size(it['size'])}")
        self._insp_actions(3, [
            ("Ouvrir", lambda: self.open_item(it), "primary"),
            ("Télécharger", lambda: self.download_items([it]), "secondary"),
            ("", self.toggle_quicklook, "look"),
            ("", lambda btn: self._more_menu(btn, [it]), "more"),
        ])
        path = f"s3://{self.bucket}/{it['key']}"
        size = it["size"] or 0
        labels = self._insp_info(4, [
            ("Taille", f"{format_size(size)} ({format_count(size)} octets)" if size >= 1024 else format_size(size), None),
            ("Modifié", format_date(it["modified"]), None),
            ("Contenu", "…", None),
            ("Stockage", it.get("storage") or "STANDARD", None),
            ("Chemin", path, path),
        ])
        self._load_preview(it, view, labels["Contenu"])

    def _inspector_folder(self, it: dict):
        box = self._preview_box(0, grow=False)
        PreviewView(self, box, icon_size=80).icon("folder")
        self._insp_header(1, it["name"], "Dossier")
        self._insp_actions(3, [
            ("Ouvrir", lambda: self.open_item(it), "primary"),
            ("Télécharger", lambda: self.download_items([it]), "secondary"),
            ("", lambda btn: self._more_menu(btn, [it]), "more"),
        ])
        path = f"s3://{self.bucket}/{it['key']}"
        labels = self._insp_info(4, [("Contenu", "", None), ("Chemin", path, path)])
        holder = labels["Contenu"]
        info = holder.grid_info()
        holder.grid_remove()
        link = ctk.CTkButton(holder.master, text="Calculer la taille", font=F.small, text_color=C.ACCENT,
                             fg_color="transparent", hover_color=C.HOVER, height=20, width=10,
                             anchor="w", corner_radius=4, border_spacing=0)
        link.grid(row=info["row"], column=info["column"], sticky="w", pady=2)
        link.configure(command=lambda: self._compute_folder_size(it, holder, link))

    def _inspector_multi(self, items):
        box = self._preview_box(0, grow=False)
        stack = ctk.CTkFrame(box, fg_color="transparent")
        stack.place(relx=0.5, rely=0.5, anchor="center")
        for it in items[:3]:
            ctk.CTkLabel(stack, text="", image=self.icons.ctk(it["icon"], 52)).pack(side="left", padx=3)
        n_f = sum(1 for it in items if it["type"] == "folder")
        n_files = len(items) - n_f
        size = sum(it["size"] or 0 for it in items)
        parts = []
        if n_f:
            parts.append(plural(n_f, "dossier"))
        if n_files:
            parts.append(plural(n_files, "fichier") + f" ({format_size(size)})")
        self._insp_header(1, f"{format_count(len(items))} éléments sélectionnés", " · ".join(parts))
        self._insp_actions(3, [
            ("Télécharger", lambda: self.download_items(items), "primary"),
            ("Supprimer", lambda: self.delete_items(items), "danger_soft"),
        ])

    def _more_menu(self, button, items):
        it = items[0]
        entries = [("Copier le chemin S3",
                    lambda: self._copy(f"s3://{self.bucket}/{it['key']}", "Chemin copié"))]
        if it["type"] == "file":
            entries.append(("Copier un lien de partage (7 jours)", lambda: self.copy_share_link(it)))
            entries.append(("Renommer…", lambda: self.rename_file(it)))
        entries += [None, ("Supprimer…", lambda: self.delete_items(items))]
        self._popup_under(button, entries)

    def _compute_folder_size(self, it, label, link):
        link.destroy()
        label.grid()
        label.configure(text="Calcul…", text_color=C.TEXT_3)
        token = self._preview_token
        client, bucket = self.client, self.bucket

        def set_text(text):
            if token == self._preview_token and label.winfo_exists():
                label.configure(text=text, text_color=C.TEXT)

        def worker():
            count, total = 0, 0
            try:
                for page in client.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix=it["key"]):
                    if token != self._preview_token:
                        return
                    for o in page.get("Contents", []):
                        count += 1
                        total += o.get("Size", 0)
                    self.post(set_text, f"{plural(count, 'objet')} · {format_size(total)}…")
                self.post(set_text, f"{plural(count, 'objet')} · {format_size(total)}")
            except Exception as exc:
                self.post(set_text, friendly_error(exc))

        threading.Thread(target=worker, daemon=True).start()

    # ─────────────────────────────────────────────────────────────────────
    #  Actions
    # ─────────────────────────────────────────────────────────────────────

    def _require_bucket(self) -> bool:
        if self.client and self.bucket:
            return True
        self.toast.show("Choisissez d’abord un compte et un bucket", "error")
        return False

    def open_selection(self):
        items = self.selected_items()
        if len(items) == 1:
            self.open_item(items[0])
        elif items:
            for it in [it for it in items if it["type"] == "file"][:10]:
                self.open_item(it)

    def open_item(self, it: dict):
        if it["type"] == "folder":
            self._close_quicklook()
            self.navigate(self.bucket, it["key"])
            return
        client, bucket, key = self.client, self.bucket, it["key"]
        folder = os.path.join(self._temp_root, uuid.uuid4().hex[:8])
        local = os.path.join(folder, os.path.basename(key) or "fichier")

        def job(task, report):
            os.makedirs(folder, exist_ok=True)
            client.download_file(bucket, key, local, Config=TRANSFER_CONFIG,
                                 Callback=TransferProgress(task, report, it["size"] or 0, "Téléchargé"))
            return "Ouvert"

        def done(task):
            if task.status == "done":
                self._open_local(local)

        self.toast.show(f"Ouverture de « {ellipsize(it['name'], 50)} »…")
        self._submit(Task(f"Ouvrir « {it['name']} »", job, on_done=done, success_toast=False),
                     reveal=(it["size"] or 0) > 20 * 1024 * 1024)

    def _open_local(self, path: str):
        try:
            if IS_MAC:
                subprocess.Popen(["open", path])
            elif IS_WIN:
                os.startfile(path)  # type: ignore[attr-defined]
            else:
                subprocess.Popen(["xdg-open", path])
        except Exception as exc:
            self.toast.show(f"Impossible d’ouvrir le fichier : {exc}", "error")

    def copy_paths(self):
        items = self.selected_items()
        if items:
            self._copy("\n".join(f"s3://{self.bucket}/{it['key']}" for it in items),
                       "Chemin copié" if len(items) == 1 else f"{len(items)} chemins copiés")

    def copy_share_link(self, it: dict):
        try:
            url = self.client.generate_presigned_url(
                "get_object", Params={"Bucket": self.bucket, "Key": it["key"]}, ExpiresIn=SHARE_LINK_SECONDS)
            self._copy(url, "Lien de partage copié · valable 7 jours")
        except Exception as exc:
            self.toast.show(friendly_error(exc), "error")

    def _submit(self, task: Task, reveal: bool = False):
        user_done = task.on_done

        def on_done(t):
            if user_done:
                user_done(t)
            if t.status == "error":
                self.toast.show(f"{t.label} : {t.detail}", "error", 4500)
            elif t.status == "done" and t.success_toast:
                self.toast.show(t.detail, "success")

        task.on_done = on_done
        self.tasks.submit(task)
        self._update_activity_button()
        if reveal:
            self.toggle_activity(True)

    def _after_change(self, bucket: str, select_keys=None):
        if bucket == self.bucket:
            keys = select_keys if select_keys is not None else [it["key"] for it in self.selected_items()]
            self.load_listing(select_keys=keys, scroll=self.tree.yview()[0], quiet=True)

    # --- Nouveau dossier --------------------------------------------------------------
    def new_folder(self):
        if not self._require_bucket():
            return
        existing = {it["name"] for it in self.items}
        base, n = "Nouveau dossier", 2
        name = base
        while name in existing:
            name, n = f"{base} {n}", n + 1
        name = Sheet.ask(self, self.icons, title="Nouveau dossier",
                         message=f"Dans s3://{self.bucket}/{self.prefix}", primary="Créer",
                         entry_value=name, icon="folder_plus")
        if not name:
            return
        if "/" in name:
            self.toast.show("Le nom ne peut pas contenir « / »", "error")
            return
        if name in existing:
            self.toast.show("Un élément porte déjà ce nom", "error")
            return
        client, bucket, key = self.client, self.bucket, f"{self.prefix}{name}/"

        def job(task, report):
            client.put_object(Bucket=bucket, Key=key, Body=b"")
            return f"Dossier « {name} » créé"

        self._submit(Task(f"Créer « {name} »", job, on_done=lambda t: self._after_change(bucket, [key])))

    # --- Renommer -----------------------------------------------------------------------
    def rename_file(self, it: dict):
        new = Sheet.ask(self, self.icons, title="Renommer", primary="Renommer", entry_value=it["name"],
                        entry_select_stem=True, icon="pencil")
        if not new or new == it["name"]:
            return
        if "/" in new:
            self.toast.show("Le nom ne peut pas contenir « / »", "error")
            return
        if any(x["name"] == new for x in self.items):
            ok = Sheet.ask(self, self.icons, title=f"Remplacer « {new} » ?",
                           message="Un fichier porte déjà ce nom à cet emplacement.",
                           primary="Remplacer", destructive=True, icon="alert")
            if not ok:
                return
        client, bucket = self.client, self.bucket
        src, dst = it["key"], it["key"][: len(it["key"]) - len(it["name"])] + new

        def job(task, report):
            report("Copie…", None)
            client.copy({"Bucket": bucket, "Key": src}, bucket, dst, Config=TRANSFER_CONFIG)
            report("Suppression de l’original…", None)
            client.delete_object(Bucket=bucket, Key=src)
            return f"Renommé en « {new} »"

        self._submit(Task(f"Renommer « {it['name']} »", job,
                          on_done=lambda t: self._after_change(bucket, [dst])))

    # --- Suppression -------------------------------------------------------------------
    def delete_selection(self):
        items = self.selected_items()
        if items:
            self.delete_items(items)

    def delete_items(self, items: list[dict]):
        if not self._require_bucket() or not items:
            return
        if len(items) == 1:
            it = items[0]
            if it["type"] == "folder":
                title = f"Supprimer le dossier « {it['name']} » ?"
                msg = "Le dossier et tout son contenu seront supprimés définitivement."
            else:
                title = f"Supprimer « {it['name']} » ?"
                msg = "Le fichier sera supprimé définitivement."
        else:
            n_f = sum(1 for it in items if it["type"] == "folder")
            title = f"Supprimer {format_count(len(items))} éléments ?"
            msg = "Ces éléments seront supprimés définitivement."
            if n_f:
                msg = f"Dont {plural(n_f, 'dossier')} avec tout leur contenu. Cette action est irréversible."
        if not Sheet.ask(self, self.icons, title=title, message=msg, primary="Supprimer",
                         destructive=True, icon="trash"):
            return

        client, bucket = self.client, self.bucket
        items = [dict(it) for it in items]
        label = f"Supprimer « {items[0]['name']} »" if len(items) == 1 else f"Supprimer {len(items)} éléments"

        def job(task, report):
            keys = []
            for it in items:
                if it["type"] == "file":
                    keys.append(it["key"])
                    continue
                report(f"Inventaire de « {it['name']} »…", None)
                for page in client.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix=it["key"]):
                    task.check()
                    keys.extend(o["Key"] for o in page.get("Contents", []))
            total = len(keys)
            if not total:
                return "Rien à supprimer"
            state = {"deleted": 0, "errors": []}
            lock = threading.Lock()

            def delete_batch(batch):
                task.check()
                errs = []
                try:
                    resp = client.delete_objects(
                        Bucket=bucket, Delete={"Objects": [{"Key": k} for k in batch], "Quiet": True})
                    errs = resp.get("Errors", [])
                except Exception:
                    for k in batch:
                        task.check()
                        try:
                            client.delete_object(Bucket=bucket, Key=k)
                        except Exception as exc:
                            errs.append({"Key": k, "Message": friendly_error(exc)})
                with lock:
                    state["deleted"] += len(batch) - len(errs)
                    state["errors"].extend(errs)
                    done = state["deleted"] + len(state["errors"])
                report(f"{format_count(state['deleted'])} sur {format_count(total)} supprimés", done / total)

            batches = [keys[i:i + 1000] for i in range(0, total, 1000)]
            with ThreadPoolExecutor(max_workers=MAX_WORKERS) as pool:
                list(pool.map(delete_batch, batches))
            if state["errors"]:
                first = state["errors"][0]
                raise RuntimeError(
                    f"{format_count(state['deleted'])} supprimé(s), {len(state['errors'])} échec(s) — "
                    f"{first.get('Key')} : {first.get('Message') or first.get('Code')}")
            return f"{plural(state['deleted'], 'élément')} supprimé" + ("s" if state["deleted"] > 1 else "")

        def done(task):
            if bucket != self.bucket:
                return
            for it in items:
                if it["type"] == "folder" and self.prefix.startswith(it["key"]):
                    parts = it["key"].rstrip("/").split("/")
                    self.navigate(bucket, "/".join(parts[:-1]) + "/" if len(parts) > 1 else "")
                    return
            self._after_change(bucket, select_keys=[])

        big = any(it["type"] == "folder" for it in items) or len(items) > 20
        self._submit(Task(label, job, on_done=done), reveal=big)

    # --- Téléchargement ----------------------------------------------------------------
    def download_selection(self):
        items = self.selected_items()
        if items:
            self.download_items(items)
        else:
            self.toast.show("Sélectionnez au moins un élément")

    def download_items(self, items: list[dict]):
        if not self._require_bucket() or not items:
            return
        client, bucket = self.client, self.bucket
        if len(items) == 1 and items[0]["type"] == "file":
            it = items[0]
            dest = filedialog.asksaveasfilename(parent=self, title="Enregistrer sous", initialfile=it["name"])
            if not dest:
                return

            def job(task, report):
                client.download_file(bucket, it["key"], dest, Config=TRANSFER_CONFIG,
                                     Callback=TransferProgress(task, report, it["size"] or 0, "Téléchargé"))
                return f"« {os.path.basename(dest)} » téléchargé"

            self._submit(Task(f"Télécharger « {it['name']} »", job), reveal=True)
            return

        dest_dir = filedialog.askdirectory(parent=self, title="Choisir le dossier de destination")
        if not dest_dir:
            return
        items = [dict(it) for it in items]
        prefix = self.prefix

        def job(task, report):
            plan = []
            for it in items:
                if it["type"] == "file":
                    rel = safe_relpath(it["name"])
                    if rel:
                        plan.append((it["key"], os.path.join(dest_dir, rel), it["size"] or 0))
                    continue
                report(f"Inventaire de « {it['name']} »…", None)
                for page in client.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix=it["key"]):
                    task.check()
                    for o in page.get("Contents", []):
                        if o["Key"].endswith("/"):
                            continue
                        rel = safe_relpath(o["Key"][len(prefix):])
                        if rel:
                            plan.append((o["Key"], os.path.join(dest_dir, rel), o.get("Size", 0)))
            total = sum(p[2] for p in plan)
            progress = TransferProgress(task, report, total, "Téléchargé")
            for key, local, _size in plan:
                task.check()
                os.makedirs(os.path.dirname(local), exist_ok=True)
                client.download_file(bucket, key, local, Config=TRANSFER_CONFIG, Callback=progress)
            return f"{plural(len(plan), 'fichier')} téléchargé" + ("s" if len(plan) > 1 else "")

        label = f"Télécharger « {items[0]['name']} »" if len(items) == 1 else f"Télécharger {len(items)} éléments"
        self._submit(Task(label, job), reveal=True)

    # --- Import ----------------------------------------------------------------------
    def upload_dialog(self):
        if not self._require_bucket():
            return
        paths = filedialog.askopenfilenames(parent=self, title="Importer des fichiers")
        if paths:
            self.upload_paths(list(paths))

    def upload_folder_dialog(self):
        if not self._require_bucket():
            return
        path = filedialog.askdirectory(parent=self, title="Importer un dossier")
        if path:
            self.upload_paths([path])

    def upload_paths(self, paths: list[str]):
        if not self._require_bucket():
            return
        client, bucket, prefix = self.client, self.bucket, self.prefix
        existing = {it["name"].rstrip("/") for it in self.items}
        conflicts = [os.path.basename(p.rstrip("/\\")) for p in paths
                     if os.path.basename(p.rstrip("/\\")) in existing]
        if conflicts:
            names = ", ".join(f"« {c} »" for c in conflicts[:3]) + ("…" if len(conflicts) > 3 else "")
            ok = Sheet.ask(self, self.icons,
                           title=f"{plural(len(conflicts), 'élément')} existe"
                                 + ("nt" if len(conflicts) > 1 else "") + " déjà",
                           message=f"{names} sera remplacé." if len(conflicts) == 1 else f"{names} seront remplacés.",
                           primary="Remplacer", destructive=True, icon="alert")
            if not ok:
                return

        def job(task, report):
            plan = []
            for p in paths:
                p = p.rstrip("/\\") or p
                if os.path.isdir(p):
                    base = os.path.basename(p)
                    for root, dirs, files in os.walk(p):
                        dirs[:] = [d for d in dirs if not d.startswith(".")]
                        for f in files:
                            if f in (".DS_Store", "Thumbs.db", "desktop.ini"):
                                continue
                            local = os.path.join(root, f)
                            rel = os.path.relpath(local, p).replace(os.sep, "/")
                            plan.append((local, f"{prefix}{base}/{rel}", os.path.getsize(local)))
                elif os.path.isfile(p):
                    plan.append((p, f"{prefix}{os.path.basename(p)}", os.path.getsize(p)))
            if not plan:
                return "Rien à importer"
            total = sum(x[2] for x in plan)
            progress = TransferProgress(task, report, total, "Importé")
            for local, key, _size in plan:
                task.check()
                client.upload_file(local, bucket, key, Config=TRANSFER_CONFIG, Callback=progress)
            return f"{plural(len(plan), 'fichier')} importé" + ("s" if len(plan) > 1 else "")

        names = [os.path.basename(p.rstrip("/\\")) for p in paths]
        label = f"Importer « {names[0]} »" if len(names) == 1 else f"Importer {len(names)} éléments"
        new_keys = [prefix + n + ("/" if os.path.isdir(p) else "") for p, n in zip(paths, names)]
        self._submit(Task(label, job, on_done=lambda t: self._after_change(bucket, new_keys)), reveal=True)

    # ─────────────────────────────────────────────────────────────────────
    #  Fermeture
    # ─────────────────────────────────────────────────────────────────────

    def _on_close(self):
        n = self.tasks.active_count()
        if n:
            ok = Sheet.ask(self, self.icons, title="Quitter l’Explorateur S3 ?",
                           message=f"{plural(n, 'tâche')} en cours ser" + ("ont" if n > 1 else "a")
                                   + " interrompue" + ("s." if n > 1 else "."),
                           primary="Quitter", destructive=True, icon="alert")
            if not ok:
                return
        try:
            previous = self.store.data.get("ui", {})
            zoomed = IS_WIN and self.state() == "zoomed"
            self.store.data["ui"] = {
                "geometry": previous.get("geometry") if zoomed else self.geometry(),
                "zoomed": zoomed, "inspector": self.inspector_pref, "sidebar": self.sidebar_pref,
                "sidebar_w": self.sidebar_w, "inspector_w": self.inspector_w, "theme": C.mode}
            self.store.save()
        except Exception:
            pass
        self._closing = True
        self.tasks.shutdown()
        shutil.rmtree(self._temp_root, ignore_errors=True)
        self.destroy()


if __name__ == "__main__":
    app = S3ExplorerApp()
    app.mainloop()
