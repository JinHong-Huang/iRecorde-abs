from __future__ import annotations

import math
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Literal, Optional

import numpy as np


@dataclass
class DeviceCapability:
    device_key: str
    display_name: str
    category: Literal["simulator", "amplifier"]
    subtypes: list[str]
    available_frequencies: dict[str, list[int]]
    supports_scan: bool = True
    supports_impedance: bool = False
    supports_battery: bool = False
    supports_bdf: bool = True
    supports_lsl: bool = True
    supports_imu: bool = False
    supports_shock: bool = False
    windows_only_subtypes: list[str] = field(default_factory=list)
    notes: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "device_key": self.device_key,
            "display_name": self.display_name,
            "category": self.category,
            "subtypes": self.subtypes,
            "available_frequencies": self.available_frequencies,
            "supports_scan": self.supports_scan,
            "supports_impedance": self.supports_impedance,
            "supports_battery": self.supports_battery,
            "supports_bdf": self.supports_bdf,
            "supports_lsl": self.supports_lsl,
            "supports_imu": self.supports_imu,
            "supports_shock": self.supports_shock,
            "windows_only_subtypes": self.windows_only_subtypes,
            "notes": self.notes,
        }


@dataclass
class DataChunk:
    eeg: np.ndarray  # shape (n_samples, n_channels), dtype float32
    triggers: list[tuple[int, int]] = field(default_factory=list)
    imu: Optional[np.ndarray] = None


ImpedanceChannelStatus = Literal["ok", "open", "pending"]


@dataclass
class ImpedanceReading:
    values: Optional[list[Optional[float]]] = None
    statuses: list[ImpedanceChannelStatus] = field(default_factory=list)
    is_fresh: bool = False
    expected_refresh_ms: int = 2000


def classify_impedance_values(
    values: Optional[list[Any]],
) -> tuple[Optional[list[Optional[float]]], list[ImpedanceChannelStatus]]:
    """Sanitize raw impedance readings (Ohm) and classify each channel as 'ok' or 'open'."""
    if values is None:
        return None, []
    cleaned: list[Optional[float]] = []
    statuses: list[ImpedanceChannelStatus] = []
    for val in values:
        if val is None:
            cleaned.append(None)
            statuses.append("open")
            continue
        try:
            num = float(val)
        except (TypeError, ValueError):
            cleaned.append(None)
            statuses.append("open")
            continue
        if math.isnan(num) or math.isinf(num) or num < 0:
            cleaned.append(None)
            statuses.append("open")
        else:
            cleaned.append(round(num, 2))
            statuses.append("ok")
    return cleaned, statuses


def sanitize_impedance_values(values: Optional[list[Any]]) -> Optional[list[Optional[float]]]:
    """Convert NaN/Inf impedance readings to None for JSON serialization."""
    cleaned, _ = classify_impedance_values(values)
    return cleaned


def make_default_layout(channels: list[str]) -> list[dict[str, Any]]:
    """Build full ordered slot list from default channel labels."""
    return [
        {"hw_index": idx, "label": str(name), "enabled": True}
        for idx, name in enumerate(channels)
    ]


def validate_channel_layout(
    layout: list[dict[str, Any]],
    max_channels: int,
    fallback_labels: Optional[list[str]] = None,
) -> list[dict[str, Any]]:
    """Validate and normalize a channel layout against hardware channel limit."""
    if max_channels < 1:
        raise ValueError("max_channels must be at least 1.")
    if len(layout) > max_channels:
        raise ValueError(
            f"Layout contains {len(layout)} slots, exceeding hardware limit of {max_channels} channels."
        )

    by_idx: dict[int, dict[str, Any]] = {}
    enabled_count = 0
    for item in layout:
        hw_index = int(item["hw_index"])
        if hw_index < 0 or hw_index >= max_channels:
            raise ValueError(
                f"Channel slot #{hw_index} is out of range for {max_channels}-channel device (0..{max_channels - 1})."
            )
        if hw_index in by_idx:
            raise ValueError(f"Duplicate hardware channel index: #{hw_index}.")
        enabled = bool(item.get("enabled", True))
        label = str(item.get("label", "")).strip()
        if enabled:
            if not label:
                raise ValueError(f"Enabled channel #{hw_index} must have an electrode name.")
            enabled_count += 1
        elif not label:
            label = (
                fallback_labels[hw_index]
                if fallback_labels and hw_index < len(fallback_labels)
                else f"CH{hw_index}"
            )
        by_idx[hw_index] = {"hw_index": hw_index, "label": label, "enabled": enabled}

    if enabled_count < 1:
        raise ValueError("At least 1 channel must remain enabled.")
    if enabled_count > max_channels:
        raise ValueError(
            f"Enabled channel count ({enabled_count}) exceeds device limit ({max_channels})."
        )

    normalized: list[dict[str, Any]] = []
    for idx in range(max_channels):
        if idx in by_idx:
            normalized.append(by_idx[idx])
        else:
            default_lbl = (
                fallback_labels[idx]
                if fallback_labels and idx < len(fallback_labels)
                else f"CH{idx}"
            )
            normalized.append({"hw_index": idx, "label": default_lbl, "enabled": False})
    return normalized


class BaseDeviceAdapter(ABC):
    """Unified interface around heterogeneous eConEXG hardware classes."""

    @classmethod
    @abstractmethod
    def capabilities(cls) -> DeviceCapability:
        ...

    @classmethod
    def scan(cls, subtype: Optional[str] = None) -> list[dict[str, str]]:
        return []

    @abstractmethod
    def connect(
        self,
        target: Optional[str],
        fs: int,
        subtype: Optional[str] = None,
    ) -> dict[str, Any]:
        ...

    @abstractmethod
    def disconnect(self) -> None:
        ...

    @abstractmethod
    def start_acquisition(self) -> None:
        ...

    @abstractmethod
    def stop_acquisition(self) -> None:
        ...

    @abstractmethod
    def read_chunk(self, timeout: float = 0.02) -> Optional[DataChunk]:
        ...

    def start_impedance(self) -> None:
        raise NotImplementedError("Impedance mode is not supported by this device.")

    def stop_impedance(self) -> None:
        self.stop_acquisition()

    def read_impedance(self) -> Optional[list[Optional[float]]]:
        return None

    def impedance_expected_interval_ms(self) -> int:
        return 2000

    def read_impedance_snapshot(self) -> ImpedanceReading:
        raw = self.read_impedance()
        if raw is None:
            return ImpedanceReading(
                values=None,
                statuses=[],
                is_fresh=False,
                expected_refresh_ms=self.impedance_expected_interval_ms(),
            )
        cleaned, statuses = classify_impedance_values(raw)
        return ImpedanceReading(
            values=cleaned,
            statuses=statuses,
            is_fresh=True,
            expected_refresh_ms=self.impedance_expected_interval_ms(),
        )

    def get_battery(self) -> Optional[int]:
        return None

    def get_packet_drop(self) -> int:
        return 0

    def start_bdf(self, filepath: str) -> str:
        raise NotImplementedError("BDF recording is not supported by this device.")

    def stop_bdf(self) -> None:
        return None

    def send_bdf_marker(self, label: str) -> None:
        return None

    def set_lsl(self, enabled: bool) -> bool:
        raise NotImplementedError("LSL streaming is not supported by this device.")

    def apply_channel_layout(self, layout: list[dict[str, Any]]) -> list[dict[str, Any]]:
        raise NotImplementedError("Channel layout customization is not supported by this device.")

    def extra_action(self, action: str, params: dict[str, Any]) -> dict[str, Any]:
        raise ValueError(f"Unsupported action: {action}")
