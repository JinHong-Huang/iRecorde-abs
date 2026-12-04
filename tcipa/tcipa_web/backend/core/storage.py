from __future__ import annotations

import csv
import json
import os
import re
import uuid
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

from .models import Participant, SessionSummary, TrialRecord

RESERVED_FILENAME_NAMES = {
    "CON",
    "PRN",
    "AUX",
    "NUL",
    *(f"COM{number}" for number in range(1, 10)),
    *(f"LPT{number}" for number in range(1, 10)),
}


def safe_filename_part(value: object, fallback: str = "unknown") -> str:
    """Return a readable filename component safe for data export and transfer."""
    text = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", str(value).strip())
    text = re.sub(r"\s+", "_", text).rstrip(". ")
    if not text:
        return fallback
    if text.upper() in RESERVED_FILENAME_NAMES:
        text = f"_{text}"
    return text[:80]


def participant_folder_name(participant: Participant) -> str:
    """Return a stable, filesystem-safe directory name grouping one participant's sessions."""
    safe_id = safe_filename_part(participant.participant_id, "anonymous")
    safe_name = safe_filename_part(participant.name, "anonymous")
    if safe_name == safe_id or safe_name == "anonymous":
        return safe_id
    return f"{safe_id}_{safe_name}"[:100]


def hour_bucket_folder_name(dt: datetime) -> str:
    """Return a sortable hourly bucket folder name such as 2026-12-04_15h."""
    return dt.strftime("%Y-%m-%d_%Hh")


class LocalSessionWriter:
    """Buffered writer producing normalized trials CSV, legacy CSV, and atomic metadata JSON."""

    fieldnames = [
        "order",
        "page",
        "row",
        "column",
        "figure",
        "targets",
        "special",
        "ideal_decision",
        "real_decision",
        "correctness",
        "legacy_interval_seconds",
        "flip_to_key_rt_seconds",
        "response_wall_time",
        "stim_trigger_code",
        "stim_trigger_status",
        "resp_trigger_code",
        "resp_trigger_status",
    ]
    compatibility_fieldnames = [
        "order",
        "IdealDecision",
        "RealDecision",
        "correctness",
        "time",
        "FigNum",
    ]

    def __init__(
        self,
        directory: Path,
        participant: Participant,
        metadata: dict[str, Any],
        created_at: Optional[datetime] = None,
    ) -> None:
        now = created_at if created_at is not None else datetime.now().astimezone()
        folder_name = participant_folder_name(participant)
        hour_folder = hour_bucket_folder_name(now)
        session_dir = directory / folder_name / hour_folder
        session_dir.mkdir(parents=True, exist_ok=True)
        milliseconds = f"{now.microsecond // 1000:03d}"
        stamp = f"{now.strftime('%Y%m%d-%H%M%S')}-{milliseconds}"
        legacy_stamp = f"{now.strftime('%Y-%m-%d-%H-%M-%S')}-{milliseconds}"
        session_id = uuid.uuid4().hex
        safe_id = safe_filename_part(participant.participant_id, "anonymous")
        safe_name = safe_filename_part(participant.name, "anonymous")
        safe_age = safe_filename_part(
            participant.age if participant.age is not None else "0", "0"
        )
        config = metadata.get("config", {})
        symbol_type = safe_filename_part(config.get("symbol_type", "unknown"))
        figure_count = safe_filename_part(config.get("figure_count", "0"), "0")

        normalized_base = f"session-{stamp}-{safe_id}-{session_id[:8]}"
        legacy_base = (
            f"{legacy_stamp}-{symbol_type}-{safe_name.replace('-', '_')}-"
            f"{safe_id.replace('-', '_')}-{safe_age}fignum{figure_count}-{session_id[:8]}"
        )
        self.participant_dir_name = folder_name
        self.hour_dir_name = hour_folder
        rel_dir = f"{folder_name}/{hour_folder}"
        self.trials_path = session_dir / f"{normalized_base}-trials.csv"
        self.compatibility_path = session_dir / f"{legacy_base}.csv"
        self.metadata_path = session_dir / f"{normalized_base}-metadata.json"

        self._metadata: dict[str, Any] = {
            "schema_version": 3,
            "session_id": session_id,
            "participant_folder": folder_name,
            "hour_folder": hour_folder,
            "participant": asdict(participant),
            **metadata,
            "files": {
                "trials": f"{rel_dir}/{self.trials_path.name}",
                "compatibility_csv": f"{rel_dir}/{self.compatibility_path.name}",
                "metadata": f"{rel_dir}/{self.metadata_path.name}",
            },
            "status": "running",
        }
        self._finalized = False
        self._write_count = 0

        self._trials_handle = self.trials_path.open("x", encoding="utf-8", newline="")
        self._trials_writer = csv.DictWriter(
            self._trials_handle, fieldnames=self.fieldnames
        )
        self._trials_writer.writeheader()
        self._trials_handle.flush()

        self._compat_handle = self.compatibility_path.open(
            "x", encoding="utf-8", newline=""
        )
        self._write_compatibility_header(self._compat_handle)
        self._compat_writer = csv.DictWriter(
            self._compat_handle, fieldnames=self.compatibility_fieldnames
        )
        self._compat_writer.writeheader()
        self._compat_handle.flush()

        self._write_metadata()

    def _write_compatibility_header(self, handle: Any) -> None:
        participant = self._metadata["participant"]
        config = self._metadata.get("config", {})
        writer = csv.writer(handle)
        writer.writerow(["环境信息：请查看同名 metadata JSON"])
        writer.writerow(
            [
                f"姓名：{participant.get('name', '')}",
                f"编号：{participant.get('participant_id', '')}",
                f"年龄：{participant.get('age', '')}",
                f"性别：{participant.get('gender', '')}",
                f"视力：{participant.get('vision', '')}",
                f"是否感染新冠：{participant.get('infection_history', '')}",
            ]
        )
        writer.writerow(
            [
                "测试设定时间(秒)",
                config.get("duration_seconds", ""),
                "图元类型",
                config.get("symbol_type", ""),
                "图元数量",
                config.get("figure_count", ""),
            ]
        )
        writer.writerow(["会话计时摘要请查看 metadata JSON"])

    def append_trial(self, record: TrialRecord) -> None:
        if self._finalized:
            raise RuntimeError("Cannot append after session finalization")
        normalized_row = record.as_dict()
        normalized_row["legacy_interval_seconds"] = (
            f"{record.legacy_interval_seconds:.4f}"
        )
        # Preserve sub-millisecond timing precision (0.1 ms) instead of 2-decimal truncation
        normalized_row["flip_to_key_rt_seconds"] = (
            f"{record.flip_to_key_rt_seconds:.4f}"
        )
        self._trials_writer.writerow(normalized_row)
        self._trials_handle.flush()

        self._compat_writer.writerow(
            {
                "order": record.order,
                "IdealDecision": record.ideal_decision,
                "RealDecision": record.real_decision,
                "correctness": "T" if record.correctness else "F",
                "time": f"{record.legacy_interval_seconds:.4f}",
                "FigNum": record.figure,
            }
        )
        self._compat_handle.flush()

        self._write_count += 1
        if self._write_count % 20 == 0:
            os.fsync(self._trials_handle.fileno())
            os.fsync(self._compat_handle.fileno())

    def finalize(self, summary: SessionSummary, extra: dict[str, Any] | None = None) -> None:
        if self._finalized:
            return
        self._finalized = True
        try:
            for handle in (self._trials_handle, self._compat_handle):
                if not handle.closed:
                    handle.flush()
                    os.fsync(handle.fileno())
                    handle.close()
        except Exception:
            pass

        summary_data = asdict(summary)
        summary_data["status"] = summary.status.value
        self._metadata.update(
            {
                "status": summary.status.value,
                "summary": summary_data,
                "session_ended_wall_time": datetime.now()
                .astimezone()
                .isoformat(timespec="milliseconds"),
            }
        )
        if extra:
            self._metadata.update(extra)
        self._write_metadata()

    def close(self) -> None:
        for handle in (self._trials_handle, self._compat_handle):
            try:
                if not handle.closed:
                    handle.flush()
                    handle.close()
            except Exception:
                pass

    def update_metadata(self, **values: Any) -> None:
        self._metadata.update(values)
        self._write_metadata()

    def _write_metadata(self) -> None:
        temporary = self.metadata_path.with_suffix(self.metadata_path.suffix + ".tmp")
        with temporary.open("w", encoding="utf-8") as handle:
            json.dump(self._metadata, handle, ensure_ascii=False, indent=2, default=str)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, self.metadata_path)
