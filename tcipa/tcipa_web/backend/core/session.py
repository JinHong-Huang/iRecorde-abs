from __future__ import annotations

import asyncio
import random
import time
import uuid
from collections import deque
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

MAX_RETAINED_SESSIONS = 64


def _now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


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


class ParticipantSession:
    """Isolated runtime state for a single concurrent TCIPA participant."""

    def __init__(
        self,
        *,
        session_id: str,
        participant: Participant,
        config: SessionConfig,
        data_dir: Path,
        symbol_table: Path,
        client_ip: str = "",
    ) -> None:
        self.session_id = session_id
        self.participant = participant
        self.config = config
        self.client_ip = client_ip
        self.created_at = _now_iso()
        self.updated_at = self.created_at
        self.updated_monotonic = time.monotonic()

        self.rng = random.Random(config.seed)
        self.examine_symbols: Optional[tuple[int, ...]] = (
            read_examine_sequence(
                symbol_table, config.figure_count, config.rows * config.columns
            )
            if config.sequence_source == "EXAMINE"
            else None
        )

        self.state = SessionState.INSTRUCTIONS
        self.page: Optional[Page] = None
        self.index = 0
        self.page_count = 0
        self.order = 0
        self.started_monotonic: Optional[float] = None
        self.deadline_monotonic: Optional[float] = None
        self.ended_monotonic: Optional[float] = None
        self.previous_decision_monotonic: Optional[float] = None

        self.hurst = HurstState(config.hurst_fit_method)
        self.last_summary: Optional[dict[str, Any]] = None

        self.correct_count = 0
        self.rt_sum = 0.0
        self.per_decision: dict[str, dict[str, int]] = {
            "I": {"total": 0, "correct": 0},
            "Y": {"total": 0, "correct": 0},
            "N": {"total": 0, "correct": 0},
        }
        self.last_stim_trigger: Optional[dict[str, Any]] = None
        self.last_stim_page_idx: Optional[tuple[int, int]] = None

        self.trigger_stats: dict[str, int] = {
            "sent": 0,
            "throttled": 0,
            "error": 0,
            "skipped_off": 0,
        }
        self.recent_trigger_events: deque[dict[str, Any]] = deque(maxlen=80)

        self.writer: Optional[LocalSessionWriter] = LocalSessionWriter(
            data_dir,
            participant,
            {
                "session_id": self.session_id,
                "client_ip": self.client_ip,
                "config": config.to_dict(),
                "runtime": "tcipa-web",
                "session_created_wall_time": datetime.now()
                .astimezone()
                .isoformat(timespec="milliseconds"),
            },
        )

    def touch(self) -> None:
        self.updated_at = _now_iso()
        self.updated_monotonic = time.monotonic()

    def record_trigger_event(self, evt: Optional[dict[str, Any]]) -> None:
        if not evt:
            return
        st = str(evt.get("status", ""))
        if st == "sent":
            self.trigger_stats["sent"] += 1
        elif st == "throttled":
            self.trigger_stats["throttled"] += 1
        elif st == "error":
            self.trigger_stats["error"] += 1
        else:
            self.trigger_stats["skipped_off"] += 1
        self.recent_trigger_events.append(dict(evt))

    def trigger_status_dict(self, global_trig: dict[str, Any]) -> dict[str, Any]:
        return {
            "connected": bool(global_trig.get("connected", False)),
            "mode": self.config.trigger.mode,
            "port": str(global_trig.get("port", "")),
            "relay_url": str(global_trig.get("relay_url", "")),
            "strategy": self.config.trigger.strategy,
            "min_interval_ms": self.config.trigger.min_interval_ms,
            "last_error": global_trig.get("last_error"),
            "stats": dict(self.trigger_stats),
            "recent_events": list(self.recent_trigger_events),
        }

    def _rules(self) -> tuple[RowRule, ...]:
        cfg = self.config

        def new_rule() -> RowRule:
            first, second = self.rng.sample(range(cfg.figure_count), 2)
            return RowRule((first, second), self.rng.choice((8, 9)))

        shared = new_rule()
        return tuple(
            shared if cfg.difficulty == "EASY" else new_rule() for _ in range(cfg.rows)
        )

    def build_page(self) -> Page:
        cfg = self.config
        length = cfg.rows * cfg.columns
        if cfg.sequence_source == "SIMULATOR":
            symbols = generate_simulator_sequence(cfg.figure_count, length, self.rng)
        else:
            assert self.examine_symbols is not None
            symbols = self.examine_symbols
        self.page_count += 1
        self.index = 0
        rules = self.page.rules if self.page is not None else self._rules()
        self.page = Page(
            number=self.page_count,
            symbols=symbols,
            rules=rules,
            rows=cfg.rows,
            columns=cfg.columns,
        )
        self.last_stim_trigger = None
        self.last_stim_page_idx = None
        return self.page

    def serialize_page(self, page: Page) -> dict[str, Any]:
        row, col = divmod(self.index, page.columns)
        return {
            "number": page.number,
            "rows": page.rows,
            "columns": page.columns,
            "symbols": list(page.symbols),
            "symbol_urls": {
                str(sid): figure_url(self.config.symbol_type, sid)
                for sid in sorted(
                    set(page.symbols)
                    | {x for r in page.rules for x in (*r.targets, r.special)}
                )
            },
            "rules": [
                {"targets": list(r.targets), "special": r.special}
                for r in page.rules
            ],
            "active_index": self.index,
            "active_row": row,
            "active_column": col,
        }

    def remaining_seconds(self) -> float:
        if self.state in (SessionState.COMPLETED, SessionState.ABORTED):
            return 0.0
        if self.deadline_monotonic is None:
            return float(self.config.duration_seconds)
        return max(0.0, self.deadline_monotonic - time.monotonic())

    def elapsed_seconds(self) -> float:
        if self.started_monotonic is None:
            return 0.0
        end_t = (
            self.ended_monotonic
            if self.ended_monotonic is not None
            else time.monotonic()
        )
        return max(0.0, end_t - self.started_monotonic)

    def per_decision_snapshot(self) -> dict[str, dict[str, Any]]:
        return {
            k: {
                "total": v["total"],
                "correct": v["correct"],
                "accuracy_pct": round(
                    (v["correct"] / v["total"] * 100.0) if v["total"] else 0.0,
                    1,
                ),
            }
            for k, v in self.per_decision.items()
        }

    def snapshot(self, global_trig: dict[str, Any]) -> dict[str, Any]:
        total = self.order
        acc = (self.correct_count / total * 100.0) if total > 0 else 0.0
        mean_rt = (self.rt_sum / total) if total > 0 else 0.0
        return {
            "session_id": self.session_id,
            "state": self.state.value,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "client_ip": self.client_ip,
            "participant": asdict(self.participant),
            "config": self.config.to_dict(),
            "page_number": self.page_count,
            "active_index": self.index,
            "remaining_seconds": round(self.remaining_seconds(), 2),
            "elapsed_seconds": round(self.elapsed_seconds(), 2),
            "stats": {
                "total_trials": total,
                "correct_count": self.correct_count,
                "accuracy_pct": round(acc, 2),
                "mean_rt_seconds": round(mean_rt, 4),
                "per_decision": self.per_decision_snapshot(),
            },
            "hurst": self.hurst.snapshot(),
            "trigger": self.trigger_status_dict(global_trig),
            "summary": self.last_summary,
        }

    def close_writer(self) -> None:
        if self.writer is not None:
            self.writer.close()
            self.writer = None


class TcipaSessionManager:
    """Coordinates concurrent Web TCIPA experiments, multi-user monitor, storage, and TriggerBox."""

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

        self._sessions: dict[str, ParticipantSession] = {}
        self._latest_session_id: Optional[str] = None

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

    def _resolve_session_unlocked(
        self, session_id: Optional[str]
    ) -> ParticipantSession:
        if session_id:
            sess = self._sessions.get(session_id)
            if sess is None:
                raise KeyError(f"Unknown session_id: {session_id}")
            return sess
        if self._latest_session_id and self._latest_session_id in self._sessions:
            return self._sessions[self._latest_session_id]
        raise RuntimeError("No active experiment session.")

    def _ordered_sessions_unlocked(self) -> list[ParticipantSession]:
        priority = {
            SessionState.ACTIVE: 0,
            SessionState.INSTRUCTIONS: 1,
            SessionState.COMPLETED: 2,
            SessionState.ABORTED: 3,
        }
        return sorted(
            self._sessions.values(),
            key=lambda s: (priority.get(s.state, 9), -s.updated_monotonic),
        )

    def _prune_finished_unlocked(self) -> None:
        if len(self._sessions) <= MAX_RETAINED_SESSIONS:
            return
        finished = sorted(
            (
                s
                for s in self._sessions.values()
                if s.state in (SessionState.COMPLETED, SessionState.ABORTED)
            ),
            key=lambda s: s.updated_monotonic,
        )
        while len(self._sessions) > MAX_RETAINED_SESSIONS and finished:
            oldest = finished.pop(0)
            oldest.close_writer()
            self._sessions.pop(oldest.session_id, None)
            if self._latest_session_id == oldest.session_id:
                self._latest_session_id = None

    def _refresh_latest_id_unlocked(self) -> None:
        if self._latest_session_id in self._sessions:
            return
        ordered = self._ordered_sessions_unlocked()
        self._latest_session_id = ordered[0].session_id if ordered else None

    def _monitor_snapshot_unlocked(self) -> dict[str, Any]:
        global_trig = self.trigger.status()
        ordered = self._ordered_sessions_unlocked()
        sessions_data = [s.snapshot(global_trig) for s in ordered]

        active_count = sum(1 for s in ordered if s.state is SessionState.ACTIVE)
        instructions_count = sum(
            1 for s in ordered if s.state is SessionState.INSTRUCTIONS
        )
        finished_count = sum(
            1
            for s in ordered
            if s.state in (SessionState.COMPLETED, SessionState.ABORTED)
        )

        primary: Optional[dict[str, Any]] = None
        if self._latest_session_id:
            for item in sessions_data:
                if item["session_id"] == self._latest_session_id:
                    primary = item
                    break
        if primary is None and sessions_data:
            primary = sessions_data[0]

        if primary is not None:
            return {
                "type": "monitor",
                "state": primary["state"],
                "session_id": primary["session_id"],
                "active_session_id": primary["session_id"],
                "active_count": active_count,
                "instructions_count": instructions_count,
                "finished_count": finished_count,
                "total_sessions": len(sessions_data),
                "sessions": sessions_data,
                "participant": primary["participant"],
                "config": primary["config"],
                "default_config": self._config.to_dict(),
                "page_number": primary["page_number"],
                "active_index": primary["active_index"],
                "remaining_seconds": primary["remaining_seconds"],
                "elapsed_seconds": primary["elapsed_seconds"],
                "stats": primary["stats"],
                "hurst": primary["hurst"],
                "trigger": global_trig,
                "summary": primary["summary"],
            }

        empty_hurst = HurstState(self._config.hurst_fit_method).snapshot()
        return {
            "type": "monitor",
            "state": SessionState.IDLE.value,
            "session_id": None,
            "active_session_id": None,
            "active_count": 0,
            "instructions_count": 0,
            "finished_count": 0,
            "total_sessions": 0,
            "sessions": [],
            "participant": None,
            "config": self._config.to_dict(),
            "default_config": self._config.to_dict(),
            "page_number": 0,
            "active_index": 0,
            "remaining_seconds": float(self._config.duration_seconds),
            "elapsed_seconds": 0.0,
            "stats": {
                "total_trials": 0,
                "correct_count": 0,
                "accuracy_pct": 0.0,
                "mean_rt_seconds": 0.0,
                "per_decision": {
                    "I": {"total": 0, "correct": 0, "accuracy_pct": 0.0},
                    "Y": {"total": 0, "correct": 0, "accuracy_pct": 0.0},
                    "N": {"total": 0, "correct": 0, "accuracy_pct": 0.0},
                },
            },
            "hurst": empty_hurst,
            "trigger": global_trig,
            "summary": None,
        }

    def monitor_snapshot(self) -> dict[str, Any]:
        with self._lock:
            return self._monitor_snapshot_unlocked()

    def get_session_detail(self, session_id: str) -> dict[str, Any]:
        with self._lock:
            sess = self._resolve_session_unlocked(session_id)
            global_trig = self.trigger.status()
            snap = sess.snapshot(global_trig)
            snap["page"] = (
                sess.serialize_page(sess.page) if sess.page is not None else None
            )
            return snap

    def start_session(
        self,
        participant_data: dict[str, Any],
        config_data: Optional[dict[str, Any]] = None,
        client_ip: str = "",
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
            cfg = self._config
            sid = uuid.uuid4().hex[:10]
            sess = ParticipantSession(
                session_id=sid,
                participant=participant,
                config=cfg,
                data_dir=self._data_dir,
                symbol_table=self._symbol_table,
                client_ip=client_ip,
            )
            self._sessions[sid] = sess
            self._latest_session_id = sid
            self._prune_finished_unlocked()
            global_trig = self.trigger.status()
            session_snap = sess.snapshot(global_trig)
            board_snap = self._monitor_snapshot_unlocked()

        self._broadcast(board_snap)
        return session_snap

    def begin_session(self, session_id: Optional[str] = None) -> dict[str, Any]:
        with self._lock:
            sess = self._resolve_session_unlocked(session_id)
            if sess.state is not SessionState.INSTRUCTIONS:
                raise RuntimeError(f"Cannot begin session from state {sess.state.value}")
            now = time.monotonic()
            sess.started_monotonic = now
            sess.deadline_monotonic = now + sess.config.duration_seconds
            sess.previous_decision_monotonic = now
            page = sess.build_page()
            sess.state = SessionState.ACTIVE
            sess.touch()
            start_code = sess.config.trigger.codes["start"]
            trig_evt = self.trigger.send(
                start_code,
                label=f"session_start_{sess.participant.participant_id}",
                force=True,
            )
            sess.record_trigger_event(trig_evt)
            if (
                trig_evt.get("status") == "sent"
                and sess.config.trigger.mode in ("wireless", "http_relay")
                and sess.config.trigger.strategy in ("stimulus", "both")
            ):
                time.sleep(max(0.06, sess.config.trigger.min_interval_ms / 1000.0))
            payload = {
                "session_id": sess.session_id,
                "state": sess.state.value,
                "config": sess.config.to_dict(),
                "participant": asdict(sess.participant),
                "page": sess.serialize_page(page),
                "remaining_seconds": round(sess.remaining_seconds(), 2),
                "trigger_event": trig_evt,
            }
            board_snap = self._monitor_snapshot_unlocked()
        self._broadcast(board_snap)
        return payload

    def mark_presented(
        self,
        page_number: int,
        index: int,
        session_id: Optional[str] = None,
    ) -> dict[str, Any]:
        board_snap: Optional[dict[str, Any]] = None
        with self._lock:
            try:
                sess = self._resolve_session_unlocked(session_id)
            except (KeyError, RuntimeError):
                return {"trigger_event": None, "state": SessionState.IDLE.value}
            if sess.state is not SessionState.ACTIVE or sess.page is None:
                return {
                    "session_id": sess.session_id,
                    "trigger_event": None,
                    "state": sess.state.value,
                }
            if sess.page.number != page_number or sess.index != index:
                return {
                    "session_id": sess.session_id,
                    "trigger_event": None,
                    "state": sess.state.value,
                }

            trig_evt: Optional[dict[str, Any]] = None
            strategy = sess.config.trigger.strategy
            if strategy in ("stimulus", "both") and sess.last_stim_page_idx != (
                page_number,
                index,
            ):
                row, col = divmod(index, sess.page.columns)
                rule = sess.page.rules[row]
                current = sess.page.symbol_at(row, col)
                previous = sess.page.symbol_at(row, col - 1) if col else None
                ideal = ideal_decision(current, previous, rule)
                code = sess.config.trigger.codes[f"stim_{ideal}"]
                trig_evt = self.trigger.send(
                    code,
                    label=f"stim_p{page_number}_{index + 1}_{ideal}",
                    force=False,
                )
                sess.record_trigger_event(trig_evt)
                sess.last_stim_trigger = trig_evt
                sess.last_stim_page_idx = (page_number, index)
                sess.touch()
                board_snap = self._monitor_snapshot_unlocked()

            out = {
                "session_id": sess.session_id,
                "trigger_event": trig_evt,
                "state": sess.state.value,
            }
        if board_snap is not None:
            self._broadcast(board_snap)
        return out

    def record_response(
        self,
        decision: str,
        rt_seconds: float,
        wall_time: Optional[str] = None,
        session_id: Optional[str] = None,
    ) -> dict[str, Any]:
        dec = decision.strip().upper()
        if dec not in {"I", "Y", "N"}:
            raise ValueError(f"Unknown decision: {decision}")

        with self._lock:
            sess = self._resolve_session_unlocked(session_id)
            if (
                sess.state is not SessionState.ACTIVE
                or sess.page is None
                or sess.writer is None
            ):
                raise RuntimeError("No active experiment session.")

            now = time.monotonic()
            if sess.deadline_monotonic is not None and now >= sess.deadline_monotonic:
                summary = self._finalize_session_unlocked(
                    sess, SessionState.COMPLETED, now
                )
                res = {
                    "session_id": sess.session_id,
                    "finished": True,
                    "state": sess.state.value,
                    "summary": summary,
                    "remaining_seconds": 0.0,
                }
                board_snap = self._monitor_snapshot_unlocked()
                self._broadcast(board_snap)
                return res

            page = sess.page
            row, col = divmod(sess.index, page.columns)
            rule = page.rules[row]
            current = page.symbol_at(row, col)
            previous = page.symbol_at(row, col - 1) if col else None
            ideal = ideal_decision(current, previous, rule)
            correct = ideal == dec

            sess.order += 1
            prev_mono = sess.previous_decision_monotonic
            legacy_interval = max(
                0.0, now - (now if prev_mono is None else prev_mono)
            )
            sess.previous_decision_monotonic = now
            safe_rt = max(0.0, float(rt_seconds))

            resp_trig: Optional[dict[str, Any]] = None
            strategy = sess.config.trigger.strategy
            if strategy in ("response", "both"):
                key = f"resp_{'ok' if correct else 'err'}_{dec}"
                code = sess.config.trigger.codes[key]
                resp_trig = self.trigger.send(
                    code,
                    label=f"resp_{dec}_{'ok' if correct else 'err'}",
                    force=False,
                )
                sess.record_trigger_event(resp_trig)

            stim_trig = (
                sess.last_stim_trigger
                if sess.last_stim_page_idx == (page.number, sess.index)
                else None
            )

            record = TrialRecord(
                order=sess.order,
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
            sess.writer.append_trial(record)
            sess.hurst.append(safe_rt)

            if correct:
                sess.correct_count += 1
            sess.rt_sum += safe_rt
            sess.per_decision[ideal]["total"] += 1
            if correct:
                sess.per_decision[ideal]["correct"] += 1

            sess.index += 1
            sess.touch()
            page_changed = False
            page_trig: Optional[dict[str, Any]] = None
            if sess.index >= page.rows * page.columns:
                if sess.deadline_monotonic is not None and now >= sess.deadline_monotonic:
                    summary = self._finalize_session_unlocked(
                        sess, SessionState.COMPLETED, now
                    )
                    res = {
                        "session_id": sess.session_id,
                        "finished": True,
                        "state": sess.state.value,
                        "summary": summary,
                        "remaining_seconds": 0.0,
                        "last_trial": {
                            "correctness": correct,
                            "ideal": ideal,
                            "decision": dec,
                        },
                        "trigger_event": resp_trig,
                    }
                    board_snap = self._monitor_snapshot_unlocked()
                    self._broadcast(board_snap)
                    return res
                page = sess.build_page()
                page_changed = True
                if strategy == "response":
                    page_trig = self.trigger.send(
                        sess.config.trigger.codes["new_page"],
                        label=f"new_page_{page.number}",
                        force=False,
                    )
                    sess.record_trigger_event(page_trig)
            else:
                sess.last_stim_trigger = None
                sess.last_stim_page_idx = None

            next_row, next_col = divmod(sess.index, page.columns)
            res = {
                "session_id": sess.session_id,
                "finished": False,
                "state": sess.state.value,
                "page_changed": page_changed,
                "page": sess.serialize_page(page) if page_changed else None,
                "active_index": sess.index,
                "active_row": next_row,
                "active_column": next_col,
                "page_number": page.number,
                "remaining_seconds": round(sess.remaining_seconds(), 2),
                "order": sess.order,
                "last_trial": {
                    "order": sess.order,
                    "ideal": ideal,
                    "decision": dec,
                    "correctness": correct,
                    "rt_seconds": round(safe_rt, 4),
                },
                "trigger_event": resp_trig or page_trig,
            }
            board_snap = self._monitor_snapshot_unlocked()
        self._broadcast(board_snap)
        return res

    def _finalize_session_unlocked(
        self,
        sess: ParticipantSession,
        target_state: SessionState,
        ended_monotonic: Optional[float] = None,
    ) -> dict[str, Any]:
        end_t = time.monotonic() if ended_monotonic is None else ended_monotonic
        if sess.state in (SessionState.COMPLETED, SessionState.ABORTED) and sess.last_summary:
            return sess.last_summary

        code_key = "abort" if target_state is SessionState.ABORTED else "complete"
        end_trig = self.trigger.send(
            sess.config.trigger.codes[code_key],
            label=f"session_{target_state.value}_{sess.participant.participant_id}",
            force=True,
        )
        sess.record_trigger_event(end_trig)
        sess.state = target_state
        sess.ended_monotonic = end_t
        sess.touch()

        total = sess.order
        acc = (sess.correct_count / total * 100.0) if total > 0 else 0.0
        mean_rt = (sess.rt_sum / total) if total > 0 else 0.0
        elapsed = (
            max(0.0, end_t - sess.started_monotonic)
            if sess.started_monotonic is not None
            else 0.0
        )

        files_info: dict[str, str] = {}
        if sess.writer is not None:
            summary_obj = SessionSummary(
                status=target_state,
                started_monotonic=sess.started_monotonic,
                ended_monotonic=end_t,
                response_count=sess.order,
                page_count=sess.page_count,
                config=sess.config,
            )
            sess.writer.finalize(
                summary_obj,
                extra={
                    "session_id": sess.session_id,
                    "trigger_stats": dict(sess.trigger_stats),
                    "end_trigger_event": end_trig,
                },
            )
            files_info = dict(sess.writer._metadata.get("files", {}))
            sess.writer = None

        global_trig = self.trigger.status()
        sess.last_summary = {
            "session_id": sess.session_id,
            "status": target_state.value,
            "participant": asdict(sess.participant),
            "total_trials": total,
            "page_count": sess.page_count,
            "correct_count": sess.correct_count,
            "accuracy_pct": round(acc, 2),
            "mean_rt_seconds": round(mean_rt, 4),
            "elapsed_seconds": round(elapsed, 2),
            "per_decision": sess.per_decision_snapshot(),
            "hurst": sess.hurst.snapshot(),
            "trigger": sess.trigger_status_dict(global_trig),
            "files": files_info,
        }
        return sess.last_summary

    def finish_session(
        self, aborted: bool = False, session_id: Optional[str] = None
    ) -> dict[str, Any]:
        with self._lock:
            sess = self._resolve_session_unlocked(session_id)
            target = SessionState.ABORTED if aborted else SessionState.COMPLETED
            summary = self._finalize_session_unlocked(sess, target)
            board_snap = self._monitor_snapshot_unlocked()
        self._broadcast(board_snap)
        return summary

    def remove_session(self, session_id: str) -> dict[str, Any]:
        with self._lock:
            sess = self._sessions.get(session_id)
            if sess is None:
                raise KeyError(f"Unknown session_id: {session_id}")
            if sess.state is SessionState.ACTIVE:
                raise RuntimeError("进行中的实验无法直接移除，请先结束或中止。")
            sess.close_writer()
            self._sessions.pop(session_id, None)
            self._refresh_latest_id_unlocked()
            board_snap = self._monitor_snapshot_unlocked()
        self._broadcast(board_snap)
        return board_snap

    def clear_finished_sessions(self) -> dict[str, Any]:
        with self._lock:
            to_remove = [
                sid
                for sid, s in self._sessions.items()
                if s.state in (SessionState.COMPLETED, SessionState.ABORTED)
            ]
            for sid in to_remove:
                self._sessions[sid].close_writer()
                self._sessions.pop(sid, None)
            self._refresh_latest_id_unlocked()
            board_snap = self._monitor_snapshot_unlocked()
        self._broadcast(board_snap)
        return board_snap

    def reset_to_idle(self, session_id: Optional[str] = None) -> dict[str, Any]:
        with self._lock:
            if session_id is not None:
                sess = self._sessions.pop(session_id, None)
                if sess is not None:
                    sess.close_writer()
                self._refresh_latest_id_unlocked()
            else:
                for sess in self._sessions.values():
                    sess.close_writer()
                self._sessions.clear()
                self._latest_session_id = None
            board_snap = self._monitor_snapshot_unlocked()
        self._broadcast(board_snap)
        return board_snap

    def list_files(self) -> list[dict[str, Any]]:
        if not self._data_dir.is_dir():
            return []
        base = self._data_dir.resolve()
        candidates = [
            p
            for p in base.rglob("*")
            if p.is_file() and p.suffix.lower() in (".csv", ".json")
        ]
        files = []
        for path in sorted(candidates, key=lambda p: p.stat().st_mtime, reverse=True):
            st = path.stat()
            rel = path.relative_to(base).as_posix()
            folder = path.parent.relative_to(base).as_posix() if path.parent != base else ""
            files.append(
                {
                    "name": rel,
                    "folder": folder,
                    "filename": path.name,
                    "size": st.st_size,
                    "mtime": datetime.fromtimestamp(st.st_mtime).strftime(
                        "%Y-%m-%d %H:%M:%S"
                    ),
                }
            )
        return files[:100]

    def resolve_download_path(self, file_path: str) -> Path:
        raw = str(file_path or "").strip().replace("\\", "/")
        rel = Path(raw)
        if not raw or rel.is_absolute() or ".." in rel.parts:
            raise ValueError("Invalid file path")
        base = self._data_dir.resolve()
        target = (base / rel).resolve()
        try:
            target.relative_to(base)
        except ValueError as exc:
            raise ValueError("Invalid file path") from exc
        if not target.is_file():
            raise FileNotFoundError(raw)
        return target
