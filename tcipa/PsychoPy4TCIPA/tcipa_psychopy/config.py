from __future__ import annotations

import configparser
import os
import warnings
from dataclasses import dataclass
from pathlib import Path

from .paths import SYMBOL_TYPES


VALID_ROWS = (4, 6, 8, 10)
VALID_COLUMNS = (10, 15, 20, 25)
VALID_FIGURE_COUNTS = (3, 4, 5, 6, 7, 8)
VALID_DIFFICULTIES = ("EASY", "HARD")
VALID_SEQUENCE_SOURCES = ("SIMULATOR", "EXAMINE")
VALID_DURATIONS = (300, 600, 900, 1200, 1800)
VALID_INPUT_MODES = ("KEYBOARD", "BUTTON")
VALID_BUTTON_LAYOUTS = ("ROW", "TRIANGLE")
VALID_HURST_FIT_METHODS = ("L1", "L2")


@dataclass(frozen=True)
class PocConfig:
    rows: int = 10
    columns: int = 25
    symbol_type: str = "cauc"
    seed: int | None = None

    def validate(self) -> None:
        if self.rows not in VALID_ROWS:
            raise ValueError(f"rows must be one of {VALID_ROWS}, got {self.rows}")
        if self.columns not in VALID_COLUMNS:
            raise ValueError(f"columns must be one of {VALID_COLUMNS}, got {self.columns}")
        if self.symbol_type not in SYMBOL_TYPES:
            raise ValueError(f"symbol_type must be one of {SYMBOL_TYPES}, got {self.symbol_type!r}")


@dataclass(frozen=True)
class SessionConfig:
    """The sole configuration source used by the experiment core."""

    rows: int = 6
    columns: int = 20
    symbol_type: str = "cauc"
    figure_count: int = 8
    difficulty: str = "EASY"
    sequence_source: str = "SIMULATOR"
    duration_seconds: int = 900
    seed: int | None = None
    input_mode: str = "KEYBOARD"
    hurst_fit_method: str = "L2"
    monitor_enabled: bool = False
    button_layout: str = "ROW"

    def validate(self) -> None:
        if self.button_layout not in VALID_BUTTON_LAYOUTS:
            raise ValueError(f"button_layout must be one of {VALID_BUTTON_LAYOUTS}, got {self.button_layout!r}")
        if not isinstance(self.monitor_enabled, bool):
            raise ValueError("monitor_enabled must be a boolean")
        if self.hurst_fit_method not in VALID_HURST_FIT_METHODS:
            raise ValueError(f"hurst_fit_method must be one of {VALID_HURST_FIT_METHODS}, got {self.hurst_fit_method!r}")
        if self.input_mode not in VALID_INPUT_MODES:
            raise ValueError(f"input_mode must be one of {VALID_INPUT_MODES}, got {self.input_mode!r}")
        if self.rows not in VALID_ROWS:
            raise ValueError(f"rows must be one of {VALID_ROWS}, got {self.rows}")
        if self.columns not in VALID_COLUMNS:
            raise ValueError(f"columns must be one of {VALID_COLUMNS}, got {self.columns}")
        if self.symbol_type not in SYMBOL_TYPES:
            raise ValueError(f"symbol_type must be one of {SYMBOL_TYPES}, got {self.symbol_type!r}")
        if self.figure_count not in VALID_FIGURE_COUNTS:
            raise ValueError(f"figure_count must be one of {VALID_FIGURE_COUNTS}, got {self.figure_count}")
        if self.difficulty not in VALID_DIFFICULTIES:
            raise ValueError(f"difficulty must be one of {VALID_DIFFICULTIES}, got {self.difficulty!r}")
        if self.sequence_source not in VALID_SEQUENCE_SOURCES:
            raise ValueError(
                f"sequence_source must be one of {VALID_SEQUENCE_SOURCES}, got {self.sequence_source!r}"
            )
        if not isinstance(self.duration_seconds, int) or self.duration_seconds <= 0:
            raise ValueError(f"duration_seconds must be a positive integer, got {self.duration_seconds}")

    @classmethod
    def from_legacy_ini(cls, path: Path) -> "SessionConfig":
        parser = configparser.ConfigParser()
        if not parser.read(path, encoding="utf-8"):
            raise ValueError(f"Cannot read legacy configuration: {path}")
        if "General" not in parser:
            raise ValueError("Legacy configuration has no [General] section")
        values = parser["General"]
        mode = values.get("QUIZ_MODE", "TIME").strip().upper()
        if mode == "FATIGUE":
            warnings.warn(
                "Legacy QUIZ_MODE=FATIGUE is migrated to time-limited mode.",
                UserWarning,
                stacklevel=2,
            )
        config = cls(
            rows=values.getint("ROW_VALUE", fallback=6),
            columns=values.getint("COLUMN_VALUE", fallback=20),
            symbol_type=values.get("TYPE_VALUE", "cauc").strip(),
            figure_count=values.getint("FIG_NUM", fallback=8),
            difficulty=values.get("DIFFICULTY", "EASY").strip().upper(),
            sequence_source=values.get("QUIZ_TYPE", "SIMULATOR").strip().upper(),
            duration_seconds=values.getint("TIME", fallback=900),
            input_mode=values.get("INPUT_MODE", "KEYBOARD").strip().upper(),
            button_layout=values.get("BUTTON_LAYOUT", "ROW").strip().upper(),
            hurst_fit_method=values.get("HURST_FIT_METHOD", "L2").strip().upper(),
            monitor_enabled=values.getboolean("MONITOR_ENABLED", fallback=False),
        )
        config.validate()
        return config

    def save_ini(self, path: Path) -> None:
        """Persist only validated, non-secret experiment settings atomically."""
        self.validate()
        parser = configparser.ConfigParser()
        parser["General"] = {
            "COLUMN_VALUE": str(self.columns),
            "DIFFICULTY": self.difficulty,
            "QUIZ_MODE": "TIME",
            "QUIZ_TYPE": self.sequence_source,
            "ROW_VALUE": str(self.rows),
            "TIME": str(self.duration_seconds),
            "TYPE_VALUE": self.symbol_type,
            "FIG_NUM": str(self.figure_count),
            "INPUT_MODE": self.input_mode,
            "BUTTON_LAYOUT": self.button_layout,
            "HURST_FIT_METHOD": self.hurst_fit_method,
            "MONITOR_ENABLED": str(self.monitor_enabled),
        }
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(path.suffix + ".tmp")
        with temporary.open("w", encoding="utf-8", newline="") as handle:
            parser.write(handle)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)

    @classmethod
    def restore_defaults(cls, path: Path) -> "SessionConfig":
        config = cls()
        config.save_ini(path)
        return config
