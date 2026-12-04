from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path
from typing import Optional

IS_FROZEN = bool(getattr(sys, "frozen", False))
SOURCE_ROOT = Path(__file__).resolve().parents[2]


def _is_dir_writable(directory: Path) -> bool:
    try:
        if not directory.is_dir():
            return False
        probe = directory / f".tcipa_write_probe_{os.getpid()}"
        probe.write_text("", encoding="utf-8")
        probe.unlink()
        return True
    except OSError:
        return False


def _find_macos_app_bundle(path: Path) -> Optional[Path]:
    for parent in path.parents:
        if parent.name.endswith(".app"):
            return parent
    return None


def resolve_frozen_runtime_dir() -> Path:
    env_dir = os.environ.get("TCIPA_DATA_DIR", "").strip()
    if env_dir:
        return Path(env_dir).expanduser().resolve()

    exe_path = Path(sys.executable).resolve()
    exe_dir = exe_path.parent
    exe_posix = exe_dir.as_posix()
    exe_lower = exe_posix.lower()

    if ".app/Contents/MacOS" in exe_posix:
        bundle = _find_macos_app_bundle(exe_path)
        if bundle is not None:
            sibling_parent = bundle.parent
            sp_posix = sibling_parent.as_posix()
            if (
                not sp_posix.startswith(("/Applications", "/System/"))
                and "AppTranslocation" not in sp_posix
                and _is_dir_writable(sibling_parent)
            ):
                return sibling_parent / "TCIPA-Web_data"
        return Path.home() / "TCIPA-Web" / "user_data"

    if (
        exe_posix.startswith(("/opt/", "/usr/"))
        or "/program files/" in exe_lower
        or "/program files (x86)/" in exe_lower
        or not _is_dir_writable(exe_dir)
    ):
        return Path.home() / "TCIPA-Web" / "user_data"

    return exe_dir / "user_data"


def resolve_runtime_data_dir() -> Path:
    env_dir = os.environ.get("TCIPA_DATA_DIR", "").strip()
    if env_dir:
        return Path(env_dir).expanduser().resolve()
    if IS_FROZEN:
        return resolve_frozen_runtime_dir()
    return SOURCE_ROOT / "user_data"


def migrate_legacy_data_dir(data_dir: Path) -> list[str]:
    """One-time safe migration from flat legacy config.ini / data/ into user_data/."""
    if data_dir.name != "user_data":
        return []
    legacy_root = data_dir.parent
    if not legacy_root.is_dir():
        return []

    migrated: list[str] = []
    candidates = (("config.ini", False), ("data", True))
    for name, is_dir in candidates:
        src = legacy_root / name
        dst = data_dir / name
        if dst.exists():
            continue
        if is_dir:
            if not src.is_dir():
                continue
            try:
                has_items = any(src.iterdir())
            except OSError:
                continue
            if not has_items:
                continue
        else:
            if not src.is_file():
                continue
        try:
            data_dir.mkdir(parents=True, exist_ok=True)
            shutil.move(str(src), str(dst))
            migrated.append(name)
        except OSError:
            continue
    return migrated


if IS_FROZEN:
    BUNDLE_DIR = Path(getattr(sys, "_MEIPASS", Path(sys.executable).resolve().parent))
else:
    BUNDLE_DIR = SOURCE_ROOT

APP_ROOT = resolve_runtime_data_dir()
_migrated = migrate_legacy_data_dir(APP_ROOT)
if _migrated:
    print(
        f"[TCIPA-Web] Migrated legacy data ({', '.join(_migrated)}) into {APP_ROOT}",
        flush=True,
    )

LEGACY_TCIPA_ROOT = SOURCE_ROOT.parent / "PsychoPy4TCIPA"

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
