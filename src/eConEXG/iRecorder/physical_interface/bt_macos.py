from __future__ import annotations

import glob
import os
import time
from queue import Queue
from threading import Thread
from typing import Literal

from serial.tools.list_ports import comports

_IGNORED_PORTS = (
    "bluetooth-incoming-port",
    "debug-console",
    "wlan-debug",
)


def filter_macos_bt_ports(
    ports: list[tuple[str, str]],
    dev_type: str,
) -> list[tuple[str, str]]:
    """Filter macOS /dev/cu.* serial ports matching paired iRecorder W8/W16 SPP devices."""
    matched: list[tuple[str, str]] = []
    seen_ports: set[str] = set()
    for device_path, description in ports:
        path_lower = device_path.lower()
        desc_lower = description.lower()
        if any(ignored in path_lower for ignored in _IGNORED_PORTS):
            continue
        if not path_lower.startswith("/dev/cu."):
            continue
        combined = f"{path_lower} {desc_lower}"
        is_match = False
        if dev_type == "W8":
            is_match = "irecorder8" in combined or "ire8" in combined
        elif dev_type == "W16":
            is_match = (
                "irecorder-" in combined
                or "irecorder16" in combined
                or "ire16" in combined
            )
        if is_match and device_path not in seen_ports:
            seen_ports.add(device_path)
            short_name = device_path.replace("/dev/cu.", "")
            matched.append((short_name, device_path))
    return matched


class btMacOS(Thread):
    def __init__(self, dev_type: Literal["W8", "W16"], device_queue: Queue):
        super().__init__(daemon=True)
        self.device_queue = device_queue
        self.dev_type = dev_type
        self.__search_flag = True
        self._name_to_port: dict[str, str] = {}

    @property
    def interface(self) -> str:
        return "macOS Bluetooth SPP (Serial)"

    def _scan_ports(self) -> list[tuple[str, str]]:
        raw: list[tuple[str, str]] = [
            (p.device, p.description or "") for p in comports()
        ]
        known = {p[0] for p in raw}
        for path in sorted(glob.glob("/dev/cu.*")):
            if path not in known:
                raw.append((path, ""))
        return filter_macos_bt_ports(raw, self.dev_type)

    def run(self) -> None:
        added: set[str] = set()
        while self.__search_flag:
            for display_name, port in self._scan_ports():
                self._name_to_port[display_name] = port
                self._name_to_port[port] = port
                if port not in added:
                    added.add(port)
                    self.device_queue.put([display_name, port, port])
            time.sleep(0.5)

    def stop(self) -> None:
        self.__search_flag = False

    def connect(self, addr: str) -> str:
        self.stop()
        candidate = addr.strip()
        if not candidate:
            found = self._scan_ports()
            if found:
                return found[0][1]
        resolved = self._name_to_port.get(candidate, candidate)
        if resolved.startswith("/dev/") and os.path.exists(resolved):
            return resolved
        for display_name, port in self._scan_ports():
            if candidate in (display_name, port):
                return port
        raise Exception(
            f"Bluetooth SPP serial port '{addr}' not found. "
            "On macOS, pair the iRecorder W8/W16 in System Settings -> Bluetooth first, "
            "or enter its /dev/cu.* path manually."
        )
