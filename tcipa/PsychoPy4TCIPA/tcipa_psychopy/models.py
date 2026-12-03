from __future__ import annotations

from dataclasses import asdict, dataclass
from enum import Enum
from typing import Any

from .config import SessionConfig


class SessionState(str, Enum):
    PREPARE = "PREPARE"
    INSTRUCTIONS = "INSTRUCTIONS"
    BUILD_PAGE = "BUILD_PAGE"
    PRESENT_TARGET = "PRESENT_TARGET"
    WAIT_RESPONSE = "WAIT_RESPONSE"
    RECORD = "RECORD"
    FINALIZE = "FINALIZE"
    COMPLETED = "completed"
    ABORTED = "aborted"
    FAILED = "failed"


@dataclass(frozen=True)
class Participant:
    participant_id: str
    name: str = ""
    age: int | None = None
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

    def as_dict(self) -> dict[str, Any]:
        result = asdict(self)
        result["targets"] = ";".join(map(str, self.targets))
        return result


@dataclass(frozen=True)
class SessionSummary:
    status: SessionState
    started_monotonic: float | None
    ended_monotonic: float
    response_count: int
    page_count: int
    config: SessionConfig
