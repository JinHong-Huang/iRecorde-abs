from __future__ import annotations

import configparser
import os
from dataclasses import asdict, dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, Optional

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
VALID_TRIGGER_MODES = ("off", "wireless", "wired", "http_relay")
VALID_TRIGGER_STRATEGIES = ("stimulus", "response", "both")

DEFAULT_TRIGGER_CODES: dict[str, int] = {
    "start": 1,
    "new_page": 2,
    "complete": 250,
    "abort": 251,
    "stim_I": 10,
    "stim_Y": 11,
    "stim_N": 12,
    "resp_ok_I": 21,
    "resp_ok_Y": 22,
    "resp_ok_N": 23,
    "resp_err_I": 31,
    "resp_err_Y": 32,
    "resp_err_N": 33,
}


class SessionState(str, Enum):
    IDLE = "idle"
    INSTRUCTIONS = "instructions"
    ACTIVE = "active"
    COMPLETED = "completed"
    ABORTED = "aborted"


@dataclass(frozen=True)
class Participant:
    participant_id: str
    name: str = ""
    age: Optional[int] = None
    gender: str = ""
    identity_type: str = ""
    infection_history: str = ""
    vision: str = ""


@dataclass(frozen=True)
class RowRule:
    targets: tuple[int, int]
    special: int


@dataclass(frozen=True)
class Page:
    number: int
    symbols: tuple[int, ...]
    rules: tuple[RowRule, ...]
    rows: int
    columns: int

    def symbol_at(self, row: int, column: int) -> int:
        return self.symbols[row * self.columns + column]


@dataclass(frozen=True)
class TriggerConfig:
    mode: str = "off"  # off | wireless | wired | http_relay
    port: str = ""
    relay_url: str = "http://127.0.0.1:18080"
    strategy: str = "stimulus"  # stimulus | response | both
    min_interval_ms: int = 55
    codes: dict[str, int] = field(default_factory=lambda: dict(DEFAULT_TRIGGER_CODES))

    def __post_init__(self) -> None:
        merged_codes = dict(DEFAULT_TRIGGER_CODES)
        for k, v in (self.codes or {}).items():
            if k in merged_codes:
                merged_codes[k] = int(v)
        object.__setattr__(self, "codes", merged_codes)
        object.__setattr__(self, "mode", str(self.mode or "off").strip().lower())
        object.__setattr__(self, "port", str(self.port or "").strip())
        object.__setattr__(
            self, "relay_url", str(self.relay_url or "http://127.0.0.1:18080").strip()
        )
        object.__setattr__(
            self, "strategy", str(self.strategy or "stimulus").strip().lower()
        )
        object.__setattr__(self, "min_interval_ms", int(self.min_interval_ms))

    def validate(self) -> None:
        if self.mode not in VALID_TRIGGER_MODES:
            raise ValueError(
                f"trigger.mode must be one of {VALID_TRIGGER_MODES}, got {self.mode!r}"
            )
        if self.strategy not in VALID_TRIGGER_STRATEGIES:
            raise ValueError(
                f"trigger.strategy must be one of {VALID_TRIGGER_STRATEGIES}, got {self.strategy!r}"
            )
        if not 0 <= self.min_interval_ms <= 5000:
            raise ValueError("trigger.min_interval_ms must be between 0 and 5000")
        for key, code in self.codes.items():
            if not 1 <= code <= 255:
                raise ValueError(f"Trigger code {key}={code} must be in 1..255")
            if self.mode == "wireless" and code == 13:
                raise ValueError(
                    f"Trigger code 13 is reserved in wireless mode ({key}=13)"
                )

    @classmethod
    def from_dict(cls, data: Optional[dict[str, Any]]) -> "TriggerConfig":
        if not isinstance(data, dict):
            return cls()
        return cls(
            mode=data.get("mode", "off"),
            port=data.get("port", ""),
            relay_url=data.get("relay_url", "http://127.0.0.1:18080"),
            strategy=data.get("strategy", "stimulus"),
            min_interval_ms=int(data.get("min_interval_ms", 55)),
            codes=data.get("codes") or dict(DEFAULT_TRIGGER_CODES),
        )


@dataclass(frozen=True)
class SessionConfig:
    rows: int = 6
    columns: int = 20
    symbol_type: str = "cauc"
    figure_count: int = 8
    difficulty: str = "EASY"
    sequence_source: str = "SIMULATOR"
    duration_seconds: int = 900
    seed: Optional[int] = None
    input_mode: str = "KEYBOARD"
    hurst_fit_method: str = "L2"
    monitor_enabled: bool = True
    button_layout: str = "ROW"
    trigger: TriggerConfig = field(default_factory=TriggerConfig)

    def validate(self) -> None:
        if self.button_layout not in VALID_BUTTON_LAYOUTS:
            raise ValueError(
                f"button_layout must be one of {VALID_BUTTON_LAYOUTS}, got {self.button_layout!r}"
            )
        if not isinstance(self.monitor_enabled, bool):
            raise ValueError("monitor_enabled must be a boolean")
        if self.hurst_fit_method not in VALID_HURST_FIT_METHODS:
            raise ValueError(
                f"hurst_fit_method must be one of {VALID_HURST_FIT_METHODS}, got {self.hurst_fit_method!r}"
            )
        if self.input_mode not in VALID_INPUT_MODES:
            raise ValueError(
                f"input_mode must be one of {VALID_INPUT_MODES}, got {self.input_mode!r}"
            )
        if self.rows not in VALID_ROWS:
            raise ValueError(f"rows must be one of {VALID_ROWS}, got {self.rows}")
        if self.columns not in VALID_COLUMNS:
            raise ValueError(f"columns must be one of {VALID_COLUMNS}, got {self.columns}")
        if self.symbol_type not in SYMBOL_TYPES:
            raise ValueError(
                f"symbol_type must be one of {SYMBOL_TYPES}, got {self.symbol_type!r}"
            )
        if self.figure_count not in VALID_FIGURE_COUNTS:
            raise ValueError(
                f"figure_count must be one of {VALID_FIGURE_COUNTS}, got {self.figure_count}"
            )
        if self.difficulty not in VALID_DIFFICULTIES:
            raise ValueError(
                f"difficulty must be one of {VALID_DIFFICULTIES}, got {self.difficulty!r}"
            )
        if self.sequence_source not in VALID_SEQUENCE_SOURCES:
            raise ValueError(
                f"sequence_source must be one of {VALID_SEQUENCE_SOURCES}, got {self.sequence_source!r}"
            )
        if not isinstance(self.duration_seconds, int) or self.duration_seconds <= 0:
            raise ValueError(
                f"duration_seconds must be positive integer, got {self.duration_seconds}"
            )
        self.trigger.validate()

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Optional[dict[str, Any]]) -> "SessionConfig":
        if not isinstance(data, dict):
            return cls()
        seed_raw = data.get("seed")
        seed = None if seed_raw in (None, "") else int(seed_raw)
        cfg = cls(
            rows=int(data.get("rows", 6)),
            columns=int(data.get("columns", 20)),
            symbol_type=str(data.get("symbol_type", "cauc")).strip(),
            figure_count=int(data.get("figure_count", 8)),
            difficulty=str(data.get("difficulty", "EASY")).strip().upper(),
            sequence_source=str(data.get("sequence_source", "SIMULATOR")).strip().upper(),
            duration_seconds=int(data.get("duration_seconds", 900)),
            seed=seed,
            input_mode=str(data.get("input_mode", "KEYBOARD")).strip().upper(),
            hurst_fit_method=str(data.get("hurst_fit_method", "L2")).strip().upper(),
            monitor_enabled=bool(data.get("monitor_enabled", True)),
            button_layout=str(data.get("button_layout", "ROW")).strip().upper(),
            trigger=TriggerConfig.from_dict(data.get("trigger")),
        )
        cfg.validate()
        return cfg

    @classmethod
    def from_ini(cls, path: Path) -> "SessionConfig":
        if not path.is_file():
            return cls()
        parser = configparser.ConfigParser()
        if not parser.read(path, encoding="utf-8"):
            return cls()
        general = parser["General"] if "General" in parser else parser.defaults()
        trig_sec = parser["Trigger"] if "Trigger" in parser else None
        codes = dict(DEFAULT_TRIGGER_CODES)
        if trig_sec is not None:
            for k in list(codes.keys()):
                raw = trig_sec.get(f"CODE_{k.upper()}")
                if raw is not None and raw.strip().isdigit():
                    codes[k] = int(raw.strip())
        trig = (
            TriggerConfig(
                mode=trig_sec.get("MODE", "off"),
                port=trig_sec.get("PORT", ""),
                relay_url=trig_sec.get("RELAY_URL", "http://127.0.0.1:18080"),
                strategy=trig_sec.get("STRATEGY", "stimulus"),
                min_interval_ms=trig_sec.getint("MIN_INTERVAL_MS", fallback=55),
                codes=codes,
            )
            if trig_sec is not None
            else TriggerConfig()
        )
        cfg = cls(
            rows=general.getint("ROW_VALUE", fallback=6),
            columns=general.getint("COLUMN_VALUE", fallback=20),
            symbol_type=general.get("TYPE_VALUE", "cauc").strip(),
            figure_count=general.getint("FIG_NUM", fallback=8),
            difficulty=general.get("DIFFICULTY", "EASY").strip().upper(),
            sequence_source=general.get("QUIZ_TYPE", "SIMULATOR").strip().upper(),
            duration_seconds=general.getint("TIME", fallback=900),
            input_mode=general.get("INPUT_MODE", "KEYBOARD").strip().upper(),
            button_layout=general.get("BUTTON_LAYOUT", "ROW").strip().upper(),
            hurst_fit_method=general.get("HURST_FIT_METHOD", "L2").strip().upper(),
            monitor_enabled=general.getboolean("MONITOR_ENABLED", fallback=True),
            trigger=trig,
        )
        cfg.validate()
        return cfg

    def save_ini(self, path: Path) -> None:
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
        trig_section: dict[str, str] = {
            "MODE": self.trigger.mode,
            "PORT": self.trigger.port,
            "RELAY_URL": self.trigger.relay_url,
            "STRATEGY": self.trigger.strategy,
            "MIN_INTERVAL_MS": str(self.trigger.min_interval_ms),
        }
        for k, v in self.trigger.codes.items():
            trig_section[f"CODE_{k.upper()}"] = str(v)
        parser["Trigger"] = trig_section

        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + ".tmp")
        with tmp.open("w", encoding="utf-8", newline="") as handle:
            parser.write(handle)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)


@dataclass(frozen=True)
class TrialRecord:
    order: int
    page: int
    row: int
    column: int
    figure: int
    targets: tuple[int, int]
    special: int
    ideal_decision: str
    real_decision: str
    correctness: bool
    legacy_interval_seconds: float
    flip_to_key_rt_seconds: float
    response_wall_time: str
    stim_trigger_code: Optional[int] = None
    stim_trigger_status: str = ""
    resp_trigger_code: Optional[int] = None
    resp_trigger_status: str = ""

    def as_dict(self) -> dict[str, Any]:
        result = asdict(self)
        result["targets"] = ";".join(map(str, self.targets))
        result["stim_trigger_code"] = (
            "" if self.stim_trigger_code is None else str(self.stim_trigger_code)
        )
        result["resp_trigger_code"] = (
            "" if self.resp_trigger_code is None else str(self.resp_trigger_code)
        )
        return result


@dataclass(frozen=True)
class SessionSummary:
    status: SessionState
    started_monotonic: Optional[float]
    ended_monotonic: float
    response_count: int
    page_count: int
    config: SessionConfig
