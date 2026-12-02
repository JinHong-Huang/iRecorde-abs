from __future__ import annotations

import glob
import os
import time
from queue import Queue
from threading import Thread
from typing import Literal, Optional, Union

from serial.tools.list_ports import comports

from .bt_macos_bridge import (
    extract_mac_from_port_name,
    list_paired_system_profiler_devices,
    parse_macos_bt_target,
)

_IGNORED_PORTS = (
    "bluetooth-incoming-port",
    "debug-console",
    "wlan-debug",
)


def matches_irecorder_bt_name(dev_type: str, name: str) -> bool:
    """Return True if a macOS Bluetooth device name/port matches iRecorder W8 or W16."""
    lower = name.lower()
    if dev_type == "W8":
        return "irecorder8" in lower or "ire8" in lower
    if dev_type == "W16":
        return (
            "irecorder-" in lower
            or "irecorder16" in lower
            or "ire16" in lower
        )
    return False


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
        if matches_irecorder_bt_name(dev_type, combined) and device_path not in seen_ports:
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
        self._name_to_target: dict[str, Union[tuple[str, int], str]] = {}

    @property
    def interface(self) -> str:
        return "macOS Bluetooth RFCOMM (IOBluetooth)"

    def _scan_ports(self) -> list[tuple[str, str]]:
        raw: list[tuple[str, str]] = [
            (p.device, p.description or "") for p in comports()
        ]
        known = {p[0] for p in raw}
        for path in sorted(glob.glob("/dev/cu.*")):
            if path not in known:
                raw.append((path, ""))
        return filter_macos_bt_ports(raw, self.dev_type)

    def _scan_devices(self) -> list[tuple[str, str, str, Optional[int]]]:
        """Return [(display_name, port_info, dev_id, channel_id), ...] without loading IOBluetooth."""
        results: list[tuple[str, str, str, Optional[int]]] = []
        seen_macs: set[str] = set()
        mac_to_target: dict[str, tuple[str, int]] = {}

        for name, mac, ch in list_paired_system_profiler_devices():
            if not matches_irecorder_bt_name(self.dev_type, name):
                continue
            ch_id = ch if ch and ch > 0 else 0
            dev_id = f"{mac}:{ch}" if ch and ch > 0 else mac
            target = (mac, ch_id)
            self._name_to_target[name] = target
            self._name_to_target[mac] = target
            self._name_to_target[dev_id] = target
            mac_to_target[mac] = target
            if mac not in seen_macs:
                seen_macs.add(mac)
                results.append((name, mac, dev_id, ch_id))

        for short_name, port in self._scan_ports():
            port_mac = extract_mac_from_port_name(port)
            if port_mac and port_mac in mac_to_target:
                target = mac_to_target[port_mac]
                self._name_to_target[short_name] = target
                self._name_to_target[port] = target
                continue
            if port_mac:
                target = (port_mac, 0)
                self._name_to_target[short_name] = target
                self._name_to_target[port] = target
                if port_mac not in seen_macs:
                    seen_macs.add(port_mac)
                    results.append((short_name, port, port_mac, 0))
            else:
                self._name_to_target[short_name] = port
                self._name_to_target[port] = port
                results.append((short_name, port, port, None))

        return results

    def _cached_channel_for_mac(self, mac: str) -> int:
        cached = self._name_to_target.get(mac)
        if isinstance(cached, tuple) and len(cached) >= 2:
            return int(cached[1])
        return 0

    def run(self) -> None:
        added: set[str] = set()
        while self.__search_flag:
            for display_name, port_info, dev_id, _ch in self._scan_devices():
                if dev_id not in added:
                    added.add(dev_id)
                    self.device_queue.put([display_name, port_info, dev_id])
            time.sleep(0.5)

    def stop(self) -> None:
        self.__search_flag = False

    def connect(self, addr: str) -> Union[tuple[str, int], str]:
        self.stop()
        candidate = addr.strip()
        if not self._name_to_target:
            self._scan_devices()

        if not candidate:
            found = self._scan_devices()
            if found:
                _, _, dev_id, ch = found[0]
                cached = self._name_to_target.get(dev_id)
                if cached is not None:
                    return cached
                return (dev_id, ch) if ch is not None else dev_id

        if candidate in self._name_to_target:
            return self._name_to_target[candidate]

        mac, explicit_ch = parse_macos_bt_target(candidate)
        if mac:
            ch_id = (
                explicit_ch
                if explicit_ch is not None
                else self._cached_channel_for_mac(mac)
            )
            return (mac, ch_id)

        if candidate.startswith("/dev/"):
            if not os.path.exists(candidate):
                raise Exception(
                    f"Bluetooth SPP serial port '{addr}' not found. "
                    "On macOS, pair the iRecorder W8/W16 in System Settings -> Bluetooth first "
                    "(showing 'Not Connected' after pairing is normal for SPP)."
                )
            port_mac = extract_mac_from_port_name(candidate)
            if port_mac:
                return (port_mac, self._cached_channel_for_mac(port_mac))
            return candidate

        for display_name, _port_info, dev_id, ch in self._scan_devices():
            if candidate in (display_name, dev_id):
                cached = self._name_to_target.get(dev_id)
                if cached is not None:
                    return cached
                return (dev_id, ch) if ch is not None else dev_id

        raise Exception(
            f"Bluetooth SPP device '{addr}' not found. "
            "On macOS, pair the iRecorder W8/W16 in System Settings -> Bluetooth first "
            "(showing 'Not Connected' after pairing is normal for SPP), "
            "or enter its MAC address (e.g. CC:78:AB:2C:6B:06)."
        )
