from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from collections import deque
from datetime import datetime
from threading import Lock
from typing import Any, Optional

from .models import TriggerConfig


def _is_irecorder_usb_port(port_info: Any) -> bool:
    serial_num = str(getattr(port_info, "serial_number", "") or "").lower()
    device = str(getattr(port_info, "device", "") or "").lower()
    desc = str(getattr(port_info, "description", "") or "").lower()
    return (
        serial_num.startswith("ir1_")
        or serial_num.startswith("ire")
        or "irecorder" in device
        or "irecorder" in desc
    )


class TriggerService:
    """Thread-safe hardware/relay trigger manager for TCIPA Web."""

    def __init__(self) -> None:
        self._lock = Lock()
        self._config = TriggerConfig()
        self._serial: Any = None
        self._connected = False
        self._resolved_port: Optional[str] = None
        self._last_sent_perf: Optional[float] = None
        self._last_error: Optional[str] = None
        self._event_log: deque[dict[str, Any]] = deque(maxlen=100)
        self._stats = {"sent": 0, "throttled": 0, "error": 0, "skipped_off": 0}

    @staticmethod
    def list_ports() -> list[dict[str, Any]]:
        from serial.tools.list_ports import comports

        ports: list[dict[str, Any]] = []
        for p in comports():
            vid = getattr(p, "vid", None)
            pid = getattr(p, "pid", None)
            desc = str(getattr(p, "description", "") or "Serial Port")
            serial_num = str(getattr(p, "serial_number", "") or "")
            is_amp = _is_irecorder_usb_port(p)
            hint = "other"
            badge = ""
            if is_amp:
                hint = "amplifier"
                badge = " [iRecorder 放大器串口，勿误选作打标盒]"
            elif vid == 0x0403 and pid == 0x6001:
                hint = "wireless"
                badge = " [推荐: 无线打标盒 FT232R]"
            elif vid == 0x0483 and pid == 0x5740:
                hint = "wired"
                badge = " [疑似有线打标盒 STM32]"

            vid_pid = f" ({vid:04X}:{pid:04X})" if vid is not None and pid is not None else ""
            ports.append(
                {
                    "id": str(p.device),
                    "label": f"{p.device} - {desc}{vid_pid}{badge}",
                    "hint": hint,
                    "serial": serial_num,
                    "vid": f"{vid:04X}" if vid is not None else None,
                    "pid": f"{pid:04X}" if pid is not None else None,
                }
            )
        return ports

    def reset_session_stats(self) -> None:
        with self._lock:
            self._stats = {"sent": 0, "throttled": 0, "error": 0, "skipped_off": 0}
            self._event_log.clear()

    def status(self) -> dict[str, Any]:
        with self._lock:
            return {
                "connected": self._connected,
                "mode": self._config.mode,
                "port": self._resolved_port or self._config.port,
                "relay_url": self._config.relay_url,
                "strategy": self._config.strategy,
                "min_interval_ms": self._config.min_interval_ms,
                "last_error": self._last_error,
                "stats": dict(self._stats),
                "recent_events": list(self._event_log)[-20:],
            }

    def set_config(self, config: TriggerConfig) -> dict[str, Any]:
        config.validate()
        if config.mode == "off":
            self.disconnect()
        with self._lock:
            self._config = config
            if config.mode == "off":
                self._last_error = None
            return self._unlocked_status()

    def _find_serial_port(self, mode: str) -> str:
        from serial.tools.list_ports import comports

        for p in comports():
            if _is_irecorder_usb_port(p):
                continue
            vid = getattr(p, "vid", None)
            pid = getattr(p, "pid", None)
            if mode == "wireless" and vid == 0x0403 and pid == 0x6001:
                return str(p.device)
            if mode == "wired" and vid == 0x0483 and pid == 0x5740:
                return str(p.device)
        if mode == "wireless":
            raise RuntimeError(
                "未找到无线打标盒 (FTDI 0403:6001)。请确认已插入 USB 或手动选择串口。"
            )
        raise RuntimeError(
            "未找到有线打标盒 (STM32 0483:5740，已自动跳过 iRecorder 放大器串口)。请检查连接或手动选择串口。"
        )

    def connect(self, config: TriggerConfig) -> dict[str, Any]:
        config.validate()
        self.disconnect()

        with self._lock:
            self._config = config
            self._last_error = None

            if config.mode == "off":
                self._connected = False
                self._resolved_port = None
                return self._unlocked_status()

            if config.mode in ("wireless", "wired"):
                from serial import Serial

                target_port = config.port or self._find_serial_port(config.mode)
                baudrate = 115200 if config.mode == "wireless" else 9600
                ser = Serial(target_port, baudrate=baudrate, timeout=1)
                if config.mode == "wireless":
                    time.sleep(0.1)
                self._serial = ser
                self._resolved_port = target_port
                self._connected = True
                self._last_sent_perf = None
                return self._unlocked_status()

            if config.mode == "http_relay":
                url = f"{config.relay_url.rstrip('/')}/api/trigger/status"
                try:
                    with urllib.request.urlopen(url, timeout=1.5) as resp:
                        if resp.status != 200:
                            raise RuntimeError(f"HTTP {resp.status}")
                        payload = json.loads(resp.read().decode("utf-8"))
                        if not payload.get("connected"):
                            self._last_error = (
                                "已连接 eConEXG HTTP 中转，但对端尚未连接 TriggerBox。"
                            )
                except Exception as exc:
                    raise RuntimeError(
                        f"无法连接 eConEXG HTTP 中转 ({config.relay_url}): {exc}"
                    ) from exc
                self._connected = True
                self._resolved_port = config.relay_url
                self._last_sent_perf = None
                return self._unlocked_status()

            raise ValueError(f"Unsupported trigger mode: {config.mode}")

    def disconnect(self) -> dict[str, Any]:
        with self._lock:
            ser = self._serial
            self._serial = None
            self._connected = False
            self._resolved_port = None
            self._last_sent_perf = None
            if ser is not None:
                try:
                    ser.close()
                except Exception:
                    pass
            return self._unlocked_status()

    def _unlocked_status(self) -> dict[str, Any]:
        return {
            "connected": self._connected,
            "mode": self._config.mode,
            "port": self._resolved_port or self._config.port,
            "relay_url": self._config.relay_url,
            "strategy": self._config.strategy,
            "min_interval_ms": self._config.min_interval_ms,
            "last_error": self._last_error,
            "stats": dict(self._stats),
            "recent_events": list(self._event_log)[-20:],
        }

    def send(
        self,
        code: int,
        label: str = "",
        force: bool = False,
    ) -> dict[str, Any]:
        code_int = int(code)
        if code_int < 1 or code_int > 255:
            raise ValueError(f"Trigger code must be 1..255, got {code_int}")

        ts_str = datetime.now().astimezone().strftime("%H:%M:%S.%f")[:-3]
        with self._lock:
            mode = self._config.mode
            if mode == "off" or not self._connected:
                self._stats["skipped_off"] += 1
                rec = {
                    "time": ts_str,
                    "code": code_int,
                    "label": label,
                    "status": "off" if mode == "off" else "disconnected",
                    "mode": mode,
                    "latency_ms": 0.0,
                }
                self._event_log.append(rec)
                return rec

            if mode == "wireless" and code_int == 13:
                self._stats["error"] += 1
                rec = {
                    "time": ts_str,
                    "code": code_int,
                    "label": label,
                    "status": "error",
                    "error": "Code 13 is reserved in wireless TriggerBox protocol.",
                    "mode": mode,
                    "latency_ms": 0.0,
                }
                self._event_log.append(rec)
                return rec

            now_perf = time.perf_counter()
            if (
                not force
                and mode in ("wireless", "http_relay")
                and self._last_sent_perf is not None
                and self._config.min_interval_ms > 0
            ):
                elapsed_ms = (now_perf - self._last_sent_perf) * 1000.0
                if elapsed_ms < self._config.min_interval_ms:
                    self._stats["throttled"] += 1
                    rec = {
                        "time": ts_str,
                        "code": code_int,
                        "label": label,
                        "status": "throttled",
                        "mode": mode,
                        "latency_ms": round(elapsed_ms, 2),
                    }
                    self._event_log.append(rec)
                    return rec

            t0 = time.perf_counter()
            try:
                if mode == "wireless":
                    assert self._serial is not None
                    self._serial.write(bytes([code_int]) + b"\x55\x66\x0d")
                elif mode == "wired":
                    assert self._serial is not None
                    self._serial.write(bytes([code_int]))
                elif mode == "http_relay":
                    req = urllib.request.Request(
                        f"{self._config.relay_url.rstrip('/')}/api/trigger/marker",
                        data=json.dumps({"code": code_int}).encode("utf-8"),
                        headers={"Content-Type": "application/json"},
                        method="POST",
                    )
                    with urllib.request.urlopen(req, timeout=0.8) as resp:
                        if resp.status != 200:
                            raise RuntimeError(f"Relay HTTP {resp.status}")
                self._last_sent_perf = time.perf_counter()
                latency = (self._last_sent_perf - t0) * 1000.0
                self._stats["sent"] += 1
                self._last_error = None
                rec = {
                    "time": ts_str,
                    "code": code_int,
                    "label": label,
                    "status": "sent",
                    "mode": mode,
                    "latency_ms": round(latency, 2),
                }
                self._event_log.append(rec)
                return rec
            except Exception as exc:
                self._stats["error"] += 1
                self._last_error = str(exc)
                rec = {
                    "time": ts_str,
                    "code": code_int,
                    "label": label,
                    "status": "error",
                    "error": str(exc),
                    "mode": mode,
                    "latency_ms": round((time.perf_counter() - t0) * 1000.0, 2),
                }
                self._event_log.append(rec)
                return rec
