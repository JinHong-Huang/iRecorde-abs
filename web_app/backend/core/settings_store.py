from __future__ import annotations

import copy
import json
from pathlib import Path
from threading import Lock
from typing import Any


DEFAULT_SETTINGS: dict[str, Any] = {
    "theme": "dark",
    "locale": "zh",
    "waveform": {
        "window_sec": 5,
        "scale_uv": 100,
        "page_size": 16,
        "sweep_mode": "sweep",
        "line_width": "normal",
        "filter": {
            "detrend": True,
            "notch_hz": 50.0,
            "mode": "bandpass",
            "low_hz": 1.0,
            "high_hz": 46.0,
            "order": 4,
            "highpass_hz": 1.0,
            "lowpass_hz": 46.0,
            "channel_overrides": {},
        },
    },
    "device": {
        "device_key": "mock",
        "subtype": "Mock-16",
        "fs": 500,
        "manual_target": "",
    },
    "montage": {
        "system": "10-10",
        "show_guides": True,
        "show_lobes": False,
        "offline_max_channels": 8,
    },
    "impedance": {
        "view_mode": "scalp",
    },
    "trigger": {
        "kind": "wired",
        "port": "",
    },
}


_ATOMIC_DICT_KEYS = {"channel_overrides"}


def deep_merge(base: dict[str, Any], patch: dict[str, Any]) -> dict[str, Any]:
    """Recursively merge patch into a deep copy of base."""
    result = copy.deepcopy(base)
    for key, val in patch.items():
        if (
            key not in _ATOMIC_DICT_KEYS
            and key in result
            and isinstance(result[key], dict)
            and isinstance(val, dict)
        ):
            result[key] = deep_merge(result[key], val)
        else:
            result[key] = copy.deepcopy(val)
    return result


class SettingsStore:
    """Thread-safe JSON persistence for UI and signal display preferences."""

    def __init__(self, settings_file: Path) -> None:
        self._lock = Lock()
        self._file = settings_file

    @property
    def settings_file(self) -> Path:
        return self._file

    def set_settings_file(self, path: Path) -> None:
        with self._lock:
            self._file = path

    def _read_unlocked(self) -> dict[str, Any]:
        if not self._file.is_file():
            return copy.deepcopy(DEFAULT_SETTINGS)
        try:
            raw = json.loads(self._file.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                wf = raw.get("waveform")
                if isinstance(wf, dict) and isinstance(wf.get("filter"), dict):
                    filt = wf["filter"]
                    if "mode" not in filt:
                        hp = filt.get("highpass_hz")
                        lp = filt.get("lowpass_hz")
                        filt["low_hz"] = hp
                        filt["high_hz"] = lp
                        filt["mode"] = (
                            "bandpass" if (hp is not None or lp is not None) else "off"
                        )
                return deep_merge(DEFAULT_SETTINGS, raw)
        except Exception:
            pass
        return copy.deepcopy(DEFAULT_SETTINGS)

    def _write_unlocked(self, data: dict[str, Any]) -> None:
        self._file.parent.mkdir(parents=True, exist_ok=True)
        tmp = self._file.with_name(f".{self._file.name}.tmp")
        tmp.write_text(
            json.dumps(data, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        tmp.replace(self._file)

    def load(self) -> dict[str, Any]:
        with self._lock:
            return self._read_unlocked()

    def update(self, patch: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(patch, dict):
            raise ValueError("Settings patch must be a JSON object.")
        with self._lock:
            current = self._read_unlocked()
            merged = deep_merge(current, patch)
            self._write_unlocked(merged)
            return merged

    def reset(self) -> dict[str, Any]:
        with self._lock:
            fresh = copy.deepcopy(DEFAULT_SETTINGS)
            self._write_unlocked(fresh)
            return fresh
