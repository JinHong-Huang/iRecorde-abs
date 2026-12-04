from __future__ import annotations

import cmath
import math
from dataclasses import dataclass, field
from typing import Any, Optional

import numpy as np

VALID_FILTER_MODES = ("off", "bandpass", "bandstop")
_BUTTER_Q_ORDER4 = (0.54119610, 1.30656296)
_BUTTER_Q_ORDER2 = (0.70710678,)
_IDENTITY_SECTION = (1.0, 0.0, 0.0, 0.0, 0.0)


def _opt_float(val: Any) -> Optional[float]:
    if val is None or val == "":
        return None
    f = float(val)
    return f if math.isfinite(f) else None


def _norm_order(order: Any) -> int:
    try:
        val = int(order)
    except (TypeError, ValueError):
        return 4
    return 4 if val >= 4 else 2


@dataclass
class ChannelFilterRule:
    mode: str = "bandpass"  # off | bandpass | bandstop
    low_hz: Optional[float] = 1.0
    high_hz: Optional[float] = 46.0
    detrend: bool = True
    notch_hz: Optional[float] = 50.0
    order: int = 4

    def __post_init__(self) -> None:
        self.mode = str(self.mode or "off").strip().lower()
        self.low_hz = _opt_float(self.low_hz)
        self.high_hz = _opt_float(self.high_hz)
        self.detrend = bool(self.detrend)
        self.notch_hz = _opt_float(self.notch_hz)
        self.order = _norm_order(self.order)

    def normalized(self) -> "ChannelFilterRule":
        mode = self.mode if self.mode in VALID_FILTER_MODES else "off"
        return ChannelFilterRule(
            mode=mode,
            low_hz=self.low_hz,
            high_hz=self.high_hz,
            detrend=bool(self.detrend),
            notch_hz=self.notch_hz,
            order=_norm_order(self.order),
        )

    def validate(self, fs: float = 0.0, label: str = "global") -> None:
        if self.mode not in VALID_FILTER_MODES:
            raise ValueError(
                f"Invalid filter mode '{self.mode}' ({label}); expected one of {VALID_FILTER_MODES}."
            )

        nyq_limit = fs * 0.48 if fs > 0 else None
        if self.mode == "bandstop":
            if self.low_hz is None or self.high_hz is None:
                raise ValueError(
                    f"Bandstop filter ({label}) requires both low_hz and high_hz."
                )
            if self.low_hz < 0.05 or self.high_hz <= self.low_hz:
                raise ValueError(
                    f"Invalid bandstop range [{self.low_hz}, {self.high_hz}] Hz ({label}); require 0.05 <= low_hz < high_hz."
                )
        elif self.mode == "bandpass":
            if self.low_hz is not None and self.low_hz < 0.05:
                raise ValueError(
                    f"Invalid bandpass low_hz={self.low_hz} Hz ({label}); require >= 0.05 Hz."
                )
            if self.high_hz is not None and self.high_hz < 0.5:
                raise ValueError(
                    f"Invalid bandpass high_hz={self.high_hz} Hz ({label}); require >= 0.5 Hz."
                )
            if (
                self.low_hz is not None
                and self.high_hz is not None
                and self.low_hz >= self.high_hz
            ):
                raise ValueError(
                    f"Invalid bandpass range [{self.low_hz}, {self.high_hz}] Hz ({label}); require low_hz < high_hz."
                )

        if self.mode in ("bandpass", "bandstop") and nyq_limit is not None:
            if self.low_hz is not None and self.low_hz >= nyq_limit:
                raise ValueError(
                    f"low_hz={self.low_hz} Hz exceeds Nyquist limit ({nyq_limit:.1f} Hz) ({label})."
                )
            if self.high_hz is not None and self.high_hz >= nyq_limit:
                raise ValueError(
                    f"high_hz={self.high_hz} Hz exceeds Nyquist limit ({nyq_limit:.1f} Hz) ({label})."
                )

        if self.notch_hz is not None and self.notch_hz < 1.0:
            raise ValueError(
                f"Invalid notch_hz={self.notch_hz} Hz ({label}); require >= 1.0 Hz."
            )

    def to_dict(self) -> dict[str, Any]:
        return {
            "mode": self.mode,
            "low_hz": self.low_hz,
            "high_hz": self.high_hz,
            "detrend": self.detrend,
            "notch_hz": self.notch_hz,
            "order": self.order,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "ChannelFilterRule":
        mode = data.get("mode")
        low_hz = _opt_float(data.get("low_hz"))
        high_hz = _opt_float(data.get("high_hz"))
        if low_hz is None and "highpass_hz" in data:
            low_hz = _opt_float(data.get("highpass_hz"))
        if high_hz is None and "lowpass_hz" in data:
            high_hz = _opt_float(data.get("lowpass_hz"))
        if mode is None:
            mode = "bandpass" if (low_hz is not None or high_hz is not None) else "off"
        return cls(
            mode=str(mode),
            low_hz=low_hz,
            high_hz=high_hz,
            detrend=bool(data.get("detrend", True)),
            notch_hz=_opt_float(data.get("notch_hz")),
            order=_norm_order(data.get("order", 4)),
        )


@dataclass
class FilterConfig:
    detrend: bool = True
    notch_hz: Optional[float] = None  # None, 50.0, 60.0
    mode: Optional[str] = None  # off | bandpass | bandstop
    low_hz: Optional[float] = None
    high_hz: Optional[float] = None
    order: int = 4
    highpass_hz: Optional[float] = None
    lowpass_hz: Optional[float] = None
    channel_overrides: dict[str, ChannelFilterRule] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.detrend = bool(self.detrend)
        self.notch_hz = _opt_float(self.notch_hz)
        self.order = _norm_order(self.order)

        hp = _opt_float(self.highpass_hz)
        lp = _opt_float(self.lowpass_hz)
        low = _opt_float(self.low_hz)
        high = _opt_float(self.high_hz)

        if low is None and hp is not None:
            low = hp
        if high is None and lp is not None:
            high = lp

        if self.mode is None:
            self.mode = "bandpass" if (low is not None or high is not None) else "off"
        else:
            self.mode = str(self.mode).strip().lower()

        self.low_hz = low
        self.high_hz = high
        if self.mode == "bandpass":
            self.highpass_hz = low
            self.lowpass_hz = high
        else:
            self.highpass_hz = None
            self.lowpass_hz = None

        normalized_overrides: dict[str, ChannelFilterRule] = {}
        for k, v in (self.channel_overrides or {}).items():
            key = str(k)
            if isinstance(v, ChannelFilterRule):
                normalized_overrides[key] = v.normalized()
            elif isinstance(v, dict):
                normalized_overrides[key] = ChannelFilterRule.from_dict(v).normalized()
        self.channel_overrides = normalized_overrides

    def validate(self, fs: float = 0.0) -> None:
        self.global_rule().validate(fs=fs, label="global")
        for key, rule in self.channel_overrides.items():
            rule.validate(fs=fs, label=f"channel {key}")

    def global_rule(self) -> ChannelFilterRule:
        return ChannelFilterRule(
            mode=self.mode or "off",
            low_hz=self.low_hz,
            high_hz=self.high_hz,
            detrend=self.detrend,
            notch_hz=self.notch_hz,
            order=self.order,
        )

    def rule_for_channel(self, hw_index: int) -> ChannelFilterRule:
        override = self.channel_overrides.get(str(hw_index))
        if override is not None:
            return override
        return self.global_rule()

    def to_dict(self) -> dict[str, Any]:
        return {
            "detrend": self.detrend,
            "notch_hz": self.notch_hz,
            "mode": self.mode,
            "low_hz": self.low_hz,
            "high_hz": self.high_hz,
            "order": self.order,
            "highpass_hz": self.highpass_hz,
            "lowpass_hz": self.lowpass_hz,
            "channel_overrides": {
                k: v.to_dict() for k, v in self.channel_overrides.items()
            },
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "FilterConfig":
        if not isinstance(data, dict):
            return cls()
        raw_overrides = data.get("channel_overrides") or {}
        overrides: dict[str, ChannelFilterRule] = {}
        if isinstance(raw_overrides, dict):
            for k, v in raw_overrides.items():
                if isinstance(v, ChannelFilterRule):
                    overrides[str(k)] = v.normalized()
                elif isinstance(v, dict):
                    overrides[str(k)] = ChannelFilterRule.from_dict(v).normalized()
        return cls(
            detrend=bool(data.get("detrend", True)),
            notch_hz=_opt_float(data.get("notch_hz")),
            mode=data.get("mode"),
            low_hz=_opt_float(data.get("low_hz")),
            high_hz=_opt_float(data.get("high_hz")),
            order=_norm_order(data.get("order", 4)),
            highpass_hz=_opt_float(data.get("highpass_hz")),
            lowpass_hz=_opt_float(data.get("lowpass_hz")),
            channel_overrides=overrides,
        )


def design_notch_section(
    fs: float, f0: float, q: float = 25.0
) -> tuple[float, float, float, float, float]:
    w0 = 2.0 * math.pi * f0 / fs
    cos_w0 = math.cos(w0)
    alpha = math.sin(w0) / (2.0 * q)
    a0 = 1.0 + alpha
    return (
        1.0 / a0,
        (-2.0 * cos_w0) / a0,
        1.0 / a0,
        (-2.0 * cos_w0) / a0,
        (1.0 - alpha) / a0,
    )


def design_butter_hp_sos(
    fs: float, fc: float, order: int = 4
) -> list[tuple[float, float, float, float, float]]:
    qs = _BUTTER_Q_ORDER4 if order >= 4 else _BUTTER_Q_ORDER2
    w0 = 2.0 * math.pi * fc / fs
    cos_w0 = math.cos(w0)
    sin_w0 = math.sin(w0)
    sections: list[tuple[float, float, float, float, float]] = []
    for q in qs:
        alpha = sin_w0 / (2.0 * q)
        a0 = 1.0 + alpha
        sections.append(
            (
                ((1.0 + cos_w0) / 2.0) / a0,
                (-(1.0 + cos_w0)) / a0,
                ((1.0 + cos_w0) / 2.0) / a0,
                (-2.0 * cos_w0) / a0,
                (1.0 - alpha) / a0,
            )
        )
    return sections


def design_butter_lp_sos(
    fs: float, fc: float, order: int = 4
) -> list[tuple[float, float, float, float, float]]:
    qs = _BUTTER_Q_ORDER4 if order >= 4 else _BUTTER_Q_ORDER2
    w0 = 2.0 * math.pi * fc / fs
    cos_w0 = math.cos(w0)
    sin_w0 = math.sin(w0)
    sections: list[tuple[float, float, float, float, float]] = []
    for q in qs:
        alpha = sin_w0 / (2.0 * q)
        a0 = 1.0 + alpha
        sections.append(
            (
                ((1.0 - cos_w0) / 2.0) / a0,
                (1.0 - cos_w0) / a0,
                ((1.0 - cos_w0) / 2.0) / a0,
                (-2.0 * cos_w0) / a0,
                (1.0 - alpha) / a0,
            )
        )
    return sections


def design_butter_band_sos(
    fs: float,
    f1: float,
    f2: float,
    btype: str,
    proto_order: int = 4,
) -> list[tuple[float, float, float, float, float]]:
    """Design an IIR Butterworth bandpass or bandstop cascade as stable biquad SOS."""
    w1 = math.tan(math.pi * f1 / fs)
    w2 = math.tan(math.pi * f2 / fs)
    bw = w2 - w1
    w0_sq = w1 * w2

    lp_poles = [
        cmath.exp(1j * math.pi * (2 * k + proto_order - 1) / (2 * proto_order))
        for k in range(1, proto_order + 1)
    ]
    analog_poles: list[complex] = []
    for p in lp_poles:
        term = (bw * p) if btype == "bandpass" else (bw / p)
        disc = cmath.sqrt(term * term - 4.0 * w0_sq)
        analog_poles.append((term + disc) / 2.0)
        analog_poles.append((term - disc) / 2.0)

    z_poles = [(1.0 + s) / (1.0 - s) for s in analog_poles]
    used = [False] * len(z_poles)
    pairs: list[tuple[complex, complex]] = []
    for i, zp in enumerate(z_poles):
        if used[i]:
            continue
        used[i] = True
        if abs(zp.imag) > 1e-10:
            best_j = min(
                (j for j in range(len(z_poles)) if not used[j]),
                key=lambda j: abs(z_poles[j] - zp.conjugate()),
            )
        else:
            best_j = min(
                (
                    j
                    for j in range(len(z_poles))
                    if not used[j] and abs(z_poles[j].imag) <= 1e-10
                ),
                key=lambda j: abs(z_poles[j].real - zp.real),
            )
        used[best_j] = True
        pairs.append((zp, z_poles[best_j]))

    sections: list[tuple[float, float, float, float, float]] = []
    w0_dig = 2.0 * math.atan(math.sqrt(w0_sq))
    z_center = cmath.exp(1j * w0_dig)
    z_stop_re = (1.0 - w0_sq) / (1.0 + w0_sq)

    for p1, p2 in pairs:
        a1 = -(p1 + p2).real
        a2 = (p1 * p2).real
        if btype == "bandpass":
            b0, b1, b2 = 1.0, 0.0, -1.0
            denom = 1.0 + a1 / z_center + a2 / (z_center * z_center)
            num = b0 + b1 / z_center + b2 / (z_center * z_center)
            g = abs(denom / num)
        else:
            b0, b1, b2 = 1.0, -2.0 * z_stop_re, 1.0
            g = (1.0 + a1 + a2) / (b0 + b1 + b2)
        sections.append((b0 * g, b1 * g, b2 * g, a1, a2))
    return sections


def _coef_array(val: Any, n_channels: int) -> np.ndarray:
    arr = np.asarray(val, dtype=np.float64)
    if arr.ndim == 0:
        return np.full(n_channels, float(arr), dtype=np.float64)
    return np.ascontiguousarray(arr, dtype=np.float64)


class BiquadFilter:
    """Stateful vectorized Direct-Form-II Transposed biquad across channels."""

    def __init__(
        self,
        b0: Any,
        b1: Any,
        b2: Any,
        a1: Any,
        a2: Any,
        n_channels: int,
    ) -> None:
        self.b0 = _coef_array(b0, n_channels)
        self.b1 = _coef_array(b1, n_channels)
        self.b2 = _coef_array(b2, n_channels)
        self.a1 = _coef_array(a1, n_channels)
        self.a2 = _coef_array(a2, n_channels)
        self.z1 = np.zeros(n_channels, dtype=np.float64)
        self.z2 = np.zeros(n_channels, dtype=np.float64)

    @classmethod
    def from_channel_sections(
        cls,
        sections: list[tuple[float, float, float, float, float]],
    ) -> "BiquadFilter":
        n_ch = len(sections)
        arr = np.asarray(sections, dtype=np.float64)
        return cls(
            b0=arr[:, 0],
            b1=arr[:, 1],
            b2=arr[:, 2],
            a1=arr[:, 3],
            a2=arr[:, 4],
            n_channels=n_ch,
        )

    @classmethod
    def notch(
        cls,
        fs: float,
        f0: float,
        q: float,
        n_channels: int,
    ) -> "BiquadFilter":
        b0, b1, b2, a1, a2 = design_notch_section(fs, f0, q)
        return cls(b0=b0, b1=b1, b2=b2, a1=a1, a2=a2, n_channels=n_channels)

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


def _rule_removes_dc_via_iir(rule: ChannelFilterRule, nyq: float) -> bool:
    return (
        rule.mode == "bandpass"
        and rule.low_hz is not None
        and 0.05 <= rule.low_hz < nyq
    )


def _build_rule_sos(
    rule: ChannelFilterRule, fs: float
) -> list[tuple[float, float, float, float, float]]:
    nyq = fs * 0.45
    band_proto_order = 3 if rule.order >= 4 else 2
    edge_order = 4 if rule.order >= 4 else 2
    sos: list[tuple[float, float, float, float, float]] = []

    if rule.mode == "bandpass":
        low = rule.low_hz
        high = rule.high_hz
        low_ok = low is not None and 0.05 <= low < nyq
        high_ok = high is not None and 0.5 <= high < nyq
        if low_ok and high_ok and low < high:
            sos.extend(
                design_butter_band_sos(fs, float(low), float(high), "bandpass", band_proto_order)
            )
        elif low_ok:
            sos.extend(design_butter_hp_sos(fs, float(low), order=edge_order))
        elif high_ok:
            sos.extend(design_butter_lp_sos(fs, float(high), order=edge_order))
    elif rule.mode == "bandstop":
        low = rule.low_hz
        high = rule.high_hz
        if (
            low is not None
            and high is not None
            and 0.05 <= low < high < nyq
        ):
            sos.extend(
                design_butter_band_sos(fs, float(low), float(high), "bandstop", band_proto_order)
            )

    notch = rule.notch_hz
    if notch is not None and 1.0 <= notch < nyq:
        sos.append(design_notch_section(fs, float(notch), q=25.0))

    return sos


class StreamFilter:
    """Pure-NumPy streaming display filter pipeline with per-channel rules."""

    def __init__(self) -> None:
        self._config = FilterConfig()
        self._fs = 0.0
        self._n_channels = 0
        self._channel_ids: list[int] = []
        self._active_rules: list[ChannelFilterRule] = []
        self._stages: list[BiquadFilter] = []
        self._detrend_mask = np.zeros(0, dtype=bool)
        self._dc_mean = np.zeros(0, dtype=np.float64)

    def configure(
        self,
        config: FilterConfig,
        fs: float,
        n_channels: int,
        channel_ids: Optional[list[int]] = None,
    ) -> None:
        self._config = config
        self._fs = float(fs)
        self._n_channels = int(n_channels)
        if channel_ids is not None and len(channel_ids) == self._n_channels:
            self._channel_ids = [int(c) for c in channel_ids]
        else:
            self._channel_ids = list(range(self._n_channels))
        self._rebuild(preserve_unchanged=False)

    def update_config(self, config: FilterConfig) -> None:
        self._config = config
        self._rebuild(preserve_unchanged=True)

    def _rebuild(self, preserve_unchanged: bool) -> None:
        old_rules = self._active_rules
        old_stages = self._stages
        old_dc_mean = self._dc_mean
        old_detrend_mask = self._detrend_mask

        self._stages = []
        self._active_rules = []
        self._detrend_mask = np.zeros(self._n_channels, dtype=bool)
        self._dc_mean = np.zeros(self._n_channels, dtype=np.float64)

        if self._fs <= 0 or self._n_channels <= 0:
            return

        nyq = self._fs * 0.45
        per_ch_sos: list[list[tuple[float, float, float, float, float]]] = []
        for idx in range(self._n_channels):
            hw_idx = self._channel_ids[idx] if idx < len(self._channel_ids) else idx
            rule = self._config.rule_for_channel(hw_idx)
            self._active_rules.append(rule)
            use_ema = rule.detrend and not _rule_removes_dc_via_iir(rule, nyq)
            self._detrend_mask[idx] = use_ema
            per_ch_sos.append(_build_rule_sos(rule, self._fs))

        max_stages = max((len(s) for s in per_ch_sos), default=0)
        new_stages: list[BiquadFilter] = []
        for stage_idx in range(max_stages):
            stage_sections = [
                per_ch_sos[ch][stage_idx]
                if stage_idx < len(per_ch_sos[ch])
                else _IDENTITY_SECTION
                for ch in range(self._n_channels)
            ]
            new_stages.append(BiquadFilter.from_channel_sections(stage_sections))

        if (
            preserve_unchanged
            and len(old_rules) == self._n_channels
            and len(old_dc_mean) == self._n_channels
        ):
            common_stages = min(len(old_stages), len(new_stages))
            for ch in range(self._n_channels):
                if old_rules[ch] == self._active_rules[ch]:
                    if old_detrend_mask[ch] and self._detrend_mask[ch]:
                        self._dc_mean[ch] = old_dc_mean[ch]
                    n_active = min(len(per_ch_sos[ch]), common_stages)
                    for s_i in range(n_active):
                        new_stages[s_i].z1[ch] = old_stages[s_i].z1[ch]
                        new_stages[s_i].z2[ch] = old_stages[s_i].z2[ch]

        self._stages = new_stages

    def process(self, chunk: np.ndarray) -> np.ndarray:
        if chunk.size == 0:
            return chunk
        if chunk.shape[1] != self._n_channels:
            self._n_channels = chunk.shape[1]
            self._channel_ids = list(range(self._n_channels))
            self._rebuild(preserve_unchanged=False)

        has_detrend = bool(np.any(self._detrend_mask))
        if not self._stages and not has_detrend:
            return chunk.astype(np.float32, copy=False)

        x = chunk.astype(np.float64, copy=True)
        if has_detrend:
            # Slow exponential moving average DC tracker (~2s time constant)
            alpha = min(0.05, 1.0 / max(1.0, self._fs * 2.0))
            mean = self._dc_mean
            mask = self._detrend_mask
            for i in range(x.shape[0]):
                mean = (1.0 - alpha) * mean + alpha * x[i]
                x[i, mask] -= mean[mask]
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


def decimate_chunk_with_phase(
    merged: np.ndarray, decim: int, phase: int = 0
) -> tuple[np.ndarray, int]:
    """Decimate a 2D chunk (n_samples, n_channels) while preserving exact cross-chunk phase."""
    if decim <= 1 or merged.shape[0] == 0:
        return merged, 0
    n_total = merged.shape[0]
    offset = max(0, int(phase))
    if offset >= n_total:
        return merged[:0], offset - n_total
    disp = merged[offset::decim]
    last_taken = offset + (disp.shape[0] - 1) * decim
    next_phase = decim - (n_total - last_taken)
    return disp, next_phase
