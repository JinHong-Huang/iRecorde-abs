from __future__ import annotations

import ctypes
import json
import os
import re
import subprocess
import sys
import threading
from queue import Empty, Queue
from typing import Any, Optional

_BRIDGE_ENV_FLAG = "ECONEXG_MACOS_BT_BRIDGE"
_RE_12HEX = re.compile(r"([0-9a-fA-F]{12})")


def parse_macos_bt_target(target: str) -> tuple[Optional[str], Optional[int]]:
    """Parse MAC or MAC:channel string into (UPPER_COLON_MAC, optional_channel)."""
    raw = target.strip()
    if not raw or raw.startswith("/dev/"):
        return None, None

    channel: Optional[int] = None
    addr_part = raw
    if ":" in raw:
        maybe_addr, maybe_ch = raw.rsplit(":", 1)
        if maybe_ch.isdigit() and len(maybe_addr.replace(":", "").replace("-", "")) == 12:
            channel = int(maybe_ch)
            addr_part = maybe_addr

    compact = addr_part.replace(":", "").replace("-", "").strip()
    if len(compact) == 12 and all(c in "0123456789abcdefABCDEF" for c in compact):
        upper = compact.upper()
        mac = ":".join(upper[i : i + 2] for i in range(0, 12, 2))
        return mac, channel
    return None, None


def to_iobluetooth_addr(mac: str) -> str:
    """Convert MAC string into lowercase dash-separated IOBluetooth format."""
    compact = mac.replace(":", "").replace("-", "").strip().lower()
    if len(compact) == 12:
        return "-".join(compact[i : i + 2] for i in range(0, 12, 2))
    return mac.strip().lower().replace(":", "-")


def extract_mac_from_port_name(port_or_name: str) -> Optional[str]:
    """Extract a 12-hex MAC suffix from '/dev/cu.iRecorder8-cc78ab2c6b06' or similar."""
    match = _RE_12HEX.search(port_or_name)
    if not match:
        return None
    upper = match.group(1).upper()
    return ":".join(upper[i : i + 2] for i in range(0, 12, 2))


def parse_system_profiler_bluetooth(
    json_text: str,
) -> list[tuple[str, str, Optional[int]]]:
    """Parse `system_profiler SPBluetoothDataType -json` output into [(name, MAC, None)]."""
    try:
        payload = json.loads(json_text)
    except Exception:
        return []

    sections = payload.get("SPBluetoothDataType")
    if not isinstance(sections, list):
        return []

    results: list[tuple[str, str, Optional[int]]] = []
    seen_macs: set[str] = set()
    for controller in sections:
        if not isinstance(controller, dict):
            continue
        for key in ("device_connected", "device_not_connected"):
            entries = controller.get(key)
            if not isinstance(entries, list):
                continue
            for item in entries:
                if not isinstance(item, dict):
                    continue
                for name, meta in item.items():
                    if not isinstance(meta, dict):
                        continue
                    raw_addr = str(meta.get("device_address") or "").strip()
                    mac, _ = parse_macos_bt_target(raw_addr)
                    if not mac or mac in seen_macs:
                        continue
                    seen_macs.add(mac)
                    results.append((str(name).strip() or f"BT-{mac}", mac, None))
    return results


def list_paired_system_profiler_devices() -> list[tuple[str, str, Optional[int]]]:
    """Query paired Bluetooth devices via `system_profiler` without loading IOBluetooth (TCC-safe)."""
    try:
        proc = subprocess.run(
            ["system_profiler", "SPBluetoothDataType", "-json"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        if proc.returncode != 0 or not proc.stdout:
            return []
        return parse_system_profiler_bluetooth(proc.stdout)
    except Exception:
        return []


_iobluetooth_cache: Optional[dict[str, Any]] = None


def _load_iobluetooth() -> dict[str, Any]:
    global _iobluetooth_cache
    if _iobluetooth_cache is not None:
        return _iobluetooth_cache

    import objc

    ns: dict[str, Any] = {}
    objc.loadBundle(
        "IOBluetooth",
        bundle_path="/System/Library/Frameworks/IOBluetooth.framework",
        module_globals=ns,
    )
    objc.registerMetaDataForSelector(
        b"IOBluetoothDevice",
        b"openRFCOMMChannelSync:withChannelID:delegate:",
        {"arguments": {2: {"type_modifier": b"o"}}},
    )
    objc.registerMetaDataForSelector(
        b"IOBluetoothRFCOMMChannel",
        b"writeSync:length:",
        {"arguments": {2: {"type": b"n^v", "c_array_length_in_arg": 3}}},
    )
    objc.registerMetaDataForSelector(
        b"IOBluetoothSDPServiceRecord",
        b"getRFCOMMChannelID:",
        {"arguments": {2: {"type": b"o^C"}}},
    )
    _iobluetooth_cache = ns
    return ns


def _sdp_record_rfcomm_channel(record: Any) -> Optional[int]:
    try:
        res, cid = record.getRFCOMMChannelID_(None)
        if res == 0 and cid:
            return int(cid)
    except Exception:
        pass
    return None


def resolve_rfcomm_channel(dev: Any) -> int:
    """Resolve RFCOMM channel ID from paired device SDP records, preferring Serial Port (0x1101)."""
    fallback_ch: Optional[int] = None
    try:
        services = dev.services() or []
    except Exception:
        services = []

    for rec in services:
        cid = _sdp_record_rfcomm_channel(rec)
        if not cid:
            continue
        if fallback_ch is None:
            fallback_ch = cid
        if "00 00 11 01" in str(rec).lower():
            return cid
    return fallback_ch if fallback_ch is not None else 5


def list_paired_iobluetooth_devices() -> list[tuple[str, str, Optional[int]]]:
    """Return [(name, UPPER_COLON_MAC, rfcomm_channel_id), ...] from macOS IOBluetooth."""
    try:
        ns = _load_iobluetooth()
        dev_cls = ns["IOBluetoothDevice"]
        paired = dev_cls.pairedDevices() or []
    except Exception:
        return []

    results: list[tuple[str, str, Optional[int]]] = []
    for dev in paired:
        try:
            name = str(dev.name() or "").strip()
            raw_addr = str(dev.addressString() or "").strip()
            mac, _ = parse_macos_bt_target(raw_addr)
            if not mac:
                continue
            ch = resolve_rfcomm_channel(dev)
            results.append((name or f"BT-{mac}", mac, ch))
        except Exception:
            continue
    return results


def _write_all(fd: int, data: bytes) -> None:
    view = memoryview(data)
    written = 0
    total = len(view)
    while written < total:
        n = os.write(fd, view[written:])
        if n <= 0:
            raise OSError("Short write to stdout pipe")
        written += n


def run_bridge(address: str, channel_id: int = 0) -> int:
    """Run IOBluetooth RFCOMM bridge on the MainThread NSRunLoop, piping stdin/stdout."""
    import objc
    from Foundation import NSDate, NSObject, NSRunLoop

    ns = _load_iobluetooth()
    dev_cls = ns["IOBluetoothDevice"]

    stop_event = threading.Event()
    tx_queue: Queue[bytes] = Queue()

    class RFCOMMDelegate(NSObject):
        def init(self):
            self = objc.super(RFCOMMDelegate, self).init()
            return self

        @objc.typedSelector(b"v@:@^vQ")
        def rfcommChannelData_data_length_(self, _channel, data_ptr, length):
            if not length or stop_event.is_set():
                return
            if isinstance(data_ptr, (bytes, bytearray, memoryview)):
                chunk = bytes(data_ptr[:length])
            else:
                chunk = ctypes.string_at(data_ptr, length)
            try:
                _write_all(1, chunk)
            except (BrokenPipeError, OSError):
                stop_event.set()

        def rfcommChannelClosed_(self, _channel):
            stop_event.set()

    mac, parsed_ch = parse_macos_bt_target(address)
    target_addr = to_iobluetooth_addr(mac or address)
    dev = dev_cls.deviceWithAddressString_(target_addr)
    if dev is None:
        sys.stderr.write(f"ERROR:Paired Bluetooth device not found: {address}\n")
        sys.stderr.flush()
        return 2

    ch_id = channel_id if channel_id > 0 else (parsed_ch or resolve_rfcomm_channel(dev))
    delegate = RFCOMMDelegate.alloc().init()

    ret, ch = dev.openRFCOMMChannelSync_withChannelID_delegate_(None, int(ch_id), delegate)
    if ret != 0 or ch is None or not ch.isOpen():
        if dev.isConnected():
            dev.closeConnection()
            for _ in range(12):
                NSRunLoop.currentRunLoop().runUntilDate_(
                    NSDate.dateWithTimeIntervalSinceNow_(0.05)
                )
        ret, ch = dev.openRFCOMMChannelSync_withChannelID_delegate_(
            None, int(ch_id), delegate
        )

    if ret != 0 or ch is None or not ch.isOpen():
        sys.stderr.write(
            f"ERROR:Failed to open RFCOMM channel {ch_id} to {address} (status={ret})\n"
        )
        sys.stderr.flush()
        try:
            if ch is not None:
                ch.closeChannel()
            if dev.isConnected():
                dev.closeConnection()
        except Exception:
            pass
        return 3

    sys.stderr.write("READY\n")
    sys.stderr.flush()

    def _stdin_reader() -> None:
        try:
            while not stop_event.is_set():
                chunk = os.read(0, 64)
                if not chunk:
                    break
                tx_queue.put(chunk)
        except OSError:
            pass
        finally:
            stop_event.set()

    reader_thread = threading.Thread(
        target=_stdin_reader, name="bt-bridge-stdin", daemon=True
    )
    reader_thread.start()

    run_loop = NSRunLoop.currentRunLoop()
    try:
        while not stop_event.is_set():
            while True:
                try:
                    payload = tx_queue.get_nowait()
                except Empty:
                    break
                wret = ch.writeSync_length_(payload, len(payload))
                if wret != 0:
                    stop_event.set()
                    break
            if stop_event.is_set():
                break
            run_loop.runUntilDate_(NSDate.dateWithTimeIntervalSinceNow_(0.005))
    finally:
        try:
            if ch.isOpen():
                ch.writeSync_length_(b"R", 1)
                run_loop.runUntilDate_(NSDate.dateWithTimeIntervalSinceNow_(0.15))
                ch.closeChannel()
                run_loop.runUntilDate_(NSDate.dateWithTimeIntervalSinceNow_(0.2))
        except Exception:
            pass
        try:
            if dev.isConnected():
                dev.closeConnection()
                for _ in range(16):
                    run_loop.runUntilDate_(NSDate.dateWithTimeIntervalSinceNow_(0.05))
                    if not dev.isConnected():
                        break
        except Exception:
            pass
    return 0


def main(argv: Optional[list[str]] = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if not args:
        sys.stderr.write("ERROR:Missing Bluetooth address argument\n")
        sys.stderr.flush()
        return 1
    address = args[0]
    channel_id = int(args[1]) if len(args) >= 2 and args[1].isdigit() else 0
    return run_bridge(address, channel_id)


if __name__ == "__main__":
    raise SystemExit(main())
