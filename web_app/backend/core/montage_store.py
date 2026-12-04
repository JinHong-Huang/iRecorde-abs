from __future__ import annotations

import json
import re
import time
from datetime import datetime
from pathlib import Path
from threading import Lock
from typing import Any, Optional, TypedDict


class ChannelSlot(TypedDict):
    hw_index: int
    label: str
    enabled: bool


BUILTIN_PRESETS: list[dict[str, Any]] = [
    {
        "id": "builtin_mi_8ch",
        "name": "8导 · 运动想象 MI (C3/C4)",
        "description": "双手/左右肢体运动想象常用导联（10-10）",
        "max_channels": 8,
        "montage_system": "10-10",
        "builtin": True,
        "updated_at": "2026-01-01T00:00:00",
        "channels": [
            {"hw_index": i, "label": lbl, "enabled": True}
            for i, lbl in enumerate(["FC3", "FC4", "C3", "Cz", "C4", "CP3", "CP4", "Pz"])
        ],
    },
    {
        "id": "builtin_ssvep_8ch",
        "name": "8导 · 视觉 SSVEP (枕叶)",
        "description": "稳态视觉诱发电位枕顶区导联（10-10）",
        "max_channels": 8,
        "montage_system": "10-10",
        "builtin": True,
        "updated_at": "2026-01-01T00:00:00",
        "channels": [
            {"hw_index": i, "label": lbl, "enabled": True}
            for i, lbl in enumerate(["PO7", "PO3", "POz", "PO4", "PO8", "O1", "Oz", "O2"])
        ],
    },
    {
        "id": "builtin_p300_8ch",
        "name": "8导 · 经典 P300",
        "description": "事件相关电位 P300 经典中线+顶枕导联（10-20）",
        "max_channels": 8,
        "montage_system": "10-20",
        "builtin": True,
        "updated_at": "2026-01-01T00:00:00",
        "channels": [
            {"hw_index": i, "label": lbl, "enabled": True}
            for i, lbl in enumerate(["Fz", "Cz", "P3", "Pz", "P4", "O1", "Oz", "O2"])
        ],
    },
    {
        "id": "builtin_frontal_8ch",
        "name": "8导 · 额叶专注/睡眠",
        "description": "前额与额区专注度/情绪/睡眠监测导联（10-10）",
        "max_channels": 8,
        "montage_system": "10-10",
        "builtin": True,
        "updated_at": "2026-01-01T00:00:00",
        "channels": [
            {"hw_index": i, "label": lbl, "enabled": True}
            for i, lbl in enumerate(["Fp1", "Fp2", "AF3", "AF4", "F3", "F4", "F7", "F8"])
        ],
    },
    {
        "id": "builtin_1020_16ch",
        "name": "16导 · 国际 10-20 标准",
        "description": "标准 16 通道全脑覆盖导联",
        "max_channels": 16,
        "montage_system": "10-20",
        "builtin": True,
        "updated_at": "2026-01-01T00:00:00",
        "channels": [
            {"hw_index": i, "label": lbl, "enabled": True}
            for i, lbl in enumerate(
                [
                    "Fp1", "Fp2", "F3", "Fz", "F4", "T7", "C3", "Cz",
                    "C4", "T8", "P3", "Pz", "P4", "O1", "Oz", "O2",
                ]
            )
        ],
    },
    {
        "id": "builtin_1010_32ch",
        "name": "32导 · 国际 10-10 标准",
        "description": "标准 32 通道高密度脑电导联（同 iRecorder 32ch 默认）",
        "max_channels": 32,
        "montage_system": "10-10",
        "builtin": True,
        "updated_at": "2026-01-01T00:00:00",
        "channels": [
            {"hw_index": i, "label": lbl, "enabled": True}
            for i, lbl in enumerate(
                [
                    "Fp1", "AF3", "F7", "F3", "FC1", "FC5", "T7", "C3",
                    "Cz", "FC2", "FC6", "F8", "F4", "Fz", "AF4", "Fp2",
                    "O2", "PO4", "P4", "P8", "CP6", "CP2", "C4", "T8",
                    "CP5", "CP1", "Pz", "P3", "P7", "PO3", "O1", "Oz",
                ]
            )
        ],
    },
]

_SAFE_ID_RE = re.compile(r"[^a-zA-Z0-9_-]+")


def _sanitize_id(raw: str) -> str:
    cleaned = _SAFE_ID_RE.sub("_", raw.strip()).strip("_")
    return cleaned[:64]


def _validate_slots(channels: list[dict[str, Any]], max_channels: int) -> list[ChannelSlot]:
    if max_channels < 1:
        raise ValueError("max_channels must be at least 1.")
    seen: set[int] = set()
    normalized: list[ChannelSlot] = []
    enabled_count = 0

    for item in channels:
        hw_index = int(item["hw_index"])
        if hw_index < 0 or hw_index >= max_channels:
            raise ValueError(f"hw_index {hw_index} exceeds device channel range 0..{max_channels - 1}.")
        if hw_index in seen:
            raise ValueError(f"Duplicate hw_index {hw_index} in montage.")
        seen.add(hw_index)

        enabled = bool(item.get("enabled", True))
        label = str(item.get("label", "")).strip()
        if enabled:
            if not label:
                raise ValueError(f"Enabled channel #{hw_index + 1} must have a non-empty electrode label.")
            enabled_count += 1
        elif not label:
            label = f"CH{hw_index + 1}"

        normalized.append({"hw_index": hw_index, "label": label, "enabled": enabled})

    if enabled_count < 1:
        raise ValueError("At least 1 channel must be enabled in a montage preset.")

    normalized.sort(key=lambda s: s["hw_index"])
    return normalized


class MontageStore:
    """Manages local user montage presets and built-in academic templates."""

    def __init__(self, montages_dir: Path) -> None:
        self._lock = Lock()
        self._dir = montages_dir

    @property
    def montages_dir(self) -> Path:
        return self._dir

    def set_montages_dir(self, path: Path) -> None:
        with self._lock:
            self._dir = path

    def _last_used_file(self) -> Path:
        return self._dir / "_last_used.json"

    def _last_layouts_file(self) -> Path:
        return self._dir / "_last_layouts.json"

    def _device_key(self, device_key: str, subtype: Optional[str]) -> str:
        return f"{device_key}:{subtype}" if subtype else device_key

    def get_preset(self, preset_id: str) -> Optional[dict[str, Any]]:
        for preset in self.list_presets():
            if str(preset.get("id")) == preset_id:
                return preset
        return None

    def list_presets(self) -> list[dict[str, Any]]:
        with self._lock:
            user_presets: list[dict[str, Any]] = []
            if self._dir.is_dir():
                for path in self._dir.glob("*.json"):
                    if path.name.startswith("_"):
                        continue
                    try:
                        data = json.loads(path.read_text(encoding="utf-8"))
                        if isinstance(data, dict) and "channels" in data:
                            data["builtin"] = False
                            user_presets.append(data)
                    except Exception:
                        continue
            user_presets.sort(key=lambda item: str(item.get("updated_at", "")), reverse=True)
            builtins = [json.loads(json.dumps(item)) for item in BUILTIN_PRESETS]
            return user_presets + builtins

    def save_preset(
        self,
        name: str,
        channels: list[dict[str, Any]],
        max_channels: int,
        montage_system: str = "10-10",
        description: str = "",
        preset_id: Optional[str] = None,
    ) -> dict[str, Any]:
        clean_name = name.strip()
        if not clean_name:
            raise ValueError("Preset name cannot be empty.")

        normalized_channels = _validate_slots(channels, max_channels)
        if montage_system not in {"10-20", "10-10", "10-5"}:
            montage_system = "10-10"

        slug = _sanitize_id(preset_id or "")
        if not slug or slug.startswith("builtin_"):
            base_slug = _sanitize_id(clean_name) or "montage"
            slug = f"user_{base_slug}_{int(time.time() * 1000) % 1000000}"

        preset = {
            "id": slug,
            "name": clean_name,
            "description": description.strip(),
            "max_channels": int(max_channels),
            "montage_system": montage_system,
            "builtin": False,
            "updated_at": datetime.now().isoformat(timespec="seconds"),
            "channels": normalized_channels,
        }

        with self._lock:
            self._dir.mkdir(parents=True, exist_ok=True)
            target = self._dir / f"{slug}.json"
            tmp = self._dir / f".{slug}.json.tmp"
            tmp.write_text(json.dumps(preset, ensure_ascii=False, indent=2), encoding="utf-8")
            tmp.replace(target)

        return preset

    def delete_preset(self, preset_id: str) -> None:
        if preset_id.startswith("builtin_"):
            raise ValueError("Built-in academic templates cannot be deleted.")
        slug = _sanitize_id(preset_id)
        if not slug:
            raise ValueError("Invalid preset id.")
        with self._lock:
            target = self._dir / f"{slug}.json"
            if not target.is_file():
                raise FileNotFoundError(f"Montage preset '{preset_id}' not found.")
            target.unlink()

    def get_last_used_map(self) -> dict[str, str]:
        with self._lock:
            f = self._last_used_file()
            if not f.is_file():
                return {}
            try:
                data = json.loads(f.read_text(encoding="utf-8"))
                return {str(k): str(v) for k, v in data.items()} if isinstance(data, dict) else {}
            except Exception:
                return {}

    def set_last_used(self, device_key: str, subtype: Optional[str], preset_id: str) -> None:
        key = self._device_key(device_key, subtype)
        with self._lock:
            self._dir.mkdir(parents=True, exist_ok=True)
            f = self._last_used_file()
            mapping: dict[str, str] = {}
            if f.is_file():
                try:
                    loaded = json.loads(f.read_text(encoding="utf-8"))
                    if isinstance(loaded, dict):
                        mapping = {str(k): str(v) for k, v in loaded.items()}
                except Exception:
                    mapping = {}
            mapping[key] = preset_id
            tmp = self._dir / "._last_used.json.tmp"
            tmp.write_text(json.dumps(mapping, ensure_ascii=False, indent=2), encoding="utf-8")
            tmp.replace(f)

    def clear_last_used(self, device_key: str, subtype: Optional[str]) -> None:
        key = self._device_key(device_key, subtype)
        with self._lock:
            f = self._last_used_file()
            if not f.is_file():
                return
            try:
                loaded = json.loads(f.read_text(encoding="utf-8"))
                mapping = {str(k): str(v) for k, v in loaded.items()} if isinstance(loaded, dict) else {}
            except Exception:
                return
            if key not in mapping:
                return
            del mapping[key]
            tmp = self._dir / "._last_used.json.tmp"
            tmp.write_text(json.dumps(mapping, ensure_ascii=False, indent=2), encoding="utf-8")
            tmp.replace(f)

    def get_last_layouts_map(self) -> dict[str, dict[str, Any]]:
        with self._lock:
            f = self._last_layouts_file()
            raw_map: dict[str, dict[str, Any]] = {}
            if f.is_file():
                try:
                    loaded = json.loads(f.read_text(encoding="utf-8"))
                    if isinstance(loaded, dict):
                        for k, v in loaded.items():
                            if isinstance(v, dict) and isinstance(v.get("channels"), list):
                                raw_map[str(k)] = v
                except Exception:
                    raw_map = {}

        # Backfill entries that only exist in legacy _last_used.json
        legacy = self.get_last_used_map()
        if legacy:
            presets_by_id = {str(p.get("id")): p for p in self.list_presets()}
            for dev_k, pid in legacy.items():
                if dev_k in raw_map:
                    continue
                preset = presets_by_id.get(pid)
                if preset is None:
                    continue
                raw_map[dev_k] = {
                    "preset_id": pid,
                    "preset_name": str(preset.get("name", "")),
                    "max_channels": int(preset.get("max_channels", len(preset.get("channels", [])))),
                    "montage_system": str(preset.get("montage_system", "10-10")),
                    "channels": preset.get("channels", []),
                    "updated_at": str(preset.get("updated_at", "")),
                }
        return raw_map

    def get_last_layout(
        self,
        device_key: str,
        subtype: Optional[str],
    ) -> Optional[dict[str, Any]]:
        layouts = self.get_last_layouts_map()
        full_key = self._device_key(device_key, subtype)
        if full_key in layouts:
            return layouts[full_key]
        if subtype and device_key in layouts:
            return layouts[device_key]
        return None

    def set_last_layout(
        self,
        device_key: str,
        subtype: Optional[str],
        channels: list[dict[str, Any]],
        max_channels: int,
        preset_id: Optional[str] = None,
        preset_name: Optional[str] = None,
        montage_system: Optional[str] = None,
    ) -> dict[str, Any]:
        normalized_channels = _validate_slots(channels, max_channels)
        key = self._device_key(device_key, subtype)
        entry: dict[str, Any] = {
            "preset_id": preset_id,
            "preset_name": preset_name,
            "max_channels": int(max_channels),
            "montage_system": montage_system if montage_system in {"10-20", "10-10", "10-5"} else "10-10",
            "channels": normalized_channels,
            "updated_at": datetime.now().isoformat(timespec="seconds"),
        }
        with self._lock:
            self._dir.mkdir(parents=True, exist_ok=True)
            f = self._last_layouts_file()
            mapping: dict[str, Any] = {}
            if f.is_file():
                try:
                    loaded = json.loads(f.read_text(encoding="utf-8"))
                    if isinstance(loaded, dict):
                        mapping = loaded
                except Exception:
                    mapping = {}
            mapping[key] = entry
            tmp = self._dir / "._last_layouts.json.tmp"
            tmp.write_text(json.dumps(mapping, ensure_ascii=False, indent=2), encoding="utf-8")
            tmp.replace(f)

        if preset_id:
            self.set_last_used(device_key, subtype, preset_id)
        else:
            self.clear_last_used(device_key, subtype)
        return entry
