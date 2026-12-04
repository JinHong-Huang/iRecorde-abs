from __future__ import annotations

import asyncio
import re
import struct
import time
from datetime import datetime
from pathlib import Path
from threading import Event, Lock, Thread
from typing import Any, Optional

import numpy as np

from ..adapters.base import BaseDeviceAdapter
from ..adapters.registry import get_adapter_cls
from .signal_proc import (
    FilterConfig,
    StreamFilter,
    compute_decimation_factor,
    decimate_chunk_with_phase,
)

BINARY_HEADER_STRUCT = struct.Struct("<2sBBIIfd")
IMPEDANCE_POLL_INTERVAL_SEC = 0.5
IMPEDANCE_STALE_THRESHOLD_MS = 6000
_BDF_STAMP_RE = re.compile(r"_\d{8}_\d{6}$")
_UNSAFE_FILENAME_RE = re.compile(r'[<>:"/\\|?*\s]+')


def build_bdf_filename(
    filename: Optional[str],
    dev_name: Optional[str] = None,
    now: Optional[datetime] = None,
) -> str:
    """Build a safe timestamped .bdf filename (e.g. 'wzh' -> 'wzh_20261204_182545.bdf')."""
    stamp = (now or datetime.now()).strftime("%Y%m%d_%H%M%S")
    raw = (filename or "").strip()
    if raw:
        base = Path(raw).name
        if base.lower().endswith(".bdf"):
            base = base[:-4]
        stem = _UNSAFE_FILENAME_RE.sub("_", base).strip("._")
    else:
        stem = ""

    if not stem:
        fallback = (dev_name or "eConEXG").strip()
        stem = _UNSAFE_FILENAME_RE.sub("_", fallback).strip("._") or "eConEXG"

    if not _BDF_STAMP_RE.search(stem):
        stem = f"{stem}_{stamp}"
    return f"{stem}.bdf"


class StreamSubscriber:
    """Bounded async queue for a connected WebSocket client."""

    def __init__(self, loop: asyncio.AbstractEventLoop, maxsize: int = 96) -> None:
        self.loop = loop
        self.queue: asyncio.Queue[Any] = asyncio.Queue(maxsize=maxsize)

    def push_threadsafe(self, item: Any) -> None:
        if self.loop.is_closed():
            return

        def _put() -> None:
            if self.queue.full():
                try:
                    self.queue.get_nowait()
                except asyncio.QueueEmpty:
                    pass
            try:
                self.queue.put_nowait(item)
            except asyncio.QueueFull:
                pass

        try:
            self.loop.call_soon_threadsafe(_put)
        except RuntimeError:
            pass


class AcquisitionSession:
    """Coordinates active device lifecycle, DSP filtering, BDF/LSL, and WS broadcast."""

    def __init__(self, recordings_dir: Optional[Path] = None) -> None:
        self._lock = Lock()
        self._sub_lock = Lock()
        self._subscribers: set[StreamSubscriber] = set()
        self._recordings_dir = recordings_dir or (Path.cwd() / "recordings")

        self._adapter: Optional[BaseDeviceAdapter] = None
        self._device_key: Optional[str] = None
        self._subtype: Optional[str] = None
        self._target: Optional[str] = None
        self._dev_name: Optional[str] = None
        self._state: str = "DISCONNECTED"  # DISCONNECTED | IDLE | SIGNAL | IMPEDANCE
        self._fs: int = 0
        self._display_fs: float = 0.0
        self._max_channels: int = 0
        self._channels: list[str] = []
        self._channel_layout: list[dict[str, Any]] = []
        self._default_channel_layout: list[dict[str, Any]] = []
        self._active_preset_id: Optional[str] = None
        self._extra: dict[str, Any] = {}

        self._filter_config = FilterConfig()
        self._stream_filter = StreamFilter()
        self._decim_factor: int = 1

        self._bdf_active: bool = False
        self._bdf_path: Optional[str] = None
        self._bdf_started_at: Optional[float] = None
        self._lsl_active: bool = False

        self._battery: Optional[int] = None
        self._packet_drop: int = 0
        self._actual_fs: float = 0.0
        self._last_error: Optional[str] = None
        self._last_impedance: Optional[list[Optional[float]]] = None
        self._last_impedance_snapshot: Optional[dict[str, Any]] = None

        self._worker: Optional[Thread] = None
        self._stop_worker = Event()

    def set_recordings_dir(self, path: Path) -> None:
        self._recordings_dir = path

    def subscribe(self, loop: asyncio.AbstractEventLoop) -> StreamSubscriber:
        sub = StreamSubscriber(loop)
        with self._sub_lock:
            self._subscribers.add(sub)
        return sub

    def unsubscribe(self, sub: StreamSubscriber) -> None:
        with self._sub_lock:
            self._subscribers.discard(sub)

    def _broadcast(self, item: Any) -> None:
        with self._sub_lock:
            subs = list(self._subscribers)
        for sub in subs:
            sub.push_threadsafe(item)

    def last_impedance_snapshot(self) -> Optional[dict[str, Any]]:
        with self._lock:
            if self._last_impedance_snapshot is None:
                return None
            return dict(self._last_impedance_snapshot)

    def status(self) -> dict[str, Any]:
        with self._lock:
            cap = (
                self._adapter.capabilities().to_dict()
                if self._adapter is not None
                else None
            )
            bdf_elapsed = (
                round(time.time() - self._bdf_started_at, 1)
                if self._bdf_active and self._bdf_started_at
                else 0.0
            )
            return {
                "state": self._state,
                "device_key": self._device_key,
                "subtype": self._subtype,
                "target": self._target,
                "name": self._dev_name,
                "fs": self._fs,
                "display_fs": self._display_fs,
                "actual_fs": round(self._actual_fs, 1),
                "max_channels": self._max_channels,
                "channels": self._channels,
                "channel_layout": self._channel_layout,
                "default_channel_layout": self._default_channel_layout,
                "active_preset_id": self._active_preset_id,
                "capabilities": cap,
                "filter": self._filter_config.to_dict(),
                "bdf": {
                    "active": self._bdf_active,
                    "path": self._bdf_path,
                    "elapsed_sec": bdf_elapsed,
                },
                "lsl_active": self._lsl_active,
                "battery": self._battery,
                "packet_drop": self._packet_drop,
                "last_error": self._last_error,
                "extra": self._extra,
                "recordings_dir": str(self._recordings_dir),
            }

    def scan(self, device_key: str, subtype: Optional[str] = None) -> list[dict[str, str]]:
        cls = get_adapter_cls(device_key)
        return cls.scan(subtype=subtype)

    def connect(
        self,
        device_key: str,
        target: Optional[str],
        fs: int,
        subtype: Optional[str] = None,
    ) -> dict[str, Any]:
        self.disconnect()
        cls = get_adapter_cls(device_key)
        adapter = cls()
        info = adapter.connect(target=target, fs=fs, subtype=subtype)

        with self._lock:
            self._adapter = adapter
            self._device_key = device_key
            self._subtype = subtype or info.get("dev_type")
            self._target = target
            self._dev_name = str(info.get("name", device_key))
            self._fs = int(info.get("fs", fs))
            self._channels = list(info.get("channels", []))
            self._max_channels = int(info.get("max_channels", len(self._channels)))
            self._channel_layout = list(info.get("channel_layout", []))
            self._default_channel_layout = list(info.get("default_channel_layout", []))
            self._active_preset_id = None
            self._extra = dict(info.get("extra", {}))
            self._state = "IDLE"
            self._bdf_active = False
            self._bdf_path = None
            self._bdf_started_at = None
            self._lsl_active = False
            self._actual_fs = 0.0
            self._packet_drop = 0
            self._last_error = None
            self._last_impedance = None
            self._last_impedance_snapshot = None
            self._battery = adapter.get_battery()

            n_ch = len(self._channels)
            self._decim_factor = compute_decimation_factor(self._fs, n_ch)
            self._display_fs = self._fs / float(self._decim_factor)
            self._stream_filter.configure(
                self._filter_config,
                self._fs,
                n_ch,
                channel_ids=self._active_hw_indices(),
            )

        status = self.status()
        self._broadcast({"type": "status", "status": status})
        return status

    def disconnect(self) -> dict[str, Any]:
        self._stop_worker_thread()
        with self._lock:
            adapter = self._adapter
            self._adapter = None
            self._state = "DISCONNECTED"
            self._bdf_active = False
            self._bdf_path = None
            self._bdf_started_at = None
            self._lsl_active = False
            self._actual_fs = 0.0
            self._battery = None
            self._packet_drop = 0
            self._max_channels = 0
            self._channels = []
            self._channel_layout = []
            self._default_channel_layout = []
            self._active_preset_id = None
            self._device_key = None
            self._subtype = None
            self._target = None
            self._dev_name = None
            self._extra = {}
            self._last_impedance = None
            self._last_impedance_snapshot = None

        if adapter is not None:
            try:
                adapter.disconnect()
            except Exception:
                pass

        status = self.status()
        self._broadcast({"type": "status", "status": status})
        return status

    def start_acquisition(self) -> dict[str, Any]:
        self._stop_worker_thread()
        with self._lock:
            if self._adapter is None:
                raise RuntimeError("No device connected.")
            adapter = self._adapter
            n_ch = len(self._channels)
            self._decim_factor = compute_decimation_factor(self._fs, n_ch)
            self._display_fs = self._fs / float(self._decim_factor)
            self._stream_filter.configure(
                self._filter_config,
                self._fs,
                n_ch,
                channel_ids=self._active_hw_indices(),
            )
            self._last_error = None
            self._actual_fs = 0.0

        adapter.start_acquisition()
        with self._lock:
            self._state = "SIGNAL"
            if self._last_impedance_snapshot is not None:
                self._last_impedance_snapshot = {
                    **self._last_impedance_snapshot,
                    "active": False,
                }
            self._start_worker_thread(mode="SIGNAL")

        status = self.status()
        self._broadcast({"type": "status", "status": status})
        return status

    def stop_acquisition(self) -> dict[str, Any]:
        self._stop_worker_thread()
        with self._lock:
            adapter = self._adapter
            if adapter is None:
                return self.status()
        try:
            adapter.stop_acquisition()
        finally:
            with self._lock:
                if self._adapter is not None:
                    self._state = "IDLE"
                if self._last_impedance_snapshot is not None:
                    self._last_impedance_snapshot = {
                        **self._last_impedance_snapshot,
                        "active": False,
                    }
                self._bdf_active = False
                self._bdf_path = None
                self._bdf_started_at = None
                self._lsl_active = False
                self._actual_fs = 0.0
        status = self.status()
        self._broadcast({"type": "status", "status": status})
        return status

    def start_impedance(self) -> dict[str, Any]:
        self._stop_worker_thread()
        with self._lock:
            if self._adapter is None:
                raise RuntimeError("No device connected.")
            adapter = self._adapter
            self._last_error = None
            self._bdf_active = False
            self._bdf_path = None
            self._bdf_started_at = None
            self._lsl_active = False

        adapter.start_impedance()
        now_ms = time.time() * 1000.0
        with self._lock:
            self._state = "IMPEDANCE"
            n_ch = len(self._channels)
            expected_ms = adapter.impedance_expected_interval_ms()
            self._last_impedance = [None] * n_ch
            self._last_impedance_snapshot = {
                "type": "impedance",
                "active": True,
                "channels": list(self._channels),
                "values": [None] * n_ch,
                "statuses": ["pending"] * n_ch,
                "has_frame": False,
                "is_fresh": False,
                "poll_seq": 0,
                "frame_seq": 0,
                "poll_interval_ms": int(IMPEDANCE_POLL_INTERVAL_SEC * 1000),
                "expected_refresh_ms": expected_ms,
                "stale_threshold_ms": max(IMPEDANCE_STALE_THRESHOLD_MS, expected_ms * 3),
                "started_ms": now_ms,
                "last_frame_ms": None,
                "stale_ms": 0,
                "detected_count": 0,
                "open_count": 0,
                "pending_count": n_ch,
                "total_count": n_ch,
                "timestamp_ms": now_ms,
            }
            self._start_worker_thread(mode="IMPEDANCE")

        status = self.status()
        self._broadcast({"type": "status", "status": status})
        return status

    def stop_impedance(self) -> dict[str, Any]:
        self._stop_worker_thread()
        with self._lock:
            adapter = self._adapter
            if adapter is None:
                return self.status()
        try:
            adapter.stop_impedance()
        finally:
            with self._lock:
                if self._adapter is not None:
                    self._state = "IDLE"
                if self._last_impedance_snapshot is not None:
                    self._last_impedance_snapshot = {
                        **self._last_impedance_snapshot,
                        "active": False,
                    }
        status = self.status()
        self._broadcast({"type": "status", "status": status})
        return status

    def _active_hw_indices(self) -> list[int]:
        if self._channel_layout:
            return [
                int(slot["hw_index"])
                for slot in self._channel_layout
                if slot.get("enabled", True)
            ]
        return list(range(len(self._channels)))

    def update_filter(self, config: FilterConfig) -> dict[str, Any]:
        with self._lock:
            config.validate(self._fs)
            self._filter_config = config
            self._stream_filter.update_config(config)
        status = self.status()
        self._broadcast({"type": "status", "status": status})
        return status

    def apply_channel_layout(
        self,
        layout: list[dict[str, Any]],
        preset_id: Optional[str] = None,
        restored_name: Optional[str] = None,
    ) -> dict[str, Any]:
        with self._lock:
            if self._adapter is None:
                raise RuntimeError("No device connected.")
            if self._state != "IDLE":
                raise RuntimeError("请先停止采集或阻抗检测，再应用电极布置方案。")
            adapter = self._adapter

        normalized = adapter.apply_channel_layout(layout)
        with self._lock:
            self._channel_layout = normalized
            self._channels = [s["label"] for s in normalized if s["enabled"]]
            self._active_preset_id = preset_id
            if restored_name is not None:
                self._extra["restored_layout"] = True
                self._extra["restored_layout_name"] = restored_name
            else:
                self._extra.pop("restored_layout", None)
                self._extra.pop("restored_layout_name", None)
            self._last_impedance = None
            self._last_impedance_snapshot = None
            n_ch = len(self._channels)
            self._decim_factor = compute_decimation_factor(self._fs, n_ch)
            self._display_fs = self._fs / float(self._decim_factor)
            self._stream_filter.configure(
                self._filter_config,
                self._fs,
                n_ch,
                channel_ids=self._active_hw_indices(),
            )

        status = self.status()
        self._broadcast({"type": "status", "status": status})
        return status

    def start_bdf(self, filename: Optional[str] = None) -> dict[str, Any]:
        with self._lock:
            if self._adapter is None or self._state != "SIGNAL":
                raise RuntimeError("Data acquisition must be running to start BDF recording.")
            adapter = self._adapter
            self._recordings_dir.mkdir(parents=True, exist_ok=True)
            clean_name = build_bdf_filename(filename, dev_name=self._dev_name)
            target_path = str(self._recordings_dir / clean_name)

        saved_path = adapter.start_bdf(target_path)
        with self._lock:
            self._bdf_active = True
            self._bdf_path = saved_path
            self._bdf_started_at = time.time()
        status = self.status()
        self._broadcast({"type": "status", "status": status})
        return status

    def stop_bdf(self) -> dict[str, Any]:
        with self._lock:
            adapter = self._adapter
        if adapter is not None:
            adapter.stop_bdf()
        with self._lock:
            self._bdf_active = False
            self._bdf_path = None
            self._bdf_started_at = None
        status = self.status()
        self._broadcast({"type": "status", "status": status})
        return status

    def send_bdf_marker(self, label: str) -> None:
        with self._lock:
            adapter = self._adapter
            active = self._bdf_active
        if adapter is None or not active:
            raise RuntimeError("BDF recording is not active.")
        adapter.send_bdf_marker(label)
        self._broadcast(
            {
                "type": "event",
                "source": "bdf",
                "label": label,
                "timestamp_ms": time.time() * 1000.0,
            }
        )

    def set_lsl(self, enabled: bool) -> dict[str, Any]:
        with self._lock:
            if self._adapter is None or self._state != "SIGNAL":
                raise RuntimeError("Data acquisition must be running to toggle LSL.")
            adapter = self._adapter
        state = adapter.set_lsl(enabled)
        with self._lock:
            self._lsl_active = state
        status = self.status()
        self._broadcast({"type": "status", "status": status})
        return status

    def extra_action(self, action: str, params: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            if self._adapter is None:
                raise RuntimeError("No device connected.")
            adapter = self._adapter
        return adapter.extra_action(action, params)

    def shutdown(self) -> None:
        self.disconnect()

    def _start_worker_thread(self, mode: str) -> None:
        self._stop_worker.clear()
        self._worker = Thread(
            target=self._worker_loop,
            args=(mode,),
            daemon=True,
            name=f"eConEXG-{mode}",
        )
        self._worker.start()

    def _stop_worker_thread(self) -> None:
        self._stop_worker.set()
        worker = self._worker
        if worker is not None and worker.is_alive():
            worker.join(timeout=2.0)
        self._worker = None

    def _worker_loop(self, mode: str) -> None:
        if mode == "SIGNAL":
            self._signal_loop()
        elif mode == "IMPEDANCE":
            self._impedance_loop()

    def _signal_loop(self) -> None:
        pending: list[np.ndarray] = []
        pending_triggers: list[tuple[int, int]] = []
        pending_samples = 0
        decim_phase = 0
        last_decim = 1
        last_flush = time.perf_counter()
        last_meta = time.perf_counter()
        rate_window_start = time.perf_counter()
        rate_window_samples = 0

        while not self._stop_worker.is_set():
            with self._lock:
                adapter = self._adapter
                decim = self._decim_factor
                display_fs = self._display_fs
            if adapter is None:
                break

            try:
                chunk = adapter.read_chunk(timeout=0.02)
            except Exception as exc:
                with self._lock:
                    self._last_error = str(exc)
                    self._state = "IDLE"
                    if self._last_impedance_snapshot is not None:
                        self._last_impedance_snapshot = {
                            **self._last_impedance_snapshot,
                            "active": False,
                        }
                self._broadcast({"type": "error", "message": str(exc)})
                self._broadcast({"type": "status", "status": self.status()})
                break

            now = time.perf_counter()
            if chunk is not None and chunk.eeg.size > 0:
                eeg = chunk.eeg
                if eeg.ndim == 1:
                    eeg = eeg[:, None]
                with self._lock:
                    filtered = self._stream_filter.process(eeg)
                for sample_idx, code in chunk.triggers:
                    pending_triggers.append((pending_samples + sample_idx, code))
                pending.append(filtered)
                pending_samples += filtered.shape[0]
                rate_window_samples += filtered.shape[0]

            if pending_samples > 0 and (now - last_flush >= 0.020 or pending_samples >= 512):
                merged = np.vstack(pending) if len(pending) > 1 else pending[0]
                pending.clear()

                if decim != last_decim:
                    decim_phase = 0
                    last_decim = decim

                if decim > 1:
                    disp, decim_phase = decimate_chunk_with_phase(merged, decim, decim_phase)
                else:
                    disp = merged

                if disp.shape[0] > 0:
                    ch_count = disp.shape[1]
                    sample_count = disp.shape[0]
                    ts_ms = time.time() * 1000.0
                    header = BINARY_HEADER_STRUCT.pack(
                        b"EX",
                        1,
                        0,
                        ch_count,
                        sample_count,
                        float(display_fs),
                        ts_ms,
                    )
                    payload = np.ascontiguousarray(disp.T, dtype="<f4").tobytes()
                    self._broadcast(header + payload)

                if pending_triggers:
                    for sample_idx, code in pending_triggers:
                        self._broadcast(
                            {
                                "type": "trigger",
                                "code": int(code),
                                "sample_offset": int(sample_idx // max(1, decim)),
                                "timestamp_ms": time.time() * 1000.0,
                            }
                        )
                    pending_triggers.clear()

                pending_samples = 0
                last_flush = now

            if now - rate_window_start >= 1.0:
                elapsed = now - rate_window_start
                with self._lock:
                    self._actual_fs = rate_window_samples / elapsed
                rate_window_samples = 0
                rate_window_start = now

            if now - last_meta >= 1.5:
                try:
                    bat = adapter.get_battery()
                    drop = adapter.get_packet_drop()
                except Exception:
                    bat = None
                    drop = 0
                with self._lock:
                    self._battery = bat
                    self._packet_drop = drop
                self._broadcast({"type": "status", "status": self.status()})
                last_meta = now

    def _impedance_loop(self) -> None:
        with self._lock:
            init_channels = list(self._channels)
            init_snap = self._last_impedance_snapshot
        started_ms = (
            float(init_snap["started_ms"])
            if init_snap and init_snap.get("started_ms") is not None
            else time.time() * 1000.0
        )
        poll_seq = 0
        frame_seq = 0
        has_frame = False
        last_frame_ms: Optional[float] = None
        last_values: list[Optional[float]] = [None] * len(init_channels)
        last_statuses: list[str] = ["pending"] * len(init_channels)

        while not self._stop_worker.is_set():
            with self._lock:
                adapter = self._adapter
                channels = list(self._channels)
            if adapter is None:
                break

            n_ch = len(channels)
            if len(last_values) != n_ch:
                last_values = [None] * n_ch
                last_statuses = ["pending"] * n_ch
                has_frame = False
                last_frame_ms = None

            try:
                reading = adapter.read_impedance_snapshot()
                bat = adapter.get_battery()
            except Exception as exc:
                with self._lock:
                    self._last_error = str(exc)
                    self._state = "IDLE"
                    if self._last_impedance_snapshot is not None:
                        self._last_impedance_snapshot = {
                            **self._last_impedance_snapshot,
                            "active": False,
                        }
                self._broadcast({"type": "error", "message": str(exc)})
                self._broadcast({"type": "status", "status": self.status()})
                break

            now_ms = time.time() * 1000.0
            poll_seq += 1
            is_fresh = False

            if reading.values is not None:
                raw_vals = list(reading.values[:n_ch])
                raw_stats = list(reading.statuses[:n_ch])
                while len(raw_vals) < n_ch:
                    raw_vals.append(None)
                while len(raw_stats) < n_ch:
                    raw_stats.append("open")
                last_values = raw_vals
                last_statuses = raw_stats
                if reading.is_fresh or not has_frame:
                    has_frame = True
                    frame_seq += 1
                    last_frame_ms = now_ms
                    is_fresh = True

            detected_count = sum(1 for st in last_statuses if st == "ok")
            open_count = sum(1 for st in last_statuses if st == "open")
            pending_count = sum(1 for st in last_statuses if st == "pending")
            expected_ms = max(250, int(reading.expected_refresh_ms))
            stale_threshold_ms = max(IMPEDANCE_STALE_THRESHOLD_MS, expected_ms * 3)
            if has_frame and last_frame_ms is not None:
                stale_ms = int(round(max(0.0, now_ms - last_frame_ms)))
            else:
                stale_ms = int(round(max(0.0, now_ms - started_ms)))

            payload: dict[str, Any] = {
                "type": "impedance",
                "active": True,
                "channels": channels,
                "values": list(last_values),
                "statuses": list(last_statuses),
                "has_frame": has_frame,
                "is_fresh": is_fresh,
                "poll_seq": poll_seq,
                "frame_seq": frame_seq,
                "poll_interval_ms": int(IMPEDANCE_POLL_INTERVAL_SEC * 1000),
                "expected_refresh_ms": expected_ms,
                "stale_threshold_ms": stale_threshold_ms,
                "started_ms": started_ms,
                "last_frame_ms": last_frame_ms,
                "stale_ms": stale_ms,
                "detected_count": detected_count,
                "open_count": open_count,
                "pending_count": pending_count,
                "total_count": n_ch,
                "timestamp_ms": now_ms,
            }
            with self._lock:
                self._last_impedance = list(last_values)
                self._last_impedance_snapshot = payload
                self._battery = bat
            self._broadcast(payload)
            self._stop_worker.wait(IMPEDANCE_POLL_INTERVAL_SEC)
