from __future__ import annotations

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


class ISensysSAdapter(BaseDeviceAdapter):
    """Adapter for eConEXG.iSensysS (USB 136ch EEG+EMG)."""

    def __init__(self) -> None:
        self._dev = None
        self._fs = 1000
        self._default_channels = [f"EEG{i + 1}" for i in range(128)] + [
            f"EMG{i + 1}" for i in range(8)
        ]
        self._max_channels = len(self._default_channels)
        self._layout: list[dict[str, Any]] = make_default_layout(self._default_channels)
        self._active_hw_indices: list[int] = list(range(self._max_channels))
        self._channels = list(self._default_channels)
        self._bdf_writer = None
        self._lsl_enabled = False
        self._last_imp_raw_obj: Optional[Any] = None
        self._has_imp_frame = False

    @classmethod
    def capabilities(cls) -> DeviceCapability:
        return DeviceCapability(
            device_key="isensyss",
            display_name="iSensysS (USB 136ch)",
            category="amplifier",
            subtypes=["iSensysS"],
            available_frequencies={"iSensysS": [250, 500, 1000, 2000, 4000, 8000]},
            supports_scan=False,
            supports_impedance=True,
            supports_battery=True,
            supports_bdf=True,
            supports_lsl=True,
            notes="Direct USB connection (libusb). Connects immediately upon clicking Connect.",
        )

    def connect(
        self,
        target: Optional[str],
        fs: int,
        subtype: Optional[str] = None,
    ) -> dict[str, Any]:
        from eConEXG import iSensysS

        dev = iSensysS(fs)
        flag = dev.get_dev_flag()
        if (flag and flag.startswith("Error")) or not dev.is_alive():
            try:
                dev.close_dev()
            except Exception:
                pass
            raise RuntimeError(flag or "Failed to connect to iSensysS USB device.")

        self._dev = dev
        self._fs = fs
        self._lsl_enabled = False
        self._last_imp_raw_obj = None
        self._has_imp_frame = False
        default_layout = make_default_layout(self._default_channels)
        self._layout = [dict(s) for s in default_layout]
        self._active_hw_indices = list(range(self._max_channels))
        self._channels = list(self._default_channels)
        return {
            "name": target or "iSensysS-USB",
            "dev_type": "iSensysS",
            "fs": fs,
            "max_channels": self._max_channels,
            "channels": list(self._channels),
            "channel_layout": [dict(s) for s in self._layout],
            "default_channel_layout": default_layout,
            "extra": {"usb": True},
        }

    def apply_channel_layout(self, layout: list[dict[str, Any]]) -> list[dict[str, Any]]:
        if self._dev is None:
            raise RuntimeError("iSensysS is not connected.")
        normalized = validate_channel_layout(
            layout,
            self._max_channels,
            fallback_labels=self._default_channels,
        )
        self._layout = normalized
        self._active_hw_indices = [s["hw_index"] for s in normalized if s["enabled"]]
        self._channels = [s["label"] for s in normalized if s["enabled"]]
        return [dict(s) for s in normalized]

    def disconnect(self) -> None:
        self.stop_bdf()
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
            raise RuntimeError("iSensysS is not connected.")
        self._dev.start_acquisition_data()

    def stop_acquisition(self) -> None:
        self.stop_bdf()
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
        if arr.ndim != 2 or arr.shape[1] < 137:
            return None
        if self._bdf_writer is not None:
            cols = self._active_hw_indices + [136]
            self._bdf_writer.write_chunk(arr[:, cols].tolist())
        eeg = arr[:, self._active_hw_indices]
        trig_col = arr[:, 136]
        triggers = [
            (int(idx), int(val))
            for idx, val in enumerate(trig_col)
            if val > 0
        ]
        return DataChunk(eeg=eeg, triggers=triggers)

    def start_impedance(self) -> None:
        if self._dev is None:
            raise RuntimeError("iSensysS is not connected.")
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
        raw = self._dev.get_impedance()
        if raw is None:
            return None
        selected = [raw[idx] if idx < len(raw) else None for idx in self._active_hw_indices]
        return sanitize_impedance_values(selected)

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
        selected = [raw[idx] if idx < len(raw) else None for idx in self._active_hw_indices]
        values, statuses = classify_impedance_values(selected)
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

    def start_bdf(self, filepath: str) -> str:
        if self._dev is None:
            raise RuntimeError("iSensysS is not connected.")
        if self._bdf_writer is not None:
            raise RuntimeError("BDF recording is already active.")
        if not filepath.lower().endswith(".bdf"):
            filepath += ".bdf"
        try:
            from eConEXG.utils.bdfWrapper import bdfSaverIRecorder
        except ImportError as exc:
            raise RuntimeError(
                "pyEDFlib is not installed. Install `eConEXG[bdf]` to enable BDF export."
            ) from exc
        chs_dict = {i: name for i, name in enumerate(self._channels)}
        self._bdf_writer = bdfSaverIRecorder(filepath, chs_dict, self._fs, "iSensysS")
        return filepath

    def stop_bdf(self) -> None:
        if self._bdf_writer is not None:
            try:
                self._bdf_writer.close_bdf()
            finally:
                self._bdf_writer = None

    def send_bdf_marker(self, label: str) -> None:
        if self._bdf_writer is not None:
            self._bdf_writer.write_Annotation(label)

    def set_lsl(self, enabled: bool) -> bool:
        if self._dev is None:
            raise RuntimeError("iSensysS is not connected.")
        if enabled and not self._lsl_enabled:
            chs_dict = {
                s["hw_index"]: s["label"] for s in self._layout if s["enabled"]
            }
            self._dev.open_lsl_stream(chs_dict)
            self._lsl_enabled = True
        elif not enabled and self._lsl_enabled:
            self._dev.close_lsl_stream()
            self._lsl_enabled = False
        return self._lsl_enabled


class ISensysCAdapter(BaseDeviceAdapter):
    """Adapter for eConEXG.iSensysC (LAN WebSocket + LSL 78ch)."""

    def __init__(self) -> None:
        self._dev = None
        self._max_channels = 78
        self._default_channels: list[str] = []
        self._layout: list[dict[str, Any]] = []
        self._active_hw_indices: list[int] = []
        self._channels: list[str] = []
        self._n_signal_channels = 78

    @classmethod
    def capabilities(cls) -> DeviceCapability:
        return DeviceCapability(
            device_key="isensysc",
            display_name="iSensysC (LAN Web + LSL)",
            category="amplifier",
            subtypes=["iSensysC"],
            available_frequencies={"iSensysC": [250, 500, 1000, 2000, 4000, 8000]},
            supports_scan=True,
            supports_impedance=True,
            supports_battery=True,
            supports_bdf=True,
            supports_lsl=False,
            notes="Discovers device via LSL in LAN and streams via WebSocket + LSL. BDF uses device-side offline recording.",
        )

    @classmethod
    def scan(cls, subtype: Optional[str] = None) -> list[dict[str, str]]:
        from eConEXG import iSensysC

        if iSensysC is None:
            raise RuntimeError(
                "iSensysC requires pylsl and the native liblsl library, which is unavailable on this platform."
            )
        devs = iSensysC.find_devs() or []
        return [{"id": str(name), "label": str(name)} for name in devs]

    def connect(
        self,
        target: Optional[str],
        fs: int,
        subtype: Optional[str] = None,
    ) -> dict[str, Any]:
        from eConEXG import iSensysC

        if iSensysC is None:
            raise RuntimeError(
                "iSensysC requires pylsl and the native liblsl library, which is unavailable on this platform."
            )
        if not target:
            found = iSensysC.find_devs() or []
            if not found:
                raise RuntimeError("No iSensysC device found on the local network.")
            target = str(found[0])

        dev = iSensysC(target)
        try:
            dev.connect_device()
            dev.connect_lsl()
            dev.set_frequency(fs)
            info = dev.get_dev_info()
            headers = dev.get_channel_headers()
        except Exception:
            try:
                dev.close_dev()
            except Exception:
                pass
            raise

        self._dev = dev
        ordered_keys = sorted(headers.keys(), key=lambda k: int(k))
        ordered = [str(headers[k].get("label", f"CH{k}")) for k in ordered_keys]
        self._default_channels = list(ordered)
        self._max_channels = len(ordered)
        self._n_signal_channels = len(ordered)
        default_layout = make_default_layout(ordered)
        self._layout = [dict(s) for s in default_layout]
        self._active_hw_indices = list(range(self._max_channels))
        self._channels = list(ordered)
        return {
            "name": str(info.get("name", target)),
            "dev_type": "iSensysC",
            "fs": int(dev.fs),
            "max_channels": self._max_channels,
            "channels": list(self._channels),
            "channel_layout": [dict(s) for s in self._layout],
            "default_channel_layout": default_layout,
            "extra": {"offline_recording": bool(info.get("offline_recording", False))},
        }

    def apply_channel_layout(self, layout: list[dict[str, Any]]) -> list[dict[str, Any]]:
        if self._dev is None:
            raise RuntimeError("iSensysC is not connected.")
        normalized = validate_channel_layout(
            layout,
            self._max_channels,
            fallback_labels=self._default_channels,
        )
        ch_dict = {str(s["hw_index"]): s["label"] for s in normalized if s["enabled"]}
        self._dev.update_channels(ch_dict)
        self._layout = normalized
        self._active_hw_indices = [s["hw_index"] for s in normalized if s["enabled"]]
        self._channels = [s["label"] for s in normalized if s["enabled"]]
        return [dict(s) for s in normalized]

    def disconnect(self) -> None:
        if self._dev is not None:
            try:
                self._dev.close_dev()
            finally:
                self._dev = None

    def start_acquisition(self) -> None:
        if self._dev is None:
            raise RuntimeError("iSensysC is not connected.")
        self._dev.start_acquisition_data()

    def stop_acquisition(self) -> None:
        if self._dev is not None:
            self._dev.stop_acquisition()

    def read_chunk(self, timeout: float = 0.02) -> Optional[DataChunk]:
        if self._dev is None:
            return None
        frames = self._dev.get_data(timeout=timeout)
        if not frames:
            return None
        arr = np.asarray(frames, dtype=np.float32)
        if arr.ndim != 2 or arr.shape[1] < 2:
            return None
        valid_indices = [i for i in self._active_hw_indices if i < arr.shape[1]]
        eeg = arr[:, valid_indices]
        triggers: list[tuple[int, int]] = []
        if arr.shape[1] > self._n_signal_channels:
            trig_col = arr[:, -1]
            triggers = [
                (int(idx), int(val))
                for idx, val in enumerate(trig_col)
                if val > 0
            ]
        return DataChunk(eeg=eeg, triggers=triggers)

    def start_impedance(self) -> None:
        if self._dev is None:
            raise RuntimeError("iSensysC is not connected.")
        self._dev.start_acquisition_impedance()

    def impedance_expected_interval_ms(self) -> int:
        return 2000

    def read_impedance(self) -> Optional[list[Optional[float]]]:
        if self._dev is None:
            return None
        raw = self._dev.get_impedance()
        if raw is None:
            return None
        selected = [raw[idx] if idx < len(raw) else None for idx in self._active_hw_indices]
        return sanitize_impedance_values(selected)

    def read_impedance_snapshot(self) -> ImpedanceReading:
        expected = self.impedance_expected_interval_ms()
        if self._dev is None:
            return ImpedanceReading(expected_refresh_ms=expected)
        raw = self._dev.get_impedance()
        if raw is None:
            return ImpedanceReading(expected_refresh_ms=expected)
        selected = [raw[idx] if idx < len(raw) else None for idx in self._active_hw_indices]
        values, statuses = classify_impedance_values(selected)
        return ImpedanceReading(
            values=values,
            statuses=statuses,
            is_fresh=True,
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
            raise RuntimeError("iSensysC is not connected.")
        from pathlib import Path

        filename = Path(filepath).name
        self._dev.create_offline_file(filename)
        return filename

    def stop_bdf(self) -> None:
        if self._dev is not None and getattr(self._dev, "offline_recording", False):
            self._dev.close_offline_file()
