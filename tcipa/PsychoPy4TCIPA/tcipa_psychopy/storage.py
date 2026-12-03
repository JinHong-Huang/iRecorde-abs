from __future__ import annotations

import csv
import json
import os
import re
import uuid
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from typing import Any

from .models import Participant, SessionSummary, TrialRecord


RESERVED_FILENAME_NAMES = {
    "CON", "PRN", "AUX", "NUL", *(f"COM{number}" for number in range(1, 10)),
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


class LocalSessionWriter:
    """Append trials to both normalized and legacy-compatible CSV files."""

    fieldnames = [
        "order", "page", "row", "column", "figure", "targets", "special", "ideal_decision",
        "real_decision", "correctness", "legacy_interval_seconds", "flip_to_key_rt_seconds",
        "response_wall_time",
    ]
    compatibility_fieldnames = [
        "order", "IdealDecision", "RealDecision", "correctness", "time", "FigNum",
    ]

    def __init__(self, directory: Path, participant: Participant, metadata: dict[str, Any]):
        directory.mkdir(parents=True, exist_ok=True)
        now = datetime.now().astimezone()
        milliseconds = f"{now.microsecond // 1000:03d}"
        stamp = f"{now.strftime('%Y%m%d-%H%M%S')}-{milliseconds}"
        legacy_stamp = f"{now.strftime('%Y-%m-%d-%H-%M-%S')}-{milliseconds}"
        session_id = uuid.uuid4().hex
        safe_id = safe_filename_part(participant.participant_id, "anonymous")
        safe_name = safe_filename_part(participant.name, "anonymous")
        safe_age = safe_filename_part(participant.age if participant.age is not None else "0", "0")
        config = metadata.get("config", {})
        symbol_type = safe_filename_part(config.get("symbol_type", "unknown"))
        figure_count = safe_filename_part(config.get("figure_count", "0"), "0")
        normalized_base = f"session-{stamp}-{safe_id}-{session_id[:8]}"
        legacy_base = (
            f"{legacy_stamp}-{symbol_type}-{safe_name.replace('-', '_')}-{safe_id.replace('-', '_')}-{safe_age}"
            f"fignum{figure_count}-{session_id[:8]}"
        )
        self.trials_path = directory / f"{normalized_base}-trials.csv"
        self.compatibility_path = directory / f"{legacy_base}.csv"
        self.metadata_path = directory / f"{normalized_base}-metadata.json"
        self._metadata = {
            "schema_version": 2,
            "session_id": session_id,
            "participant": asdict(participant),
            **metadata,
            "files": {
                "trials": self.trials_path.name,
                "compatibility_csv": self.compatibility_path.name,
                "metadata": self.metadata_path.name,
            },
            "status": "running",
        }
        self._write_header(self.trials_path, self.fieldnames)
        self._write_compatibility_header()
        self._write_metadata()
        self._finalized = False

    @staticmethod
    def _write_header(path: Path, fieldnames: list[str]) -> None:
        with path.open("x", encoding="utf-8", newline="") as handle:
            csv.DictWriter(handle, fieldnames=fieldnames).writeheader()
            handle.flush()
            os.fsync(handle.fileno())

    def _write_compatibility_header(self) -> None:
        participant = self._metadata["participant"]
        config = self._metadata.get("config", {})
        with self.compatibility_path.open("x", encoding="utf-8", newline="") as handle:
            writer = csv.writer(handle)
            writer.writerow(["环境信息：请查看同名 metadata JSON"])
            writer.writerow([
                f"姓名：{participant.get('name', '')}",
                f"编号：{participant.get('participant_id', '')}",
                f"年龄：{participant.get('age', '')}",
                f"性别：{participant.get('gender', '')}",
                f"视力：{participant.get('vision', '')}",
                f"是否感染新冠：{participant.get('infection_history', '')}",
            ])
            writer.writerow([
                "测试设定时间(秒)", config.get("duration_seconds", ""),
                "图元类型", config.get("symbol_type", ""),
                "图元数量", config.get("figure_count", ""),
            ])
            writer.writerow(["会话计时摘要请查看 metadata JSON"])
            writer.writerow(self.compatibility_fieldnames)
            handle.flush()
            os.fsync(handle.fileno())

    def append_trial(self, record: TrialRecord) -> None:
        if self._finalized:
            raise RuntimeError("Cannot append after session finalization")
        normalized_row = record.as_dict()
        normalized_row["legacy_interval_seconds"] = f"{record.legacy_interval_seconds:.4f}"
        normalized_row["flip_to_key_rt_seconds"] = f"{record.flip_to_key_rt_seconds:.2f}"
        with self.trials_path.open("a", encoding="utf-8", newline="") as handle:
            csv.DictWriter(handle, fieldnames=self.fieldnames).writerow(normalized_row)
            handle.flush()
            os.fsync(handle.fileno())
        with self.compatibility_path.open("a", encoding="utf-8", newline="") as handle:
            csv.DictWriter(handle, fieldnames=self.compatibility_fieldnames).writerow({
                "order": record.order,
                "IdealDecision": record.ideal_decision,
                "RealDecision": record.real_decision,
                "correctness": "T" if record.correctness else "F",
                "time": f"{record.legacy_interval_seconds:.4f}",
                "FigNum": record.figure,
            })
            handle.flush()
            os.fsync(handle.fileno())

    def finalize(self, summary: SessionSummary) -> None:
        if self._finalized:
            return
        summary_data = asdict(summary)
        summary_data["status"] = summary.status.value
        self._metadata.update({"status": summary.status.value, "summary": summary_data,
                               "session_ended_wall_time": datetime.now().astimezone().isoformat(timespec="milliseconds")})
        self._write_metadata()
        self._finalized = True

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
