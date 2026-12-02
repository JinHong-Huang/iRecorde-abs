from __future__ import annotations

from threading import Lock
from typing import Any, Optional


class TriggerController:
    """Thread-safe controller for TriggerBox (Wired/Wireless) and LightStimulator."""

    def __init__(self) -> None:
        self._lock = Lock()
        self._dev = None
        self._kind: Optional[str] = None
        self._port: Optional[str] = None

    @staticmethod
    def list_ports() -> list[dict[str, str]]:
        from serial.tools.list_ports import comports

        ports = []
        for p in comports():
            desc = p.description or "Serial Port"
            vid_pid = (
                f" ({p.vid:04X}:{p.pid:04X})"
                if p.vid is not None and p.pid is not None
                else ""
            )
            ports.append(
                {
                    "id": str(p.device),
                    "label": f"{p.device} - {desc}{vid_pid}",
                }
            )
        return ports

    def status(self) -> dict[str, Any]:
        with self._lock:
            return {
                "connected": self._dev is not None,
                "kind": self._kind,
                "port": self._port,
            }

    def connect(self, kind: str, port: Optional[str] = None) -> dict[str, Any]:
        from eConEXG import lightStimulator, triggerBoxWired, triggerBoxWireless

        cls_map = {
            "wired": triggerBoxWired,
            "wireless": triggerBoxWireless,
            "light_stimulator": lightStimulator,
        }
        if kind not in cls_map:
            raise ValueError(f"Unsupported trigger device kind: {kind}")

        self.disconnect()
        with self._lock:
            dev = cls_map[kind](port=port if port else None)
            self._dev = dev
            self._kind = kind
            self._port = getattr(getattr(dev, "dev", None), "port", port) or "auto"
            return {
                "connected": True,
                "kind": self._kind,
                "port": self._port,
            }

    def disconnect(self) -> dict[str, Any]:
        with self._lock:
            if self._dev is not None:
                try:
                    self._dev.close_dev()
                finally:
                    self._dev = None
                    self._kind = None
                    self._port = None
            return {"connected": False, "kind": None, "port": None}

    def send_marker(self, code: int) -> None:
        with self._lock:
            if self._dev is None or self._kind not in {"wired", "wireless"}:
                raise RuntimeError("TriggerBox is not connected.")
            self._dev.sendMarker(int(code))

    def set_light_vep(self, freqs: list[float]) -> None:
        with self._lock:
            if self._dev is None or self._kind != "light_stimulator":
                raise RuntimeError("LightStimulator is not connected.")
            self._dev.vep_mode(freqs)

    def set_light_erp(self, freq: float) -> None:
        with self._lock:
            if self._dev is None or self._kind != "light_stimulator":
                raise RuntimeError("LightStimulator is not connected.")
            self._dev.erp_mode(float(freq))
