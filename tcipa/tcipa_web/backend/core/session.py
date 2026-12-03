from __future__ import annotations

import asyncio
import random
import time
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from threading import Lock
from typing import Any, Optional

from .hurst import HurstState
from .models import (
    Page,
    Participant,
    RowRule,
    SessionConfig,
    SessionState,
    SessionSummary,
    TrialRecord,
)
from .paths import CONFIG_FILE, DATA_DIR, SYMBOL_TABLE, figure_url
from .storage import LocalSessionWriter
from .tcipa_logic import (
    generate_simulator_sequence,
    ideal_decision,
    read_examine_sequence,
    validate_participant,
)
from .trigger import TriggerService


class MonitorSubscriber:
    def __init__(self, loop: asyncio.AbstractEventLoop, maxsize: int = 128) -> None:
        self.loop = loop
        self.queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=maxsize)

    def push_threadsafe(self, msg: dict[str, Any]) -> None:
        if self.loop.is_closed():
            return

        def _put() -> None:
            if self.queue.full():
                try:
                    self.queue.get_nowait()
                except asyncio.QueueEmpty:
                    pass
            try:
                self.queue.put_nowait(msg)
            except asyncio.QueueFull:
                pass

        try:
            self.loop.call_soon_threadsafe(_put)
        except RuntimeError:
            pass


class TcipaSessionManager:
    """Coordinates standalone Web TCIPA experiments, Hurst monitor, storage, and TriggerBox."""

    def __init__(
        self,
        config_file: Path = CONFIG_FILE,
        data_dir: Path = DATA_DIR,
        symbol_table: Path = SYMBOL_TABLE,
    ) -> None:
        self._lock = Lock()
        self._sub_lock = Lock()
        self._subscribers: set[MonitorSubscriber] = set()
        self._config_file = config_file
        self._data_dir = data_dir
        self._symbol_table = symbol_table

        self._config = SessionConfig.from_ini(self._config_file)
        self.trigger = TriggerService()
        self.trigger.set_config(self._config.trigger)

        self._state = SessionState.IDLE
        self._participant: Optional[Participant] = None
        self._rng = random.Random()
        self._examine_symbols: Optional[tuple[int, ...]] = None
        self._page: Optional[Page] = None
        self._index = 0
        self._page_count = 0
        self._order = 0
        self._started_monotonic: Optional[float] = None
        self._deadline_monotonic: Optional[float] = None
        self._previous_decision_monotonic: Optional[float] = None

        self._hurst = HurstState(self._config.hurst_fit_method)
        self._writer: Optional[LocalSessionWriter] = None
        self._last_summary: Optional[dict[str, Any]] = None

        self._correct_count = 0
        self._rt_sum = 0.0
        self._per_decision = {
            "I": {"total": 0, "correct": 0},
            "Y": {"total": 0, "correct": 0},
            "N": {"total": 0, "correct": 0},
        }
        self._last_stim_trigger: Optional[dict[str, Any]] = None
        self._last_stim_page_idx: Optional[tuple[int, int]] = None

    def set_paths(
        self,
        config_file: Optional[Path] = None,
        data_dir: Optional[Path] = None,
    ) -> None:
        with self._lock:
            if config_file is not None:
                self._config_file = config_file
                self._config = SessionConfig.from_ini(self._config_file)
                self.trigger.set_config(self._config.trigger)
            if data_dir is not None:
                self._data_dir = data_dir

    def subscribe(self, loop: asyncio.AbstractEventLoop) -> MonitorSubscriber:
        sub = MonitorSubscriber(loop)
        with self._sub_lock:
            self._subscribers.add(sub)
        return sub

    def unsubscribe(self, sub: MonitorSubscriber) -> None:
        with self._sub_lock:
            self._subscribers.discard(sub)

    def _broadcast(self, msg: dict[str, Any]) -> None:
        with self._sub_lock:
            subs = list(self._subscribers)
        for sub in subs:
            sub.push_threadsafe(msg)

    def get_config(self) -> dict[str, Any]:
        with self._lock:
            return self._config.to_dict()

    def update_config(self, data: dict[str, Any]) -> dict[str, Any]:
        cfg = SessionConfig.from_dict(data)
        cfg.save_ini(self._config_file)
        with self._lock:
            self._config = cfg
            self.trigger.set_config(cfg.trigger)
            return self._config.to_dict()

    def reset_config(self) -> dict[str, Any]:
        cfg = SessionConfig()
        cfg.save_ini(self._config_file)
        with self._lock:
            self._config = cfg
            self.trigger.set_config(cfg.trigger)
            return self._config.to_dict()

    def _rules(self, cfg: SessionConfig) -> tuple[RowRule, ...]:
        def new_rule() -> RowRule:
            first, second = self._rng.sample(range(cfg.figure_count), 2)
            return RowRule((first, second), self._rng.choice((8, 9)))

        shared = new_rule()
        return tuple(
            shared if cfg.difficulty == "EASY" else new_rule() for _ in range(cfg.rows)
        )

    def _build_page(self, cfg: SessionConfig) -> Page:
        length = cfg.rows * cfg.columns
        if cfg.sequence_source == "SIMULATOR":
            symbols = generate_simulator_sequence(cfg.figure_count, length, self._rng)
        else:
            assert self._examine_symbols is not None
            symbols = self._examine_symbols
        self._page_count += 1
        self._index = 0
        rules = self._page.rules if self._page is not None else self._rules(cfg)
        self._page = Page(
            number=self._page_count,
            symbols=symbols,
            rules=rules,
            rows=cfg.rows,
            columns=cfg.columns,
        )
        self._last_stim_trigger = None
        self._last_stim_page_idx = None
        return self._page

    def _serialize_page(self, page: Page, symbol_type: str) -> dict[str, Any]:
        row, col = divmod(self._index, page.columns)
        return {
            "number": page.number,
            "rows": page.rows,
            "columns": page.columns,
            "symbols": list(page.symbols),
            "symbol_urls": {
                str(sid): figure_url(symbol_type, sid)
                for sid in sorted(set(page.symbols) | {x for r in page.rules for x in (*r.targets, r.special)})
            },
            "rules": [
                {"targets": list(r.targets), "special": r.special}
                for r in page.rules
            ],
            "active_index": self._index,
            "active_row": row,
            "active_column": col,
        }

    def _remaining_seconds(self) -> float:
        if self._deadline_monotonic is None:
            return float(self._config.duration_seconds)
        return max(0.0, self._deadline_monotonic - time.monotonic())

    def monitor_snapshot(self) -> dict[str, Any]:
        with self._lock:
            total = self._order
            acc = (self._correct_count / total * 100.0) if total > 0 else 0.0
            mean_rt = (self._rt_sum / total) if total > 0 else 0.0
            return {
                "type": "monitor",
                "state": self._state.value,
                "participant": asdict(self._participant) if self._participant else None,
                "config": self._config.to_dict(),
                "page_number": self._page_count,
                "active_index": self._index,
                "remaining_seconds": round(self._remaining_seconds(), 2),
                "stats": {
                    "total_trials": total,
                    "correct_count": self._correct_count,
                    "accuracy_pct": round(acc, 2),
                    "mean_rt_seconds": round(mean_rt, 4),
                    "per_decision": {
                        k: {
                            "total": v["total"],
                            "correct": v["correct"],
                            "accuracy_pct": round(
                                (v["correct"] / v["total"] * 100.0) if v["total"] else 0.0,
                                1,
                            ),
                        }
                        for k, v in self._per_decision.items()
                    },
                },
                "hurst": self._hurst.snapshot(),
                "trigger": self.trigger.status(),
                "summary": self._last_summary,
            }

    def start_session(
        self,
        participant_data: dict[str, Any],
        config_data: Optional[dict[str, Any]] = None,
    ) -> dict[str, Any]:
        if config_data is not None:
            self.update_config(config_data)

        raw_age = participant_data.get("age")
        age_val = int(raw_age) if raw_age not in (None, "") else None
        raw_p = Participant(
            participant_id=str(participant_data.get("participant_id", "")),
            name=str(participant_data.get("name", "")),
            age=age_val,
            gender=str(participant_data.get("gender", "其他")),
            identity_type=str(participant_data.get("identity_type", "学生证")),
            infection_history=str(participant_data.get("infection_history", "不详")),
            vision=str(participant_data.get("vision", "正常或矫正正常")),
        )
        participant = validate_participant(raw_p)

        with self._lock:
            if self._writer is not None:
                self._writer.close()
                self._writer = None

            cfg = self._config
            self._rng = random.Random(cfg.seed)
            self._examine_symbols = (
                read_examine_sequence(
                    self._symbol_table, cfg.figure_count, cfg.rows * cfg.columns
                )
                if cfg.sequence_source == "EXAMINE"
                else None
            )
            self._participant = participant
            self._state = SessionState.INSTRUCTIONS
            self._page = None
            self._index = 0
            self._page_count = 0
            self._order = 0
            self._started_monotonic = None
            self._deadline_monotonic = None
            self._previous_decision_monotonic = None
            self._hurst = HurstState(cfg.hurst_fit_method)
            self._last_summary = None
            self._correct_count = 0
            self._rt_sum = 0.0
            self._per_decision = {
                "I": {"total": 0, "correct": 0},
                "Y": {"total": 0, "correct": 0},
                "N": {"total": 0, "correct": 0},
            }
            self._last_stim_trigger = None
            self._last_stim_page_idx = None
            self.trigger.reset_session_stats()

            self._writer = LocalSessionWriter(
                self._data_dir,
                participant,
                {
                    "config": cfg.to_dict(),
                    "runtime": "tcipa-web",
                    "session_created_wall_time": datetime.now()
                    .astimezone()
                    .isoformat(timespec="milliseconds"),
                },
            )

        snap = self.monitor_snapshot()
        self._broadcast(snap)
        return snap

    def begin_session(self) -> dict[str, Any]:
        with self._lock:
            if self._state is not SessionState.INSTRUCTIONS:
                raise RuntimeError(f"Cannot begin session from state {self._state.value}")
            now = time.monotonic()
            self._started_monotonic = now
            self._deadline_monotonic = now + self._config.duration_seconds
            self._previous_decision_monotonic = now
            page = self._build_page(self._config)
            self._state = SessionState.ACTIVE
            start_code = self._config.trigger.codes["start"]
            trig_evt = self.trigger.send(start_code, label="session_start", force=True)
            if (
                trig_evt.get("status") == "sent"
                and self._config.trigger.mode in ("wireless", "http_relay")
                and self._config.trigger.strategy in ("stimulus", "both")
            ):
                time.sleep(max(0.06, self._config.trigger.min_interval_ms / 1000.0))
            payload = {
                "state": self._state.value,
                "config": self._config.to_dict(),
                "participant": asdict(self._participant) if self._participant else None,
                "page": self._serialize_page(page, self._config.symbol_type),
                "remaining_seconds": round(self._remaining_seconds(), 2),
                "trigger_event": trig_evt,
            }
        self._broadcast(self.monitor_snapshot())
        return payload

    def mark_presented(self, page_number: int, index: int) -> dict[str, Any]:
        with self._lock:
            if self._state is not SessionState.ACTIVE or self._page is None:
                return {"trigger_event": None, "state": self._state.value}
            if self._page.number != page_number or self._index != index:
                return {"trigger_event": None, "state": self._state.value}

            trig_evt: Optional[dict[str, Any]] = None
            strategy = self._config.trigger.strategy
            if strategy in ("stimulus", "both") and self._last_stim_page_idx != (
                page_number,
                index,
            ):
                row, col = divmod(index, self._page.columns)
                rule = self._page.rules[row]
                current = self._page.symbol_at(row, col)
                previous = self._page.symbol_at(row, col - 1) if col else None
                ideal = ideal_decision(current, previous, rule)
                code = self._config.trigger.codes[f"stim_{ideal}"]
                trig_evt = self.trigger.send(
                    code,
                    label=f"stim_p{page_number}_{index + 1}_{ideal}",
                    force=False,
                )
                self._last_stim_trigger = trig_evt
                self._last_stim_page_idx = (page_number, index)

        if trig_evt is not None:
            self._broadcast(self.monitor_snapshot())
        return {"trigger_event": trig_evt, "state": self._state.value}

    def record_response(
        self,
        decision: str,
        rt_seconds: float,
        wall_time: Optional[str] = None,
    ) -> dict[str, Any]:
        dec = decision.strip().upper()
        if dec not in {"I", "Y", "N"}:
            raise ValueError(f"Unknown decision: {decision}")

        with self._lock:
            if self._state is not SessionState.ACTIVE or self._page is None or self._writer is None:
                raise RuntimeError("No active experiment session.")

            now = time.monotonic()
            if self._deadline_monotonic is not None and now >= self._deadline_monotonic:
                summary = self._finalize_unlocked(SessionState.COMPLETED, now)
                res = {
                    "finished": True,
                    "state": self._state.value,
                    "summary": summary,
                    "remaining_seconds": 0.0,
                }
                self._broadcast(self.monitor_snapshot())
                return res

            page = self._page
            row, col = divmod(self._index, page.columns)
            rule = page.rules[row]
            current = page.symbol_at(row, col)
            previous = page.symbol_at(row, col - 1) if col else None
            ideal = ideal_decision(current, previous, rule)
            correct = ideal == dec

            self._order += 1
            prev_mono = self._previous_decision_monotonic
            legacy_interval = max(
                0.0, now - (now if prev_mono is None else prev_mono)
            )
            self._previous_decision_monotonic = now
            safe_rt = max(0.0, float(rt_seconds))

            resp_trig: Optional[dict[str, Any]] = None
            strategy = self._config.trigger.strategy
            if strategy in ("response", "both"):
                key = f"resp_{'ok' if correct else 'err'}_{dec}"
                code = self._config.trigger.codes[key]
                resp_trig = self.trigger.send(
                    code,
                    label=f"resp_{dec}_{'ok' if correct else 'err'}",
                    force=False,
                )

            stim_trig = (
                self._last_stim_trigger
                if self._last_stim_page_idx == (page.number, self._index)
                else None
            )

            record = TrialRecord(
                order=self._order,
                page=page.number,
                row=row,
                column=col,
                figure=current,
                targets=rule.targets,
                special=rule.special,
                ideal_decision=ideal,
                real_decision=dec,
                correctness=correct,
                legacy_interval_seconds=legacy_interval,
                flip_to_key_rt_seconds=safe_rt,
                response_wall_time=wall_time
                or datetime.now().astimezone().isoformat(timespec="milliseconds"),
                stim_trigger_code=stim_trig["code"] if stim_trig else None,
                stim_trigger_status=stim_trig["status"] if stim_trig else "",
                resp_trigger_code=resp_trig["code"] if resp_trig else None,
                resp_trigger_status=resp_trig["status"] if resp_trig else "",
            )
            self._writer.append_trial(record)
            self._hurst.append(safe_rt)

            if correct:
                self._correct_count += 1
            self._rt_sum += safe_rt
            self._per_decision[ideal]["total"] += 1
            if correct:
                self._per_decision[ideal]["correct"] += 1

            self._index += 1
            page_changed = False
            page_trig: Optional[dict[str, Any]] = None
            if self._index >= page.rows * page.columns:
                if self._deadline_monotonic is not None and now >= self._deadline_monotonic:
                    summary = self._finalize_unlocked(SessionState.COMPLETED, now)
                    res = {
                        "finished": True,
                        "state": self._state.value,
                        "summary": summary,
                        "remaining_seconds": 0.0,
                        "last_trial": {"correctness": correct, "ideal": ideal, "decision": dec},
                        "trigger_event": resp_trig,
                    }
                    self._broadcast(self.monitor_snapshot())
                    return res
                page = self._build_page(self._config)
                page_changed = True
                if strategy == "response":
                    page_trig = self.trigger.send(
                        self._config.trigger.codes["new_page"],
                        label=f"new_page_{page.number}",
                        force=False,
                    )
            else:
                self._last_stim_trigger = None
                self._last_stim_page_idx = None

            next_row, next_col = divmod(self._index, page.columns)
            res = {
                "finished": False,
                "state": self._state.value,
                "page_changed": page_changed,
                "page": self._serialize_page(page, self._config.symbol_type)
                if page_changed
                else None,
                "active_index": self._index,
                "active_row": next_row,
                "active_column": next_col,
                "page_number": page.number,
                "remaining_seconds": round(self._remaining_seconds(), 2),
                "order": self._order,
                "last_trial": {
                    "order": self._order,
                    "ideal": ideal,
                    "decision": dec,
                    "correctness": correct,
                    "rt_seconds": round(safe_rt, 4),
                },
                "trigger_event": resp_trig or page_trig,
            }
        self._broadcast(self.monitor_snapshot())
        return res

    def _finalize_unlocked(
        self, target_state: SessionState, ended_monotonic: Optional[float] = None
    ) -> dict[str, Any]:
        end_t = time.monotonic() if ended_monotonic is None else ended_monotonic
        if self._state in (SessionState.COMPLETED, SessionState.ABORTED) and self._last_summary:
            return self._last_summary

        code_key = "abort" if target_state is SessionState.ABORTED else "complete"
        end_trig = self.trigger.send(
            self._config.trigger.codes[code_key],
            label=f"session_{target_state.value}",
            force=True,
        )
        self._state = target_state

        total = self._order
        acc = (self._correct_count / total * 100.0) if total > 0 else 0.0
        mean_rt = (self._rt_sum / total) if total > 0 else 0.0
        elapsed = (
            max(0.0, end_t - self._started_monotonic)
            if self._started_monotonic is not None
            else 0.0
        )

        files_info: dict[str, str] = {}
        if self._writer is not None:
            summary_obj = SessionSummary(
                status=target_state,
                started_monotonic=self._started_monotonic,
                ended_monotonic=end_t,
                response_count=self._order,
                page_count=self._page_count,
                config=self._config,
            )
            self._writer.finalize(
                summary_obj,
                extra={
                    "trigger_stats": self.trigger.status()["stats"],
                    "end_trigger_event": end_trig,
                },
            )
            files_info = dict(self._writer._metadata.get("files", {}))
            self._writer = None

        self._last_summary = {
            "status": target_state.value,
            "participant": asdict(self._participant) if self._participant else None,
            "total_trials": total,
            "page_count": self._page_count,
            "correct_count": self._correct_count,
            "accuracy_pct": round(acc, 2),
            "mean_rt_seconds": round(mean_rt, 4),
            "elapsed_seconds": round(elapsed, 2),
            "per_decision": {
                k: {
                    "total": v["total"],
                    "correct": v["correct"],
                    "accuracy_pct": round(
                        (v["correct"] / v["total"] * 100.0) if v["total"] else 0.0,
                        1,
                    ),
                }
                for k, v in self._per_decision.items()
            },
            "hurst": self._hurst.snapshot(),
            "trigger": self.trigger.status(),
            "files": files_info,
        }
        return self._last_summary

    def finish_session(self, aborted: bool = False) -> dict[str, Any]:
        with self._lock:
            target = SessionState.ABORTED if aborted else SessionState.COMPLETED
            summary = self._finalize_unlocked(target)
        self._broadcast(self.monitor_snapshot())
        return summary

    def reset_to_idle(self) -> dict[str, Any]:
        with self._lock:
            if self._writer is not None:
                self._writer.close()
                self._writer = None
            self._state = SessionState.IDLE
        snap = self.monitor_snapshot()
        self._broadcast(snap)
        return snap

    def list_files(self) -> list[dict[str, Any]]:
        if not self._data_dir.is_dir():
            return []
        files = []
        for path in sorted(self._data_dir.iterdir(), key=lambda p: p.stat().st_mtime, reverse=True):
            if path.is_file() and path.suffix.lower() in (".csv", ".json"):
                st = path.stat()
                files.append(
                    {
                        "name": path.name,
                        "size": st.st_size,
                        "mtime": datetime.fromtimestamp(st.st_mtime).strftime(
                            "%Y-%m-%d %H:%M:%S"
                        ),
                    }
                )
        return files[:60]

    def resolve_download_path(self, filename: str) -> Path:
        clean = Path(filename).name
        if not clean or clean != filename:
            raise ValueError("Invalid filename")
        target = (self._data_dir / clean).resolve()
        if target.parent != self._data_dir.resolve() or not target.is_file():
            raise FileNotFoundError(clean)
        return target
