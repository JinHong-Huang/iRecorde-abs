from __future__ import annotations

import platform
import time
from typing import Any, Optional

import numpy as np

from .base import (
    BaseDeviceAdapter,
    DataChunk,
    DeviceCapability,
    ImpedanceReading,
    classify_impedance_values,
    make_default_layout,
    sanitize_impedance_values,
    validate_channel_layout,
)


class IRecorderAdapter(BaseDeviceAdapter):
    """Adapter for eConEXG.iRecorder (USB8/16/32 and W8/16/32)."""

    def __init__(self) -> None:
        self._dev = None
        self._max_channels = 0
        self._default_channels: list[str] = []
        self._layout: list[dict[str, Any]] = []
        self._channels: list[str] = []
        self._lsl_enabled = False
        self._last_imp_raw_obj: Optional[Any] = None
        self._has_imp_frame = False

    @classmethod
    def capabilities(cls) -> DeviceCapability:
        return DeviceCapability(
            device_key="irecorder",
            display_name="iRecorder (EEG 8/16/32ch)",
            category="amplifier",
            subtypes=["USB8", "USB16", "USB32", "W32", "W8", "W16"],
            available_frequencies={
                "USB8": [500, 1000, 2000],
                "USB16": [500, 1000, 2000],
                "USB32": [500, 1000, 2000],
                "W32": [500],
                "W8": [500],
                "W16": [500],
            },
            supports_scan=True,
            supports_impedance=True,
            supports_battery=True,
            supports_bdf=True,
            supports_lsl=True,
            windows_only_subtypes=[],
            notes="USB8/16/32 & W32 work on Win/macOS/Linux. W8/W16 Bluetooth: Windows/Linux use RFCOMM (supports MAC or MAC:ch); macOS uses native IOBluetooth RFCOMM (pair in System Settings first; 'Not Connected' in System Settings before connecting here is normal).",
        )

    @classmethod
    def scan(cls, subtype: Optional[str] = None) -> list[dict[str, str]]:
        from eConEXG import iRecorder

        dev_type = subtype or "USB32"
        scanner = iRecorder(dev_type=dev_type)
        try:
            scanner.find_devs(duration=None)
            is_fast_local = "USB" in dev_type or (
                dev_type in {"W8", "W16"} and platform.system() == "Darwin"
            )
            max_wait = 1.5 if is_fast_local else 3.5
            deadline = time.monotonic() + max_wait
            grace_deadline: Optional[float] = None
            found_items: list[Any] = []
            seen_ids: set[str] = set()

            while time.monotonic() < deadline:
                batch = scanner.get_devs(verbose=True) or []
                for item in batch:
                    if isinstance(item, list) and len(item) >= 3:
                        dev_id = str(item[-1])
                        display = str(item[0])
                        port_info = str(item[1])
                        label = (
                            f"{display} ({port_info})"
                            if display != port_info and port_info
                            else display
                        )
                    else:
                        dev_id = str(item)
                        label = dev_id
                    if dev_id not in seen_ids:
                        seen_ids.add(dev_id)
                        found_items.append({"id": dev_id, "label": label})
                if found_items:
                    if grace_deadline is None:
                        grace_deadline = min(deadline, time.monotonic() + 0.4)
                    elif time.monotonic() >= grace_deadline:
                        break
                time.sleep(0.15)
            return found_items
        finally:
            try:
                scanner.close_dev()
            except Exception:
                pass

    def connect(
        self,
        target: Optional[str],
        fs: int,
        subtype: Optional[str] = None,
    ) -> dict[str, Any]:
        from eConEXG import iRecorder

        dev_type = subtype or "USB32"
        dev = iRecorder(dev_type=dev_type)
        try:
            dev.set_frequency(fs)
            if not target:
                found = dev.find_devs(duration=2) or []
                if not found:
                    raise RuntimeError(f"No {dev_type} iRecorder device found.")
                target = str(found[0])
            dev.connect_device(target)
        except Exception:
            try:
                dev.close_dev()
            except Exception:
                pass
            raise

        self._dev = dev
        self._lsl_enabled = False
        self._last_imp_raw_obj = None
        self._has_imp_frame = False
        info = dev.get_dev_info()
        ch_map = info.get("ch_info", {})
        ordered = [str(ch_map[k]) for k in sorted(ch_map.keys())]
        self._max_channels = int(info.get("channel", len(ordered)))
        self._default_channels = list(ordered)
        default_layout = make_default_layout(ordered)
        self._layout = [dict(s) for s in default_layout]
        self._channels = list(ordered)
        return {
            "name": str(info.get("name", target)),
            "dev_type": str(info.get("type", dev_type)),
            "fs": int(info.get("fs", fs)),
            "max_channels": self._max_channels,
            "channels": list(self._channels),
            "channel_layout": [dict(s) for s in self._layout],
            "default_channel_layout": default_layout,
            "extra": {"adapter_info": str(info.get("AdapterInfo", ""))},
        }

    def apply_channel_layout(self, layout: list[dict[str, Any]]) -> list[dict[str, Any]]:
        if self._dev is None:
            raise RuntimeError("iRecorder is not connected.")
        normalized = validate_channel_layout(
            layout,
            self._max_channels,
            fallback_labels=self._default_channels,
        )
        ch_dict = {s["hw_index"]: s["label"] for s in normalized if s["enabled"]}
        self._dev.update_channels(ch_dict)
        self._layout = normalized
        self._channels = [s["label"] for s in normalized if s["enabled"]]
        return [dict(s) for s in normalized]

    def disconnect(self) -> None:
        if self._dev is not None:
            try:
                self._dev.close_dev()
            finally:
                self._dev = None
                self._lsl_enabled = False
                self._last_imp_raw_obj = None
                self._has_imp_frame = False

    def start_acquisition(self) -> None:
        if self._dev is None:
            raise RuntimeError("iRecorder is not connected.")
        self._dev.start_acquisition_data(with_q=True)

    def stop_acquisition(self) -> None:
        if self._dev is not None:
            self._dev.stop_acquisition()
            self._lsl_enabled = False

    def read_chunk(self, timeout: float = 0.02) -> Optional[DataChunk]:
        if self._dev is None:
            return None
        frames = self._dev.get_data(timeout=timeout)
        if not frames:
            return None
        arr = np.asarray(frames, dtype=np.float32)
        if arr.ndim != 2 or arr.shape[1] < 2:
            return None
        eeg = arr[:, :-1]
        trig_col = arr[:, -1]
        triggers = [
            (int(idx), int(val))
            for idx, val in enumerate(trig_col)
            if val > 0
        ]
        return DataChunk(eeg=eeg, triggers=triggers)

    def start_impedance(self) -> None:
        if self._dev is None:
            raise RuntimeError("iRecorder is not connected.")
        try:
            pre_ref = self._dev.get_impedance()
        except Exception:
            pre_ref = None
        self._dev.start_acquisition_impedance()
        self._last_imp_raw_obj = pre_ref
        self._has_imp_frame = False

    def impedance_expected_interval_ms(self) -> int:
        return 2000

    def read_impedance(self) -> Optional[list[Optional[float]]]:
        if self._dev is None:
            return None
        return sanitize_impedance_values(self._dev.get_impedance())

    def read_impedance_snapshot(self) -> ImpedanceReading:
        expected = self.impedance_expected_interval_ms()
        if self._dev is None:
            return ImpedanceReading(expected_refresh_ms=expected)
        raw = self._dev.get_impedance()
        if raw is None:
            return ImpedanceReading(expected_refresh_ms=expected)
        is_fresh = raw is not self._last_imp_raw_obj
        if not is_fresh and not self._has_imp_frame:
            return ImpedanceReading(expected_refresh_ms=expected)
        if is_fresh:
            self._last_imp_raw_obj = raw
            self._has_imp_frame = True
        values, statuses = classify_impedance_values(raw)
        return ImpedanceReading(
            values=values,
            statuses=statuses,
            is_fresh=is_fresh,
            expected_refresh_ms=expected,
        )

    def get_battery(self) -> Optional[int]:
        if self._dev is None:
            return None
        return int(self._dev.get_battery_value())

    def get_packet_drop(self) -> int:
        if self._dev is None:
            return 0
        return int(self._dev.get_packet_drop_times())

    def start_bdf(self, filepath: str) -> str:
        if self._dev is None:
            raise RuntimeError("iRecorder is not connected.")
        if not filepath.lower().endswith(".bdf"):
            filepath += ".bdf"
        self._dev.create_bdf_file(filepath)
        return filepath

    def stop_bdf(self) -> None:
        if self._dev is not None:
            self._dev.close_bdf_file()

    def send_bdf_marker(self, label: str) -> None:
        if self._dev is not None:
            self._dev.send_bdf_marker(label)

    def set_lsl(self, enabled: bool) -> bool:
        if self._dev is None:
            raise RuntimeError("iRecorder is not connected.")
        if enabled and not self._lsl_enabled:
            self._dev.open_lsl_stream()
            self._lsl_enabled = True
        elif not enabled and self._lsl_enabled:
            self._dev.close_lsl_stream()
            self._lsl_enabled = False
        return self._lsl_enabled
