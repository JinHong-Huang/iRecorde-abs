from __future__ import annotations

import sys
from dataclasses import dataclass
from pathlib import Path

from .paths import DATA_DIR, RULE_IMAGE, SYMBOL_TABLE, SYMBOL_TYPES, figure_path


@dataclass(frozen=True)
class PreflightResult:
    python_version: str
    psychopy_version: str
    data_dir: Path


def check_resources() -> list[Path]:
    required = [RULE_IMAGE, SYMBOL_TABLE]
    required.extend(figure_path(kind, symbol_id) for kind in SYMBOL_TYPES for symbol_id in range(10))
    return [path for path in required if not path.is_file() or path.stat().st_size == 0]


def check_environment() -> PreflightResult:
    if sys.version_info[:2] != (3, 11):
        raise RuntimeError(f"TCIPA PoC requires Python 3.11; found {sys.version.split()[0]}")
    try:
        import psychopy
    except ImportError as error:
        raise RuntimeError("PsychoPy is not installed in this Python environment") from error
    missing = check_resources()
    if missing:
        raise RuntimeError("Missing or empty resources:\n" + "\n".join(map(str, missing)))
    DATA_DIR.mkdir(exist_ok=True)
    probe = DATA_DIR / ".write_probe"
    try:
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
    except OSError as error:
        raise RuntimeError(f"Data directory is not writable: {DATA_DIR}") from error
    return PreflightResult(sys.version.split()[0], psychopy.__version__, DATA_DIR)
