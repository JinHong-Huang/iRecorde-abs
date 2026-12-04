from __future__ import annotations

import math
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

DEFAULT_CH8 = ["FCz", "TP9", "Pz", "POz", "O1", "Oz", "O2", "TP10"]
DEFAULT_CH16 = [
    "Fp1", "Fp2", "F3", "Fz", "F4", "T7", "C3", "Cz",
    "C4", "T8", "P3", "Pz", "P4", "O1", "Oz", "O2",
]
DEFAULT_CH32 = [
    "Fp1", "AF3", "F7", "F3", "FC1", "FC5", "T7", "C3",
    "Cz", "FC2", "FC6", "F8", "F4", "Fz", "AF4", "Fp2",
    "O2", "PO4", "P4", "P8", "CP6", "CP2", "C4", "T8",
    "CP5", "CP1", "Pz", "P3", "P7", "PO3", "O1", "Oz",
]


def _default_channels_for_count(ch_count: int) -> list[str]:
    if ch_count == 8:
        return list(DEFAULT_CH8)
    if ch_count == 16:
        return list(DEFAULT_CH16)
    return list(DEFAULT_CH32[:ch_count])


class MockAdapter(BaseDeviceAdapter):
    """Simulated multi-channel EEG/EXG device for demo, UI dev, and CI tests."""

    def __init__(self) -> None:
        self._connected = False
        self._acquiring = False
        self._impedance_mode = False
        self._fs = 500
        self._subtype = "Mock-16"
        self._max_channels = 16
        self._default_channels: list[str] = []
        self._layout: list[dict[str, Any]] = []
        self._active_hw_indices: list[int] = []
        self._channels: list[str] = []
        self._sample_cursor = 0
        self._last_tick = 0.0
        self._last_trigger_sec = 0.0
        self._rng = np.random.default_rng(42)
        self._bdf_writer = None
        self._bdf_path: Optional[str] = None
        self._lsl_sender = None
        self._lsl_enabled = False
        self._imp_last_gen: float = 0.0
        self._imp_cached_values: Optional[list[Optional[float]]] = None
        self._imp_cached_statuses: list[Any] = []

    @classmethod
    def capabilities(cls) -> DeviceCapability:
        return DeviceCapability(
            device_key="mock",
            display_name="Mock Simulator (Demo)",
            category="simulator",
            subtypes=["Mock-8", "Mock-16", "Mock-32"],
            available_frequencies={
                "Mock-8": [250, 500, 1000, 2000],
                "Mock-16": [250, 500, 1000, 2000],
                "Mock-32": [250, 500, 1000, 2000],
            },
            supports_scan=True,
            supports_impedance=True,
            supports_battery=True,
            supports_bdf=True,
            supports_lsl=True,
            supports_imu=False,
            supports_shock=False,
            notes="Built-in software simulator generating 10Hz/22Hz synthetic EEG, 50Hz line noise, triggers, and impedance.",
        )

    @classmethod
    def scan(cls, subtype: Optional[str] = None) -> list[dict[str, str]]:
        return [{"id": "SIM-001", "label": "Simulated EEG Headset (Demo)"}]

    def connect(
        self,
        target: Optional[str],
        fs: int,
        subtype: Optional[str] = None,
    ) -> dict[str, Any]:
        sub = subtype or "Mock-16"
        ch_count = int(sub.split("-")[-1]) if "-" in sub else 16
        if fs not in [250, 500, 1000, 2000]:
            fs = 500
        self._subtype = sub
        self._fs = fs
        self._max_channels = ch_count
        self._default_channels = _default_channels_for_count(ch_count)
        default_layout = make_default_layout(self._default_channels)
        self._layout = [dict(slot) for slot in default_layout]
        self._active_hw_indices = [s["hw_index"] for s in self._layout if s["enabled"]]
        self._channels = [s["label"] for s in self._layout if s["enabled"]]
        self._connected = True
        self._acquiring = False
        self._impedance_mode = False
        self._imp_last_gen = 0.0
        self._imp_cached_values = None
        self._imp_cached_statuses = []
        self._sample_cursor = 0
        return {
            "name": target or "SIM-001",
            "dev_type": sub,
            "fs": self._fs,
            "max_channels": self._max_channels,
            "channels": list(self._channels),
            "channel_layout": [dict(slot) for slot in self._layout],
            "default_channel_layout": default_layout,
            "extra": {"simulated": True},
        }

    def apply_channel_layout(self, layout: list[dict[str, Any]]) -> list[dict[str, Any]]:
        if not self._connected:
            raise RuntimeError("Mock device not connected.")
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
        self.set_lsl(False)
        self._acquiring = False
        self._impedance_mode = False
        self._imp_last_gen = 0.0
        self._imp_cached_values = None
        self._imp_cached_statuses = []
        self._connected = False

    def start_acquisition(self) -> None:
        if not self._connected:
            raise RuntimeError("Mock device not connected.")
        self._impedance_mode = False
        self._acquiring = True
        now = time.perf_counter()
        self._last_tick = now
        self._last_trigger_sec = now

    def stop_acquisition(self) -> None:
        self.stop_bdf()
        self.set_lsl(False)
        self._acquiring = False
        self._impedance_mode = False

    def read_chunk(self, timeout: float = 0.02) -> Optional[DataChunk]:
        if not self._acquiring:
            time.sleep(min(timeout, 0.02))
            return None

        now = time.perf_counter()
        dt = now - self._last_tick
        target_samples = int(dt * self._fs)
        if target_samples <= 0:
            time.sleep(min(timeout, 0.008))
            now = time.perf_counter()
            dt = now - self._last_tick
            target_samples = int(dt * self._fs)
        if target_samples <= 0:
            return None

        target_samples = min(target_samples, max(1, int(self._fs * 0.2)))
        self._last_tick += target_samples / self._fs

        n_ch = len(self._active_hw_indices)
        idx = self._sample_cursor + np.arange(target_samples, dtype=np.float64)
        t = idx[:, None] / float(self._fs)
        hw_vec = np.asarray(self._active_hw_indices, dtype=np.float64)[None, :]
        ch_phase = hw_vec * 0.45

        alpha = 26.0 * np.sin(2.0 * math.pi * 10.0 * t + ch_phase)
        beta = 9.0 * np.sin(2.0 * math.pi * 22.0 * t + ch_phase * 1.7)
        drift = 18.0 * np.sin(2.0 * math.pi * 0.4 * t + ch_phase * 0.3)
        line_noise = 12.0 * np.sin(2.0 * math.pi * 50.0 * t)
        dc_offset = (hw_vec - self._max_channels / 2.0) * 40.0
        noise = self._rng.normal(0.0, 5.5, size=(target_samples, n_ch))

        eeg = (alpha + beta + drift + line_noise + dc_offset + noise).astype(np.float32)
        self._sample_cursor += target_samples

        triggers: list[tuple[int, int]] = []
        trig_col = np.zeros((target_samples, 1), dtype=np.float32)
        if now - self._last_trigger_sec >= 4.5:
            marker_code = ((self._sample_cursor // max(1, self._fs)) % 4) + 1
            triggers.append((0, int(marker_code)))
            trig_col[0, 0] = float(marker_code)
            self._last_trigger_sec = now

        if self._bdf_writer is not None or self._lsl_sender is not None:
            combined = np.hstack([eeg, trig_col]).tolist()
            if self._bdf_writer is not None:
                self._bdf_writer.write_chunk(combined)
            if self._lsl_sender is not None:
                self._lsl_sender.push_chunk(combined)

        return DataChunk(eeg=eeg, triggers=triggers)

    def start_impedance(self) -> None:
        if not self._connected:
            raise RuntimeError("Mock device not connected.")
        self._acquiring = False
        self._impedance_mode = True
        self._imp_last_gen = 0.0
        self._imp_cached_values = None
        self._imp_cached_statuses = []

    def impedance_expected_interval_ms(self) -> int:
        return 1000

    def _generate_mock_impedance(self) -> list[Optional[float]]:
        n_ch = len(self._active_hw_indices)
        vals: list[Optional[float]] = []
        for idx, hw_i in enumerate(self._active_hw_indices):
            if idx == n_ch - 1 and n_ch >= 4:
                vals.append(math.nan)
                continue
            base = 4200.0 + (hw_i % 6) * 6500.0
            jitter = float(self._rng.uniform(-900.0, 900.0))
            vals.append(max(500.0, base + jitter))
        return vals

    def read_impedance(self) -> Optional[list[Optional[float]]]:
        if not self._impedance_mode:
            return None
        return sanitize_impedance_values(self._generate_mock_impedance())

    def read_impedance_snapshot(self) -> ImpedanceReading:
        expected = self.impedance_expected_interval_ms()
        if not self._impedance_mode:
            return ImpedanceReading(expected_refresh_ms=expected)
        now = time.perf_counter()
        if self._imp_cached_values is None or (now - self._imp_last_gen) >= (expected / 1000.0):
            values, statuses = classify_impedance_values(self._generate_mock_impedance())
            self._imp_cached_values = values
            self._imp_cached_statuses = statuses
            self._imp_last_gen = now
            return ImpedanceReading(
                values=list(values) if values is not None else None,
                statuses=list(statuses),
                is_fresh=True,
                expected_refresh_ms=expected,
            )
        return ImpedanceReading(
            values=list(self._imp_cached_values),
            statuses=list(self._imp_cached_statuses),
            is_fresh=False,
            expected_refresh_ms=expected,
        )

    def get_battery(self) -> Optional[int]:
        return 92 if self._connected else None

    def start_bdf(self, filepath: str) -> str:
        if not self._acquiring:
            raise RuntimeError("Please start data acquisition before recording BDF.")
        if self._bdf_writer is not None:
            raise RuntimeError("BDF recording is already active.")
        if not filepath.lower().endswith(".bdf"):
            filepath += ".bdf"
        try:
            from eConEXG.utils.bdfWrapper import bdfSaverIRecorder
        except ImportError as exc:
            raise RuntimeError(
                f"pyEDFlib is not available ({exc}). Install `eConEXG[bdf]` to enable BDF export."
            ) from exc
        chs_dict = {i: name for i, name in enumerate(self._channels)}
        self._bdf_writer = bdfSaverIRecorder(filepath, chs_dict, self._fs, self._subtype)
        self._bdf_path = filepath
        return filepath

    def stop_bdf(self) -> None:
        if self._bdf_writer is not None:
            try:
                self._bdf_writer.close_bdf()
            finally:
                self._bdf_writer = None
                self._bdf_path = None

    def send_bdf_marker(self, label: str) -> None:
        if self._bdf_writer is not None:
            self._bdf_writer.write_Annotation(label)

    def set_lsl(self, enabled: bool) -> bool:
        if enabled:
            if not self._acquiring:
                raise RuntimeError("Please start data acquisition before enabling LSL.")
            if self._lsl_sender is not None:
                return True
            try:
                from eConEXG.utils.lslWrapper import lslSender
            except (ImportError, RuntimeError) as exc:
                raise RuntimeError(
                    f"pylsl / liblsl is not available ({exc}). Install `eConEXG[lsl]` to enable LSL."
                ) from exc
            chs_dict = {i: name for i, name in enumerate(self._channels)}
            self._lsl_sender = lslSender(
                chs_dict,
                f"Mock_{self._subtype}",
                "EEG",
                self._fs,
                with_trigger=True,
            )
            self._lsl_enabled = True
            return True
        if self._lsl_sender is not None:
            del self._lsl_sender
            self._lsl_sender = None
        self._lsl_enabled = False
        return False
