from __future__ import annotations

import os
import sys
from pathlib import Path

IS_FROZEN = bool(getattr(sys, "frozen", False))


def resolve_frozen_runtime_dir() -> Path:
    env_dir = os.environ.get("TCIPA_DATA_DIR", "").strip()
    if env_dir:
        return Path(env_dir).expanduser().resolve()
    exe_dir = Path(sys.executable).resolve().parent
    exe_posix = exe_dir.as_posix()
    if (
        exe_posix.startswith(("/opt/", "/usr/"))
        or ".app/Contents/MacOS" in exe_posix
        or not os.access(exe_dir, os.W_OK)
    ):
        return Path.home() / "TCIPA-Web"
    return exe_dir


if IS_FROZEN:
    BUNDLE_DIR = Path(getattr(sys, "_MEIPASS", Path(sys.executable).resolve().parent))
    APP_ROOT = resolve_frozen_runtime_dir()
else:
    APP_ROOT = Path(__file__).resolve().parents[2]
    BUNDLE_DIR = APP_ROOT

LEGACY_TCIPA_ROOT = APP_ROOT.parent / "PsychoPy4TCIPA"

CONFIG_FILE = APP_ROOT / "config.ini"
DATA_DIR = APP_ROOT / "data"

_LOCAL_FIGURE_DIR = BUNDLE_DIR / "assets" / "figure"
FIGURE_DIR = (
    _LOCAL_FIGURE_DIR
    if _LOCAL_FIGURE_DIR.is_dir()
    else (LEGACY_TCIPA_ROOT / "figure")
)

_LOCAL_SYMBOL_TABLE = BUNDLE_DIR / "assets" / "SZU-SymbolTable-3G808.txt"
SYMBOL_TABLE = (
    _LOCAL_SYMBOL_TABLE
    if _LOCAL_SYMBOL_TABLE.is_file()
    else (LEGACY_TCIPA_ROOT / "SZU-SymbolTable-3G808.txt")
)

RULE_IMAGE = FIGURE_DIR / "rule.png"
SYMBOL_TYPES = ("3G-808", "cauc", "cvam", "cistercian")


def figure_path(symbol_type: str, symbol_id: int) -> Path:
    directory = FIGURE_DIR / "cistercian" if symbol_type == "cistercian" else FIGURE_DIR
    return directory / f"{symbol_type}-S{symbol_id}.png"


def figure_url(symbol_type: str, symbol_id: int) -> str:
    if symbol_type == "cistercian":
        return f"/assets/figures/cistercian/cistercian-S{symbol_id}.png"
    return f"/assets/figures/{symbol_type}-S{symbol_id}.png"
