from pathlib import Path
import sys


PROJECT_ROOT = Path(__file__).resolve().parents[1]
LEGACY_ROOT = PROJECT_ROOT.parent
FROZEN = getattr(sys, "frozen", False)
RUNTIME_ROOT = Path(sys.executable).resolve().parent if FROZEN else PROJECT_ROOT


def _prefer_project_copy(relative_path: str) -> Path:
    """Prefer a self-contained deployment, while retaining the legacy checkout layout."""
    project_copy = PROJECT_ROOT / relative_path
    if project_copy.exists():
        return project_copy
    return LEGACY_ROOT / relative_path


CONFIG_FILE = RUNTIME_ROOT / "config.ini" if FROZEN else _prefer_project_copy("config.ini")
FIGURE_DIR = PROJECT_ROOT / "figure"
RULE_IMAGE = FIGURE_DIR / "rule.png"
SYMBOL_TABLE = _prefer_project_copy("SZU-SymbolTable-3G808.txt")
DATA_DIR = RUNTIME_ROOT / "data"
SYMBOL_TYPES = ("3G-808", "cauc", "cvam", "cistercian")


def figure_path(symbol_type: str, symbol_id: int) -> Path:
    directory = FIGURE_DIR / "cistercian" if symbol_type == "cistercian" else FIGURE_DIR
    return directory / f"{symbol_type}-S{symbol_id}.png"
