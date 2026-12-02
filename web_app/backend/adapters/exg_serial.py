from __future__ import annotations

from typing import Any, Optional

import numpy as np

from .base import (
    BaseDeviceAdapter,
    DataChunk,
    DeviceCapability,
    make_default_layout,
    validate_channel_layout,
)


class _BaseSerialExgAdapter(BaseDeviceAdapter):
    """Shared adapter for iFocus, DFocus, and eConAlpha."""

    _sdk_attr: str = ""

    def __init__(self) -> None:
        self._dev = None
        self._max_channels = 0
        self._default_channels: list[str] = []
        self._layout: list[dict[str, Any]] = []
        self._active_hw_indices: list[int] = []
        self._channels: list[str] = []
        self._lsl_enabled = False

    @classmethod
    def _get_sdk_cls(cls):
        import eConEXG

        return getattr(eConEXG, cls._sdk_attr)

    @classmethod
    def scan(cls, subtype: Optional[str] = None) -> list[dict[str, str]]:
        sdk_cls = cls._get_sdk_cls()
        try:
            devs = sdk_cls.find_devs() or []
        except Exception:
            return []
        return [{"id": str(port), "label": str(port)} for port in devs]

    def connect(
        self,
        target: Optional[str],
        fs: int,
        subtype: Optional[str] = None,
    ) -> dict[str, Any]:
        sdk_cls = self._get_sdk_cls()
        port = target if target else None
        dev = sdk_cls(port=port)
        try:
            dev.set_frequency(fs)
        except Exception:
            try:
                dev.close_dev()
            except Exception:
                pass
            raise

        self._dev = dev
        self._lsl_enabled = False
        info = dev.get_dev_info()
        ch_map = info.get("channel_exg", {})
        ordered = [str(ch_map[k]) for k in sorted(ch_map.keys())]
        self._max_channels = len(ordered)
        self._default_channels = list(ordered)
        default_layout = make_default_layout(ordered)
        self._layout = [dict(s) for s in default_layout]
        self._active_hw_indices = [s["hw_index"] for s in self._layout]
        self._channels = list(ordered)
        return {
            "name": str(info.get("name", port or self._sdk_attr)),
            "dev_type": str(info.get("type", self._sdk_attr)),
            "fs": int(info.get("fs_exg", fs)),
            "max_channels": self._max_channels,
            "channels": list(self._channels),
            "channel_layout": [dict(s) for s in self._layout],
            "default_channel_layout": default_layout,
            "extra": {
                "fs_imu": info.get("fs_imu"),
                "channel_imu": info.get("channel_imu", {}),
            },
        }

    def apply_channel_layout(self, layout: list[dict[str, Any]]) -> list[dict[str, Any]]:
        if self._dev is None:
            raise RuntimeError(f"{self._sdk_attr} is not connected.")
        normalized = validate_channel_layout(
            layout,
            self._max_channels,
            fallback_labels=self._default_channels,
        )
        self._layout = normalized
        self._active_hw_indices = [s["hw_index"] for s in normalized if s["enabled"]]
        self._channels = [s["label"] for s in normalized if s["enabled"]]
        # Update dev_args channel labels for BDF/LSL export
        if hasattr(self._dev, "dev_args"):
            self._dev.dev_args["channel_exg"] = {
                i: lbl for i, lbl in enumerate(self._channels)
            }
        return [dict(s) for s in normalized]

    def disconnect(self) -> None:
        if self._dev is not None:
            try:
                self._dev.close_dev()
            finally:
                self._dev = None
                self._lsl_enabled = False

    def start_acquisition(self) -> None:
        if self._dev is None:
            raise RuntimeError(f"{self._sdk_attr} is not connected.")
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
        eeg_blocks: list[np.ndarray] = []
        imu_rows: list[Any] = []
        for frame in frames:
            if not frame or len(frame) < 2:
                continue
            block = np.asarray(frame[:-1], dtype=np.float32)
            if block.ndim == 1:
                block = block[:, None]
            eeg_blocks.append(block)
            imu_rows.append(frame[-1])
        if not eeg_blocks:
            return None
        eeg = np.vstack(eeg_blocks).astype(np.float32, copy=False)
        if self._active_hw_indices and len(self._active_hw_indices) < eeg.shape[1]:
            eeg = eeg[:, self._active_hw_indices]
        imu = np.asarray(imu_rows, dtype=np.float32) if imu_rows else None
        return DataChunk(eeg=eeg, imu=imu)

    def start_bdf(self, filepath: str) -> str:
        if self._dev is None:
            raise RuntimeError(f"{self._sdk_attr} is not connected.")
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
            raise RuntimeError(f"{self._sdk_attr} is not connected.")
        if enabled and not self._lsl_enabled:
            self._dev.open_lsl_exg()
            self._lsl_enabled = True
        elif not enabled and self._lsl_enabled:
            self._dev.close_lsl_exg()
            self._lsl_enabled = False
        return self._lsl_enabled


class IFocusAdapter(_BaseSerialExgAdapter):
    _sdk_attr = "iFocus"

    @classmethod
    def capabilities(cls) -> DeviceCapability:
        return DeviceCapability(
            device_key="ifocus",
            display_name="iFocus (1ch EXG + IMU)",
            category="amplifier",
            subtypes=["iFocus"],
            available_frequencies={"iFocus": [250, 500]},
            supports_scan=True,
            supports_impedance=False,
            supports_battery=False,
            supports_bdf=True,
            supports_lsl=True,
            supports_imu=True,
            notes="Serial Bluetooth / USB dongle connection.",
        )


class DFocusAdapter(_BaseSerialExgAdapter):
    _sdk_attr = "DFocus"

    @classmethod
    def capabilities(cls) -> DeviceCapability:
        return DeviceCapability(
            device_key="dfocus",
            display_name="DFocus (2ch EXG + IMU)",
            category="amplifier",
            subtypes=["DFocus"],
            available_frequencies={"DFocus": [250, 500, 1000]},
            supports_scan=True,
            supports_impedance=False,
            supports_battery=False,
            supports_bdf=True,
            supports_lsl=True,
            supports_imu=True,
            notes="Serial Bluetooth / USB dongle connection.",
        )


class EConAlphaAdapter(_BaseSerialExgAdapter):
    _sdk_attr = "eConAlpha"

    @classmethod
    def capabilities(cls) -> DeviceCapability:
        return DeviceCapability(
            device_key="econalpha",
            display_name="eConAlpha (8ch Armband + IMU)",
            category="amplifier",
            subtypes=["eConAlpha"],
            available_frequencies={"eConAlpha": [250, 500, 1000, 2000]},
            supports_scan=True,
            supports_impedance=False,
            supports_battery=False,
            supports_bdf=True,
            supports_lsl=True,
            supports_imu=True,
            supports_shock=True,
            notes="8-channel armband supporting vibration feedback.",
        )

    def extra_action(self, action: str, params: dict[str, Any]) -> dict[str, Any]:
        if action == "shock_band":
            if self._dev is None:
                raise RuntimeError("eConAlpha is not connected.")
            self._dev.shock_band()
            return {"ok": True, "message": "Armband vibration triggered."}
        return super().extra_action(action, params)
