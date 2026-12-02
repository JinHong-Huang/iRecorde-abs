from __future__ import annotations

import importlib
import importlib.util
import sys
from pathlib import Path
from queue import Queue
from types import ModuleType, SimpleNamespace

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
SRC_DIR = REPO_ROOT / "src"
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

# Allow running unit tests in minimal environments without optional `eConEXG[lsl]`.
if importlib.util.find_spec("pylsl") is None and "pylsl" not in sys.modules:
    _pylsl_stub = ModuleType("pylsl")
    _pylsl_stub.resolve_streams = lambda *a, **kw: []
    _pylsl_stub.StreamInlet = object
    _pylsl_stub.StreamInfo = object
    _pylsl_stub.StreamOutlet = object
    _pylsl_stub.cf_double64 = 0
    sys.modules["pylsl"] = _pylsl_stub

from eConEXG.iRecorder.physical_interface import get_interface, get_sock  # noqa: E402
from eConEXG.iRecorder.physical_interface.bt_linux import (  # noqa: E402
    btLinux,
    matches_irecorder_bt_name,
    parse_bluetoothctl_devices,
    parse_mac_and_channel,
    parse_sdptool_rfcomm_channel,
)
from eConEXG.iRecorder.physical_interface.bt_macos import (  # noqa: E402
    btMacOS,
    filter_macos_bt_ports,
)
from eConEXG.iRecorder.physical_interface.device_socket import (  # noqa: E402
    bluetooth_serial_socket,
    bluetooth_socket,
)
from web_app.backend.adapters.irecorder import IRecorderAdapter  # noqa: E402


def test_bt_linux_parsing_and_connect(monkeypatch: pytest.MonkeyPatch) -> None:
    sample_devices = """
    Device 11:22:33:44:55:66 Keyboard
    Device AA:BB:CC:DD:EE:01 iRecorder8-A101
    Device AA:BB:CC:DD:EE:02 iRecorder-B202
    """
    parsed = parse_bluetoothctl_devices(sample_devices)
    assert parsed == [
        ("11:22:33:44:55:66", "Keyboard"),
        ("AA:BB:CC:DD:EE:01", "iRecorder8-A101"),
        ("AA:BB:CC:DD:EE:02", "iRecorder-B202"),
    ]
    assert matches_irecorder_bt_name("W8", "iRecorder8-A101") is True
    assert matches_irecorder_bt_name("W8", "iRecorder-B202") is False
    assert matches_irecorder_bt_name("W16", "iRecorder-B202") is True

    sdp_output = """
    Service Name: Serial Port
    Service Class ID List:
      "Serial Port" (0x1101)
    Protocol Descriptor List:
      "L2CAP" (0x0100)
      "RFCOMM" (0x0003)
        Channel: 4
    """
    assert parse_sdptool_rfcomm_channel(sdp_output) == 4
    assert parse_sdptool_rfcomm_channel("no channel here") is None

    assert parse_mac_and_channel("aa-bb-cc-dd-ee-01") == ("AA:BB:CC:DD:EE:01", None)
    assert parse_mac_and_channel("aa:bb:cc:dd:ee:01:3") == ("AA:BB:CC:DD:EE:01", 3)

    monkeypatch.setattr("shutil.which", lambda name: f"/usr/bin/{name}" if name == "sdptool" else None)
    monkeypatch.setattr(
        "subprocess.run",
        lambda *args, **kwargs: SimpleNamespace(stdout=sdp_output, returncode=0),
    )

    bt_lin = btLinux("W8", Queue())
    assert bt_lin.connect("AA:BB:CC:DD:EE:01") == ("AA:BB:CC:DD:EE:01", 4)
    assert bt_lin.connect("AA:BB:CC:DD:EE:01:2") == ("AA:BB:CC:DD:EE:01", 2)
    assert bt_lin.connect("/dev/rfcomm0") == "/dev/rfcomm0"

    # Fallback channel 1 when sdptool unavailable
    monkeypatch.setattr("shutil.which", lambda _name: None)
    assert bt_lin.connect("AA:BB:CC:DD:EE:01") == ("AA:BB:CC:DD:EE:01", 1)


def test_bt_macos_port_filtering_and_connect(tmp_path: Path) -> None:
    ports = [
        ("/dev/cu.Bluetooth-Incoming-Port", "Incoming"),
        ("/dev/cu.debug-console", "Debug"),
        ("/dev/tty.iRecorder8-1234", "TTY"),
        ("/dev/cu.iRecorder8-1234", "SPP"),
        ("/dev/cu.iRecorder-5678", "SPP"),
    ]
    w8 = filter_macos_bt_ports(ports, "W8")
    assert w8 == [("iRecorder8-1234", "/dev/cu.iRecorder8-1234")]

    w16 = filter_macos_bt_ports(ports, "W16")
    assert w16 == [("iRecorder-5678", "/dev/cu.iRecorder-5678")]

    bt_mac = btMacOS("W8", Queue())
    fake_port = tmp_path / "cu.fake"
    fake_port.write_text("", encoding="utf-8")
    # Direct /dev/ path check
    with pytest.raises(Exception, match="Bluetooth SPP serial port"):
        bt_mac.connect("/dev/cu.nonexistent-irecorder")


class _FakeSerial:
    def __init__(self, port: str, baudrate: int = 115200, timeout: float = 5) -> None:
        self.port = port
        self.baudrate = baudrate
        self.timeout = timeout
        self.tx = bytearray()
        self.rx = bytearray()
        self.closed = False

    def write(self, data: bytes) -> int:
        self.tx.extend(data)
        return len(data)

    def flush(self) -> None:
        pass

    def read(self, size: int = 1) -> bytes:
        chunk = bytes(self.rx[:size])
        del self.rx[:size]
        return chunk

    def close(self) -> None:
        self.closed = True


def test_bluetooth_serial_socket_protocol(monkeypatch: pytest.MonkeyPatch) -> None:
    device_socket_mod = importlib.import_module(
        "eConEXG.iRecorder.physical_interface.device_socket"
    )
    monkeypatch.setattr(device_socket_mod.time, "sleep", lambda _s: None)

    instances: list[_FakeSerial] = []

    def _make_serial(port: str, baudrate: int = 115200, timeout: float = 5) -> _FakeSerial:
        inst = _FakeSerial(port, baudrate=baudrate, timeout=timeout)
        instances.append(inst)
        return inst

    monkeypatch.setattr("serial.Serial", _make_serial)

    sock = bluetooth_serial_socket({"sock": "/dev/cu.iRecorder8-1234", "_length": 10})
    ser = instances[0]
    assert ser.port == "/dev/cu.iRecorder8-1234"

    sock.start_data()
    sock.start_impe()
    sock.stop_recv()
    assert bytes(ser.tx) == b"WZR"

    ser.rx.extend(bytes([87]))
    assert sock.send_heartbeat() == 87
    assert bytes(ser.tx) == b"WZRB"

    ser.rx.extend(b"\x01\x02\x03\x04")
    assert sock.recv_socket(4) == b"\x01\x02\x03\x04"

    sock.close_socket()
    assert bytes(ser.tx) == b"WZRBR"
    assert ser.closed is True

    # Also verify bluetooth_socket delegates string paths (e.g., Linux /dev/rfcomm0)
    sock2 = bluetooth_socket({"sock": "/dev/rfcomm0", "_length": 10})
    sock2.start_data()
    assert bytes(instances[1].tx) == b"W"
    sock2.close_socket()
    assert instances[1].closed is True


def test_irecorder_w8_w16_unlocked_on_host() -> None:
    cap = IRecorderAdapter.capabilities()
    assert cap.windows_only_subtypes == []
    assert "W8" in cap.subtypes and "W16" in cap.subtypes

    iface = get_interface("W8", Queue())
    assert iface is not None
    sock_cls = get_sock("W16")
    assert sock_cls is not None
