from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Optional

import numpy as np


@dataclass
class FilterConfig:
    detrend: bool = True
    notch_hz: Optional[float] = None  # None, 50.0, 60.0
    highpass_hz: Optional[float] = None
    lowpass_hz: Optional[float] = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "detrend": self.detrend,
            "notch_hz": self.notch_hz,
            "highpass_hz": self.highpass_hz,
            "lowpass_hz": self.lowpass_hz,
        }


class BiquadFilter:
    """Stateful vectorized Direct-Form-II Transposed biquad across channels."""

    def __init__(
        self,
        b0: float,
        b1: float,
        b2: float,
        a1: float,
        a2: float,
        n_channels: int,
    ) -> None:
        self.b0 = b0
        self.b1 = b1
        self.b2 = b2
        self.a1 = a1
        self.a2 = a2
        self.z1 = np.zeros(n_channels, dtype=np.float64)
        self.z2 = np.zeros(n_channels, dtype=np.float64)

    @classmethod
    def notch(
        cls,
        fs: float,
        f0: float,
        q: float,
        n_channels: int,
    ) -> "BiquadFilter":
        w0 = 2.0 * math.pi * f0 / fs
        cos_w0 = math.cos(w0)
        alpha = math.sin(w0) / (2.0 * q)
        a0 = 1.0 + alpha
        return cls(
            b0=1.0 / a0,
            b1=(-2.0 * cos_w0) / a0,
            b2=1.0 / a0,
            a1=(-2.0 * cos_w0) / a0,
            a2=(1.0 - alpha) / a0,
            n_channels=n_channels,
        )

    @classmethod
    def highpass(
        cls,
        fs: float,
        fc: float,
        n_channels: int,
        q: float = 0.70710678,
    ) -> "BiquadFilter":
        w0 = 2.0 * math.pi * fc / fs
        cos_w0 = math.cos(w0)
        alpha = math.sin(w0) / (2.0 * q)
        a0 = 1.0 + alpha
        return cls(
            b0=((1.0 + cos_w0) / 2.0) / a0,
            b1=(-(1.0 + cos_w0)) / a0,
            b2=((1.0 + cos_w0) / 2.0) / a0,
            a1=(-2.0 * cos_w0) / a0,
            a2=(1.0 - alpha) / a0,
            n_channels=n_channels,
        )

    @classmethod
    def lowpass(
        cls,
        fs: float,
        fc: float,
        n_channels: int,
        q: float = 0.70710678,
    ) -> "BiquadFilter":
        w0 = 2.0 * math.pi * fc / fs
        cos_w0 = math.cos(w0)
        alpha = math.sin(w0) / (2.0 * q)
        a0 = 1.0 + alpha
        return cls(
            b0=((1.0 - cos_w0) / 2.0) / a0,
            b1=(1.0 - cos_w0) / a0,
            b2=((1.0 - cos_w0) / 2.0) / a0,
            a1=(-2.0 * cos_w0) / a0,
            a2=(1.0 - alpha) / a0,
            n_channels=n_channels,
        )

    def process(self, data: np.ndarray) -> np.ndarray:
        """Filter data of shape (n_samples, n_channels) in place of copy."""
        out = np.empty_like(data, dtype=np.float64)
        b0, b1, b2, a1, a2 = self.b0, self.b1, self.b2, self.a1, self.a2
        z1 = self.z1
        z2 = self.z2
        for i in range(data.shape[0]):
            x = data[i]
            y = b0 * x + z1
            z1_next = b1 * x - a1 * y + z2
            z2 = b2 * x - a2 * y
            z1 = z1_next
            out[i] = y
        self.z1 = z1
        self.z2 = z2
        return out


class StreamFilter:
    """Pure-NumPy streaming display filter pipeline (no SciPy dependency)."""

    def __init__(self) -> None:
        self._config = FilterConfig()
        self._fs = 0.0
        self._n_channels = 0
        self._stages: list[BiquadFilter] = []
        self._dc_mean: Optional[np.ndarray] = None

    def configure(self, config: FilterConfig, fs: float, n_channels: int) -> None:
        self._config = config
        self._fs = float(fs)
        self._n_channels = int(n_channels)
        self._rebuild()

    def update_config(self, config: FilterConfig) -> None:
        self._config = config
        self._rebuild()

    def _rebuild(self) -> None:
        self._stages = []
        self._dc_mean = None
        if self._fs <= 0 or self._n_channels <= 0:
            return

        nyq = self._fs * 0.45
        hp = self._config.highpass_hz
        if hp is not None and 0.05 <= hp < nyq:
            self._stages.append(BiquadFilter.highpass(self._fs, hp, self._n_channels))
        elif self._config.detrend:
            self._dc_mean = np.zeros(self._n_channels, dtype=np.float64)

        notch = self._config.notch_hz
        if notch is not None and 1.0 <= notch < nyq:
            self._stages.append(BiquadFilter.notch(self._fs, notch, 25.0, self._n_channels))

        lp = self._config.lowpass_hz
        if lp is not None and 1.0 <= lp < nyq:
            self._stages.append(BiquadFilter.lowpass(self._fs, lp, self._n_channels))

    def process(self, chunk: np.ndarray) -> np.ndarray:
        if chunk.size == 0:
            return chunk
        if chunk.shape[1] != self._n_channels:
            self._n_channels = chunk.shape[1]
            self._rebuild()

        if not self._stages and self._dc_mean is None:
            return chunk.astype(np.float32, copy=False)

        x = chunk.astype(np.float64, copy=True)
        if self._dc_mean is not None:
            # Slow exponential moving average DC tracker (~2s time constant)
            alpha = min(0.05, 1.0 / max(1.0, self._fs * 2.0))
            mean = self._dc_mean
            for i in range(x.shape[0]):
                mean = (1.0 - alpha) * mean + alpha * x[i]
                x[i] -= mean
            self._dc_mean = mean

        for stage in self._stages:
            x = stage.process(x)

        return x.astype(np.float32, copy=False)


def compute_decimation_factor(fs: int, n_channels: int) -> int:
    """Limit WebSocket display rate so high-channel/8kHz devices render smoothly."""
    max_display_fs = 250 if n_channels > 32 else 500
    if fs <= max_display_fs:
        return 1
    return max(1, fs // max_display_fs)
