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
from eConEXG.iRecorder.physical_interface.bt_macos_bridge import (  # noqa: E402
    extract_mac_from_port_name,
    parse_macos_bt_target,
    parse_system_profiler_bluetooth,
    to_iobluetooth_addr,
)
from eConEXG.iRecorder.physical_interface.device_socket import (  # noqa: E402
    _LINUX_AF_BLUETOOTH,
    _LINUX_BTPROTO_RFCOMM,
    _LinuxSockAddrRC,
    _pack_linux_sockaddr_rc,
    bluetooth_linux_ctypes_rfcomm_socket,
    bluetooth_macos_rfcomm_socket,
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

    @property
    def in_waiting(self) -> int:
        return len(self.rx)

    def reset_input_buffer(self) -> None:
        self.rx.clear()

    def reset_output_buffer(self) -> None:
        pass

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
    # Initial IDLE reset on open
    assert bytes(ser.tx) == b"R"

    sock.start_data()
    sock.start_impe()
    sock.stop_recv()
    assert bytes(ser.tx) == b"RWZR"

    # Simulate stale bytes before heartbeat, plus 1 empty read followed by valid battery byte on retry
    ser.rx.extend(b"\x99\x88")
    read_calls = 0
    orig_read = ser.read

    def _flaky_read(size: int = 1) -> bytes:
        nonlocal read_calls
        if size == 1 and ser.tx.endswith(b"B"):
            read_calls += 1
            if read_calls == 1:
                return b""
            return bytes([87])
        return orig_read(size)

    ser.read = _flaky_read  # type: ignore[method-assign]
    assert sock.send_heartbeat() == 87
    assert read_calls == 2
    assert bytes(ser.tx) == b"RWZRBRB"

    ser.read = orig_read  # type: ignore[method-assign]
    ser.rx.extend(b"\x01\x02\x03\x04")
    assert sock.recv_socket(4) == b"\x01\x02\x03\x04"

    sock.close_socket()
    assert bytes(ser.tx) == b"RWZRBRBR"
    assert ser.closed is True

    # Also verify bluetooth_socket delegates string paths (e.g., Linux /dev/rfcomm0)
    sock2 = bluetooth_socket({"sock": "/dev/rfcomm0", "_length": 10})
    sock2.start_data()
    assert bytes(instances[1].tx) == b"RW"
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


def test_irecorder_find_devs_returns_discovered_devices(monkeypatch: pytest.MonkeyPatch) -> None:
    from threading import Thread
    from eConEXG import iRecorder

    class _FakeInterface(Thread):
        def __init__(self, _dev_type: str, q: Queue) -> None:
            super().__init__(daemon=True)
            self._q = q
            self.interface = "FakeBT"

        def run(self) -> None:
            self._q.put(["iRecorder8-Test", "/dev/cu.iRecorder8-Test", "/dev/cu.iRecorder8-Test"])

        def stop(self) -> None:
            pass

    device_mod = importlib.import_module("eConEXG.iRecorder.device")
    monkeypatch.setattr(
        device_mod,
        "get_interface",
        lambda dev_type, q: _FakeInterface(dev_type, q),
    )
    rec = iRecorder("W8")
    try:
        devs = rec.find_devs(duration=0.2)
        assert devs == ["/dev/cu.iRecorder8-Test"]
    finally:
        rec.close_dev()


def test_irecorder_connect_closes_socket_on_heartbeat_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    from eConEXG import iRecorder

    closed = False

    class _FakeIface:
        interface = "FakeBT"

        def is_alive(self) -> bool:
            return False

        def connect(self, addr: str) -> str:
            return addr

    class _FakeSock:
        def __init__(self, _args: dict) -> None:
            pass

        def send_heartbeat(self) -> int:
            raise RuntimeError("Device not ready, please retry.")

        def close_socket(self) -> None:
            nonlocal closed
            closed = True

    device_mod = importlib.import_module("eConEXG.iRecorder.device")
    monkeypatch.setattr(device_mod, "get_interface", lambda _dt, _q: _FakeIface())
    monkeypatch.setattr(device_mod, "get_sock", lambda _dt: _FakeSock)

    rec = iRecorder("W8")
    with pytest.raises(RuntimeError, match="Device not ready"):
        rec.connect_device("/dev/cu.iRecorder8-Test")
    assert closed is True
    assert rec.dev is None


def test_bt_macos_iobluetooth_helpers_and_connect(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    assert parse_macos_bt_target("cc-78-ab-2c-6b-06") == ("CC:78:AB:2C:6B:06", None)
    assert parse_macos_bt_target("CC:78:AB:2C:6B:06:5") == ("CC:78:AB:2C:6B:06", 5)
    assert parse_macos_bt_target("cc78ab2c6b06") == ("CC:78:AB:2C:6B:06", None)
    assert parse_macos_bt_target("/dev/cu.iRecorder8-cc78ab2c6b06") == (None, None)
    assert to_iobluetooth_addr("CC:78:AB:2C:6B:06") == "cc-78-ab-2c-6b-06"
    assert (
        extract_mac_from_port_name("/dev/cu.iRecorder8-cc78ab2c6b06")
        == "CC:78:AB:2C:6B:06"
    )

    sample_sp = """
    {
      "SPBluetoothDataType": [
        {
          "device_connected": [
            {"Magic Keyboard": {"device_address": "11:22:33:44:55:66"}}
          ],
          "device_not_connected": [
            {"iRecorder8-cc78ab2c6b06": {"device_address": "CC:78:AB:2C:6B:06"}},
            {"iRecorder-112233445577": {"device_address": "11:22:33:44:55:77"}}
          ]
        }
      ]
    }
    """
    parsed = parse_system_profiler_bluetooth(sample_sp)
    assert parsed == [
        ("Magic Keyboard", "11:22:33:44:55:66", None),
        ("iRecorder8-cc78ab2c6b06", "CC:78:AB:2C:6B:06", None),
        ("iRecorder-112233445577", "11:22:33:44:55:77", None),
    ]

    bt_macos_mod = importlib.import_module("eConEXG.iRecorder.physical_interface.bt_macos")
    monkeypatch.setattr(
        bt_macos_mod,
        "list_paired_system_profiler_devices",
        lambda: parsed,
    )
    monkeypatch.setattr(bt_macos_mod.btMacOS, "_scan_ports", lambda self: [])

    q: Queue = Queue()
    bt_mac = btMacOS("W8", q)
    devs = bt_mac._scan_devices()
    assert devs == [("iRecorder8-cc78ab2c6b06", "CC:78:AB:2C:6B:06", "CC:78:AB:2C:6B:06", 0)]
    assert bt_mac.connect("CC:78:AB:2C:6B:06") == ("CC:78:AB:2C:6B:06", 0)
    assert bt_mac.connect("CC:78:AB:2C:6B:06:5") == ("CC:78:AB:2C:6B:06", 5)
    assert bt_mac.connect("iRecorder8-cc78ab2c6b06") == ("CC:78:AB:2C:6B:06", 0)
    assert bt_mac.connect("cc-78-ab-2c-6b-06") == ("CC:78:AB:2C:6B:06", 0)

    # /dev/cu.* path matching a paired MAC auto-upgrades to IOBluetooth (mac, channel)
    fake_cu = tmp_path / "cu.iRecorder8-cc78ab2c6b06"
    fake_cu.write_text("", encoding="utf-8")
    orig_exists = bt_macos_mod.os.path.exists
    monkeypatch.setattr(
        bt_macos_mod.os.path,
        "exists",
        lambda p: True if p == "/dev/cu.iRecorder8-cc78ab2c6b06" else orig_exists(p),
    )
    assert bt_mac.connect("/dev/cu.iRecorder8-cc78ab2c6b06") == ("CC:78:AB:2C:6B:06", 0)


def test_bluetooth_macos_rfcomm_socket_subprocess(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bridge_script = (
        "import os, sys\n"
        "sys.stderr.write('READY\\n')\n"
        "sys.stderr.flush()\n"
        "while True:\n"
        "    b = os.read(0, 1)\n"
        "    if not b:\n"
        "        break\n"
        "    if b == b'B':\n"
        "        os.write(1, b'd')\n"
        "    elif b == b'W':\n"
        "        os.write(1, b'\\xbb\\xaa\\x01\\x02')\n"
    )
    monkeypatch.setattr(
        bluetooth_macos_rfcomm_socket,
        "_build_bridge_command",
        staticmethod(lambda _addr, _ch: [sys.executable, "-c", bridge_script]),
    )

    sock = bluetooth_macos_rfcomm_socket(
        {"sock": ("CC:78:AB:2C:6B:06", 5), "_length": 4}
    )
    try:
        assert sock.send_heartbeat() == 100
        sock.start_data()
        data = sock.recv_socket(4, timeout=2.0)
        assert data == b"\xbb\xaa\x01\x02"
        sock.stop_recv()
    finally:
        sock.close_socket()
        # Verify close_socket is idempotent
        sock.close_socket()


def test_bluetooth_macos_rfcomm_socket_sigabrt_message(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    abort_script = "import os, signal; os.kill(os.getpid(), signal.SIGABRT)"
    monkeypatch.setattr(
        bluetooth_macos_rfcomm_socket,
        "_build_bridge_command",
        staticmethod(lambda _addr, _ch: [sys.executable, "-c", abort_script]),
    )
    with pytest.raises(RuntimeError, match="NSBluetoothAlwaysUsageDescription"):
        bluetooth_macos_rfcomm_socket(
            {"sock": ("CC:78:AB:2C:6B:06", 0), "_length": 4}
        )


def test_pack_linux_sockaddr_rc_layout_and_validation() -> None:
    import ctypes

    sa = _pack_linux_sockaddr_rc("aa-bb-cc-dd-ee-01", 4)
    assert sa.rc_family == _LINUX_AF_BLUETOOTH
    assert bytes(sa.rc_bdaddr) == bytes([0x01, 0xEE, 0xDD, 0xCC, 0xBB, 0xAA])
    assert sa.rc_channel == 4
    assert ctypes.sizeof(sa) == 10

    with pytest.raises(ValueError, match="MAC"):
        _pack_linux_sockaddr_rc("AA:BB:CC", 1)
    with pytest.raises(ValueError, match="MAC"):
        _pack_linux_sockaddr_rc("ZZ:BB:CC:DD:EE:FF", 1)
    with pytest.raises(ValueError, match="channel"):
        _pack_linux_sockaddr_rc("AA:BB:CC:DD:EE:FF", 0)
    with pytest.raises(ValueError, match="channel"):
        _pack_linux_sockaddr_rc("AA:BB:CC:DD:EE:FF", 31)


def test_bluetooth_linux_ctypes_rfcomm_socket_io_and_einprogress(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import ctypes
    import errno
    import os
    import socket

    device_socket_mod = importlib.import_module(
        "eConEXG.iRecorder.physical_interface.device_socket"
    )
    monkeypatch.setattr(device_socket_mod.time, "sleep", lambda _s: None)

    client_sock, peer_sock = socket.socketpair()
    client_fd = client_sock.detach()
    recorded: dict[str, object] = {"shutdown": []}

    class _FakeLibc:
        def socket(self, family: int, sock_type: int, proto: int) -> int:
            recorded["socket"] = (family, sock_type, proto)
            return client_fd

        def connect(self, fd: int, addr_ptr, addr_len: int) -> int:
            sa = ctypes.cast(addr_ptr, ctypes.POINTER(_LinuxSockAddrRC)).contents
            recorded["connect"] = (
                fd,
                sa.rc_family,
                bytes(sa.rc_bdaddr),
                sa.rc_channel,
                addr_len,
            )
            ctypes.set_errno(errno.EINPROGRESS)
            return -1

        def getsockopt(self, fd: int, level: int, optname: int, optval_ptr, _optlen_ptr) -> int:
            recorded["getsockopt"] = (fd, level, optname)
            ctypes.cast(optval_ptr, ctypes.POINTER(ctypes.c_int)).contents.value = 0
            return 0

        def shutdown(self, fd: int, how: int) -> int:
            recorded["shutdown"].append((fd, how))  # type: ignore[union-attr]
            return 0

    try:
        bt_sock = bluetooth_linux_ctypes_rfcomm_socket(
            {"sock": ("AA:BB:CC:DD:EE:01", 4), "_length": 4},
            libc=_FakeLibc(),
            connect_timeout=2.0,
            io_timeout=2.0,
        )
        assert recorded["socket"] == (
            _LINUX_AF_BLUETOOTH,
            socket.SOCK_STREAM,
            _LINUX_BTPROTO_RFCOMM,
        )
        assert recorded["connect"] == (
            client_fd,
            _LINUX_AF_BLUETOOTH,
            bytes([0x01, 0xEE, 0xDD, 0xCC, 0xBB, 0xAA]),
            4,
            10,
        )
        assert recorded["getsockopt"] == (client_fd, socket.SOL_SOCKET, socket.SO_ERROR)

        peer_sock.sendall(bytes([92]))
        assert bt_sock.send_heartbeat() == 92
        assert peer_sock.recv(1) == b"B"

        bt_sock.start_data()
        bt_sock.start_impe()
        bt_sock.stop_recv()
        assert peer_sock.recv(3) == b"WZR"

        peer_sock.sendall(b"\xbb\xaa\x01\x02")
        assert bt_sock.recv_socket(4) == b"\xbb\xaa\x01\x02"

        bt_sock.close_socket()
        # Idempotent close
        bt_sock.close_socket()
        assert len(recorded["shutdown"]) == 1  # type: ignore[arg-type]
        with pytest.raises(OSError):
            os.fstat(client_fd)
    finally:
        peer_sock.close()


def test_bluetooth_linux_ctypes_rfcomm_connect_error_closes_fd(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import ctypes
    import errno
    import os
    import socket

    device_socket_mod = importlib.import_module(
        "eConEXG.iRecorder.physical_interface.device_socket"
    )
    monkeypatch.setattr(device_socket_mod.time, "sleep", lambda _s: None)

    client_sock, peer_sock = socket.socketpair()
    client_fd = client_sock.detach()

    class _FailConnectLibc:
        def socket(self, _family: int, _sock_type: int, _proto: int) -> int:
            return client_fd

        def connect(self, _fd: int, _addr_ptr, _addr_len: int) -> int:
            ctypes.set_errno(errno.EINPROGRESS)
            return -1

        def getsockopt(self, _fd: int, _level: int, _optname: int, optval_ptr, _optlen_ptr) -> int:
            ctypes.cast(optval_ptr, ctypes.POINTER(ctypes.c_int)).contents.value = (
                errno.EHOSTDOWN
            )
            return 0

    try:
        with pytest.raises(OSError) as exc_info:
            bluetooth_linux_ctypes_rfcomm_socket(
                {"sock": ("AA:BB:CC:DD:EE:01", 1), "_length": 4},
                libc=_FailConnectLibc(),
                connect_timeout=2.0,
            )
        assert exc_info.value.errno == errno.EHOSTDOWN
        # Ensure failed connect closed the fd instead of leaking it
        with pytest.raises(OSError):
            os.fstat(client_fd)
    finally:
        peer_sock.close()


def test_bluetooth_socket_falls_back_to_linux_ctypes_when_af_bluetooth_missing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import socket

    device_socket_mod = importlib.import_module(
        "eConEXG.iRecorder.physical_interface.device_socket"
    )
    monkeypatch.setattr(device_socket_mod.platform, "system", lambda: "Linux")
    monkeypatch.delattr(socket, "AF_BLUETOOTH", raising=False)
    monkeypatch.delattr(socket, "BTPROTO_RFCOMM", raising=False)

    created: list[dict] = []

    class _FakeCtypesSock:
        def __init__(self, sock_args: dict) -> None:
            created.append(sock_args)
            self.closed = False

        def send_heartbeat(self) -> int:
            return 77

        def start_data(self) -> None:
            pass

        def close_socket(self) -> None:
            self.closed = True

    monkeypatch.setattr(
        device_socket_mod,
        "bluetooth_linux_ctypes_rfcomm_socket",
        _FakeCtypesSock,
    )

    sock = bluetooth_socket({"sock": ("AA:BB:CC:DD:EE:01", 1), "_length": 10})
    assert created == [{"sock": ("AA:BB:CC:DD:EE:01", 1), "_length": 10}]
    assert sock.send_heartbeat() == 77
    sock.close_socket()


def test_bluetooth_socket_uses_native_af_bluetooth_when_available(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import socket

    device_socket_mod = importlib.import_module(
        "eConEXG.iRecorder.physical_interface.device_socket"
    )
    monkeypatch.setattr(device_socket_mod.platform, "system", lambda: "Linux")
    monkeypatch.setattr(device_socket_mod.time, "sleep", lambda _s: None)
    monkeypatch.setattr(socket, "AF_BLUETOOTH", 31, raising=False)
    monkeypatch.setattr(socket, "BTPROTO_RFCOMM", 3, raising=False)

    calls: list[tuple] = []

    class _FakeNativeSock:
        def __init__(self, family: int, sock_type: int, proto: int) -> None:
            calls.append(("init", family, sock_type, proto))
            self.closed = False

        def connect(self, addr: tuple[str, int]) -> None:
            calls.append(("connect", addr))

        def settimeout(self, t: float) -> None:
            calls.append(("settimeout", t))

        def send(self, data: bytes) -> int:
            calls.append(("send", data))
            return len(data)

        def recv(self, size: int) -> bytes:
            calls.append(("recv", size))
            return bytes([88])

        def shutdown(self, how: int) -> None:
            calls.append(("shutdown", how))
            raise OSError(107, "Transport endpoint is not connected")

        def close(self) -> None:
            self.closed = True
            calls.append(("close",))

    monkeypatch.setattr(socket, "socket", _FakeNativeSock)

    sock = bluetooth_socket({"sock": ("AA:BB:CC:DD:EE:01", 2), "_length": 10})
    assert sock.send_heartbeat() == 88
    sock.close_socket()
    # Second close should be a no-op
    sock.close_socket()

    assert calls[0] == ("init", 31, socket.SOCK_STREAM, 3)
    assert ("connect", ("AA:BB:CC:DD:EE:01", 2)) in calls
    assert ("send", b"B") in calls
    assert calls.count(("close",)) == 1
