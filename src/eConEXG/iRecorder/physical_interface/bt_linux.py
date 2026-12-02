from __future__ import annotations

import glob
import re
import shutil
import subprocess
import time
from queue import Queue
from threading import Thread
from typing import Literal, Optional

_MAC_RE = re.compile(r"^[0-9A-F]{2}(:[0-9A-F]{2}){5}$")


def parse_bluetoothctl_devices(output: str) -> list[tuple[str, str]]:
    """Parse `bluetoothctl devices` output into (mac, name) pairs."""
    devices: list[tuple[str, str]] = []
    for raw_line in output.splitlines():
        line = raw_line.strip()
        if not line.startswith("Device "):
            continue
        parts = line.split(maxsplit=2)
        if len(parts) < 3:
            continue
        mac = parts[1].strip().upper()
        name = parts[2].strip()
        if _MAC_RE.match(mac) and name:
            devices.append((mac, name))
    return devices


def parse_sdptool_rfcomm_channel(output: str) -> Optional[int]:
    """Extract RFCOMM channel for Serial Port Profile (0x1101) from `sdptool browse`."""
    in_spp_block = False
    for raw_line in output.splitlines():
        line = raw_line.strip()
        if line.startswith("Service Name:"):
            in_spp_block = "serial" in line.lower() or "spp" in line.lower()
        elif "0x1101" in line.lower() or "serial port" in line.lower():
            in_spp_block = True
        elif in_spp_block and line.lower().startswith("channel:"):
            try:
                return int(line.split(":", 1)[1].strip())
            except ValueError:
                pass
    # Fallback: first Channel: found anywhere in SDP output
    for raw_line in output.splitlines():
        line = raw_line.strip()
        if line.lower().startswith("channel:"):
            try:
                return int(line.split(":", 1)[1].strip())
            except ValueError:
                pass
    return None


def matches_irecorder_bt_name(dev_type: str, name: str) -> bool:
    lower = name.lower()
    if dev_type == "W8":
        return "irecorder8-" in lower or "ire8-" in lower
    if dev_type == "W16":
        return (
            "irecorder-" in lower
            or "irecorder16-" in lower
            or "ire16-" in lower
        )
    return False


def parse_mac_and_channel(target: str) -> tuple[str, Optional[int]]:
    """Parse `AA:BB:CC:DD:EE:FF` or `AA:BB:CC:DD:EE:FF:2` into (mac, channel)."""
    cleaned = target.strip().replace("-", ":").upper()
    parts = cleaned.split(":")
    if len(parts) == 7 and parts[-1].isdigit():
        mac = ":".join(parts[:6])
        ch = int(parts[-1])
        if _MAC_RE.match(mac) and 1 <= ch <= 30:
            return mac, ch
    if _MAC_RE.match(cleaned):
        return cleaned, None
    raise ValueError(
        f"Invalid Bluetooth address '{target}'. Expected MAC (e.g. AA:BB:CC:DD:EE:FF), MAC:CH, or /dev/rfcomm0."
    )


class btLinux(Thread):
    def __init__(self, dev_type: Literal["W8", "W16"], device_queue: Queue):
        super().__init__(daemon=True)
        self.device_queue = device_queue
        self.dev_type = dev_type
        self.__search_flag = True
        self._name_to_addr: dict[str, str] = {}
        self.__interface = self.validate_interface()

    @property
    def interface(self) -> str:
        return self.__interface

    def validate_interface(self) -> str:
        btctl = shutil.which("bluetoothctl")
        if not btctl:
            return "Linux Bluetooth (RFCOMM)"
        try:
            res = subprocess.run(
                [btctl, "show"],
                capture_output=True,
                text=True,
                timeout=3,
            )
            for line in res.stdout.splitlines():
                if line.strip().startswith("Controller "):
                    return line.strip()
        except Exception:
            pass
        return "Linux Bluetooth (RFCOMM)"

    def _collect_once(self, added: set[str]) -> None:
        btctl = shutil.which("bluetoothctl")
        if btctl:
            try:
                res = subprocess.run(
                    [btctl, "devices"],
                    capture_output=True,
                    text=True,
                    timeout=3,
                )
                for mac, name in parse_bluetoothctl_devices(res.stdout):
                    if not matches_irecorder_bt_name(self.dev_type, name):
                        continue
                    self._name_to_addr[name] = mac
                    if mac not in added:
                        added.add(mac)
                        self.device_queue.put([name, mac, mac])
            except Exception:
                pass

        for rfcomm_path in sorted(glob.glob("/dev/rfcomm*")):
            if rfcomm_path not in added:
                added.add(rfcomm_path)
                self._name_to_addr[rfcomm_path] = rfcomm_path
                self.device_queue.put([rfcomm_path, rfcomm_path, rfcomm_path])

    def run(self) -> None:
        added: set[str] = set()
        self._collect_once(added)
        btctl = shutil.which("bluetoothctl")
        while self.__search_flag:
            if btctl:
                try:
                    subprocess.run(
                        [btctl, "--timeout", "3", "scan", "on"],
                        capture_output=True,
                        text=True,
                        timeout=5,
                    )
                except Exception:
                    time.sleep(1.0)
            else:
                time.sleep(1.0)
            if not self.__search_flag:
                break
            self._collect_once(added)

    def stop(self) -> None:
        self.__search_flag = False

    def _resolve_rfcomm_channel(self, mac: str) -> int:
        sdptool = shutil.which("sdptool")
        if not sdptool:
            return 1
        try:
            res = subprocess.run(
                [sdptool, "browse", mac],
                capture_output=True,
                text=True,
                timeout=6,
            )
            ch = parse_sdptool_rfcomm_channel(res.stdout)
            if ch is not None and 1 <= ch <= 30:
                return ch
        except Exception:
            pass
        return 1

    def connect(self, addr: str):
        self.stop()
        resolved = self._name_to_addr.get(addr.strip(), addr.strip())
        if resolved.startswith("/dev/"):
            return resolved
        mac, explicit_ch = parse_mac_and_channel(resolved)
        channel = explicit_ch if explicit_ch is not None else self._resolve_rfcomm_channel(mac)
        return (mac, channel)
