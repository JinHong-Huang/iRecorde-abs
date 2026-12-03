"""Read-only integrity audit and explicit retry of finalized session uploads."""
from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path

from .network import NetworkConfig, upload_files


def session_files(metadata_path: Path, metadata: dict) -> list[Path]:
    directory = metadata_path.resolve().parent
    paths = []
    for key in ("trials", "compatibility_csv"):
        name = metadata["files"][key]
        path = (directory / name).resolve()
        if path.parent != directory:
            raise ValueError("Session file must be in the metadata directory")
        paths.append(path)
    return [*paths, metadata_path.resolve()]


def audit_session(metadata_path: Path) -> dict:
    metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
    trials_path, compatibility_path, _ = session_files(metadata_path, metadata)
    with trials_path.open(encoding="utf-8", newline="") as handle:
        trials = list(csv.DictReader(handle))
    with compatibility_path.open(encoding="utf-8", newline="") as handle:
        for _ in range(4):
            next(handle)
        legacy = list(csv.DictReader(handle))
    issues = []
    if len(trials) != len(legacy):
        issues.append("CSV row counts differ; preserve both originals for recovery")
    for index, (trial, old) in enumerate(zip(trials, legacy), 1):
        if (trial.get("order") != str(index) or old.get("order") != str(index)
                or trial.get("ideal_decision") != old.get("IdealDecision")
                or trial.get("real_decision") != old.get("RealDecision")
                or trial.get("figure") != old.get("FigNum")
                or trial.get("legacy_interval_seconds") != old.get("time")
                or trial.get("correctness") not in ("True", "False")
                or old.get("correctness") != ("T" if trial.get("correctness") == "True" else "F")):
            issues.append(f"CSV mismatch at trial {index}")
    status = metadata.get("status")
    if status == "running":
        issues.append("Session is active or was interrupted; confirm process has stopped before recovery")
    elif status not in ("completed", "aborted", "failed"):
        issues.append("Unknown session status")
    elif metadata.get("summary", {}).get("response_count") != len(trials):
        issues.append("Summary count differs from trials")
    return {"status": status, "trial_count": len(trials), "compatibility_count": len(legacy),
            "consistent": not issues, "issues": issues}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("audit", "retry-upload"))
    parser.add_argument("metadata", type=Path)
    args = parser.parse_args()
    report = audit_session(args.metadata)
    if args.action == "retry-upload":
        if not report["consistent"]:
            print(json.dumps(report, ensure_ascii=False, indent=2))
            return 1
        metadata = json.loads(args.metadata.read_text(encoding="utf-8"))
        result = upload_files(NetworkConfig.from_environment(), session_files(args.metadata, metadata))
        # Keep finalized originals immutable; save retry evidence separately.
        receipt = args.metadata.with_name(args.metadata.stem + "-upload-retry.json")
        receipt.write_text(json.dumps(result.as_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps(result.as_dict(), ensure_ascii=False, indent=2))
        return 0 if result.status == "completed" else 1
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["consistent"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
