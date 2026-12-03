from __future__ import annotations

import random
from datetime import datetime
from typing import Callable

from .config import SessionConfig
from .decisions import ideal_decision
from .hurst_monitor import HurstState
from .models import Page, Participant, RowRule, SessionState, SessionSummary, TrialRecord
from .paths import SYMBOL_TABLE
from .sequences import generate_simulator_sequence, read_examine_sequence
from .storage import LocalSessionWriter


Clock = Callable[[], float]


class ExperimentEngine:
    """Display-independent state machine for one timed TCIPA session."""

    def __init__(
        self, config: SessionConfig, participant: Participant, writer: LocalSessionWriter,
        clock: Clock, examine_table=SYMBOL_TABLE,
    ):
        config.validate()
        self.config, self.participant, self.writer, self.clock = config, participant, writer, clock
        self.examine_table = examine_table
        self.rng = random.Random(config.seed)
        self.state = SessionState.PREPARE
        self.page: Page | None = None
        self.index = 0
        self.page_count = 0
        self.order = 0
        self.hurst_state = HurstState(config.hurst_fit_method)
        self.started_monotonic: float | None = None
        self.deadline: float | None = None
        self.previous_decision_monotonic: float | None = None
        self._finalized = False
        self._examine_symbols: tuple[int, ...] | None = None

    @property
    def is_finished(self) -> bool:
        return self.state in (SessionState.COMPLETED, SessionState.ABORTED, SessionState.FAILED)

    def prepare(self) -> None:
        if self.state is not SessionState.PREPARE:
            raise RuntimeError(f"Cannot prepare from {self.state}")
        if self.config.sequence_source == "EXAMINE":
            self._examine_symbols = read_examine_sequence(
                self.examine_table, self.config.figure_count, self.config.rows * self.config.columns,
            )
        self.previous_decision_monotonic = self.clock()
        self.state = SessionState.INSTRUCTIONS

    def begin(self) -> Page:
        if self.state is not SessionState.INSTRUCTIONS:
            raise RuntimeError(f"Cannot begin from {self.state}")
        self.started_monotonic = self.clock()
        self.deadline = self.started_monotonic + self.config.duration_seconds
        return self._build_page()

    def presented(self) -> None:
        if self.state is not SessionState.PRESENT_TARGET:
            raise RuntimeError(f"Cannot present target from {self.state}")
        self.state = SessionState.WAIT_RESPONSE

    def tick(self, now: float | None = None) -> bool:
        if self.is_finished:
            return True
        if self.deadline is not None and (self.clock() if now is None else now) >= self.deadline:
            self._finish(SessionState.COMPLETED)
        return self.is_finished

    def record_response(
        self, decision: str, flip_to_key_rt_seconds: float, response_wall_time: str | None = None, now: float | None = None,
    ) -> TrialRecord | None:
        if decision not in {"I", "Y", "N"}:
            raise ValueError(f"Unknown decision: {decision}")
        if self.state is not SessionState.WAIT_RESPONSE:
            raise RuntimeError(f"Cannot record response from {self.state}")
        timestamp = self.clock() if now is None else now
        if self.tick(timestamp):
            return None
        assert self.page is not None
        row, column = divmod(self.index, self.config.columns)
        rule = self.page.rules[row]
        current = self.page.symbol_at(row, column)
        previous = self.page.symbol_at(row, column - 1) if column else None
        ideal = ideal_decision(current, previous, rule)
        self.state = SessionState.RECORD
        self.order += 1
        previous_decision = self.previous_decision_monotonic
        legacy_interval = timestamp - (timestamp if previous_decision is None else previous_decision)
        self.previous_decision_monotonic = timestamp
        record = TrialRecord(
            order=self.order, page=self.page.number, row=row, column=column, figure=current,
            targets=rule.targets, special=rule.special, ideal_decision=ideal, real_decision=decision,
            correctness=ideal == decision, legacy_interval_seconds=max(0.0, legacy_interval),
            flip_to_key_rt_seconds=flip_to_key_rt_seconds,
            response_wall_time=response_wall_time or datetime.now().astimezone().isoformat(timespec="milliseconds"),
        )
        self.writer.append_trial(record)
        if self.config.monitor_enabled:
            self.hurst_state.append(record.flip_to_key_rt_seconds)
        self.index += 1
        if self.index == self.config.rows * self.config.columns:
            if self.tick(timestamp):
                return record
            self._build_page()
        else:
            self.state = SessionState.PRESENT_TARGET
        return record

    def abort(self) -> None:
        if not self.is_finished:
            self._finish(SessionState.ABORTED)

    def fail(self) -> None:
        if not self.is_finished:
            self._finish(SessionState.FAILED)

    def _build_page(self) -> Page:
        self.state = SessionState.BUILD_PAGE
        length = self.config.rows * self.config.columns
        if self.config.sequence_source == "SIMULATOR":
            symbols = generate_simulator_sequence(self.config.figure_count, length, self.rng)
        else:
            assert self._examine_symbols is not None
            symbols = self._examine_symbols
        self.page_count += 1
        self.index = 0
        rules = self.page.rules if self.page is not None else self._rules()
        self.page = Page(self.page_count, symbols, rules, self.config.rows, self.config.columns)
        self.state = SessionState.PRESENT_TARGET
        return self.page

    def _rules(self) -> tuple[RowRule, ...]:
        def new_rule() -> RowRule:
            first, second = self.rng.sample(range(self.config.figure_count), 2)
            return RowRule((first, second), self.rng.choice((8, 9)))
        shared = new_rule()
        return tuple(shared if self.config.difficulty == "EASY" else new_rule() for _ in range(self.config.rows))

    def _finish(self, status: SessionState) -> None:
        if self._finalized:
            return
        self.state = SessionState.FINALIZE
        summary = SessionSummary(status, self.started_monotonic, self.clock(), self.order, self.page_count, self.config)
        self.writer.finalize(summary)
        self._finalized = True
        self.state = status
