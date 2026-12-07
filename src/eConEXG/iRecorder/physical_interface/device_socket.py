from __future__ import annotations
import ctypes
import errno
import os
import platform
import select
import signal
import subprocess
import sys
import time
from pathlib import Path
from typing import Optional

_LINUX_AF_BLUETOOTH = 31
_LINUX_BTPROTO_RFCOMM = 3
_linux_libc_cache: Optional[ctypes.CDLL] = None


class _LinuxSockAddrRC(ctypes.Structure):
    """Linux BlueZ `struct sockaddr_rc` layout (`<bluetooth/rfcomm.h>`)."""

    _fields_ = [
        ("rc_family", ctypes.c_ushort),
        ("rc_bdaddr", ctypes.c_ubyte * 6),
        ("rc_channel", ctypes.c_ubyte),
    ]


def _pack_linux_sockaddr_rc(mac: str, channel: int) -> _LinuxSockAddrRC:
    """Pack a MAC address and RFCOMM channel into Linux `struct sockaddr_rc`."""
    cleaned = mac.strip().replace("-", ":").upper()
    parts = cleaned.split(":")
    if len(parts) != 6:
        raise ValueError(f"Invalid Bluetooth MAC address: {mac!r}")
    try:
        octets = [int(part, 16) for part in parts]
    except ValueError as exc:
        raise ValueError(f"Invalid Bluetooth MAC address: {mac!r}") from exc
    if any(not (0 <= b <= 255) for b in octets):
        raise ValueError(f"Invalid Bluetooth MAC address: {mac!r}")
    ch = int(channel)
    if not (1 <= ch <= 30):
        raise ValueError(f"Invalid RFCOMM channel {channel!r}; expected 1..30.")

    addr = _LinuxSockAddrRC()
    addr.rc_family = _LINUX_AF_BLUETOOTH
    # BlueZ bdaddr_t stores octets in reversed byte order (same as str2ba / CPython setbdaddr)
    addr.rc_bdaddr = (ctypes.c_ubyte * 6)(*reversed(octets))
    addr.rc_channel = ch
    return addr


def _load_linux_libc() -> ctypes.CDLL:
    global _linux_libc_cache
    if _linux_libc_cache is not None:
        return _linux_libc_cache
    libc = ctypes.CDLL(None, use_errno=True)
    libc.socket.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_int]
    libc.socket.restype = ctypes.c_int
    libc.connect.argtypes = [ctypes.c_int, ctypes.c_void_p, ctypes.c_uint32]
    libc.connect.restype = ctypes.c_int
    libc.shutdown.argtypes = [ctypes.c_int, ctypes.c_int]
    libc.shutdown.restype = ctypes.c_int
    libc.getsockopt.argtypes = [
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_void_p,
        ctypes.POINTER(ctypes.c_uint32),
    ]
    libc.getsockopt.restype = ctypes.c_int
    _linux_libc_cache = libc
    return libc


class wifi_socket:
    def __init__(self, sock_args, retry_timeout=5) -> None:
        from socket import socket, AF_INET, SOCK_STREAM

        self.__sock_args = sock_args
        self.length = sock_args["_length"] * 10
        self.__socket = socket(AF_INET, SOCK_STREAM)
        self.__socket.settimeout(retry_timeout)
        self.__socket.connect(self.__sock_args["sock"])
        time.sleep(0.1)
        self.__socket.settimeout(5)

    def close_socket(self):
        try:
            self.__socket.shutdown(2)
        finally:
            self.__socket.close()
            self.__socket = None

    def start_impe(self):
        self.__socket.send(b"Z")

    def start_data(self):
        self.__socket.send(b"W")

    def recv_socket(self, buffersize: Optional[int] = None):
        if buffersize is None:
            buffersize = self.length
        return self.__socket.recv(buffersize)

    def stop_recv(self):
        self.__socket.send(b"R")

    def send_heartbeat(self):
        self.__socket.send(b"B")
        bettery = int.from_bytes(self.recv_socket(1), byteorder="big")
        return bettery

    def set_fs(self, fs):
        pass


class bluetooth_serial_socket:
    """Serial SPP transport (macOS /dev/cu.* and Linux /dev/rfcomm*) using wireless single-byte protocol."""

    def __init__(self, sock_args) -> None:
        from serial import Serial

        self.delay = 0.2
        self.__sock_args = sock_args
        self.length = sock_args["_length"] * 10
        self.__socket = Serial(self.__sock_args["sock"], baudrate=115200, timeout=2.0)
        # Allow Bluetooth SPP link to settle, reset device to IDLE, and flush stale bytes
        time.sleep(0.25)
        try:
            self.__socket.write(b"R")
            self.__socket.flush()
            time.sleep(0.15)
        except Exception:
            pass
        self._drain_input()

    def _drain_input(self) -> None:
        if self.__socket is None:
            return
        try:
            if hasattr(self.__socket, "reset_input_buffer"):
                self.__socket.reset_input_buffer()
        except Exception:
            pass
        try:
            waiting = getattr(self.__socket, "in_waiting", 0)
            if waiting:
                self.__socket.read(waiting)
        except Exception:
            pass

    def close_socket(self):
        if self.__socket is None:
            return
        try:
            self.__socket.write(b"R")
            self.__socket.flush()
            time.sleep(0.15)
            if hasattr(self.__socket, "reset_input_buffer"):
                self.__socket.reset_input_buffer()
            if hasattr(self.__socket, "reset_output_buffer"):
                self.__socket.reset_output_buffer()
        except Exception:
            pass
        try:
            self.__socket.close()
        finally:
            self.__socket = None
            time.sleep(0.5)

    def start_impe(self):
        self.__socket.write(b"Z")
        self.__socket.flush()
        time.sleep(self.delay)

    def start_data(self):
        self.__socket.write(b"W")
        self.__socket.flush()
        time.sleep(self.delay)

    def recv_socket(self, buffersize: Optional[int] = None):
        if buffersize is None:
            buffersize = self.length
        return self.__socket.read(buffersize)

    def stop_recv(self):
        self.__socket.write(b"R")
        self.__socket.flush()
        time.sleep(self.delay)

    def send_heartbeat(self):
        for attempt in range(3):
            self._drain_input()
            self.__socket.write(b"B")
            self.__socket.flush()
            time.sleep(0.15)
            raw = self.__socket.read(1)
            if raw:
                return int.from_bytes(raw, byteorder="big")
            if attempt < 2:
                try:
                    self.__socket.write(b"R")
                    self.__socket.flush()
                except Exception:
                    pass
                time.sleep(0.35)
                self._drain_input()
        raise Exception("Device not ready, please retry.")

    def set_fs(self, fs):
        pass


class bluetooth_macos_rfcomm_socket:
    """macOS IOBluetooth RFCOMM transport via dedicated child subprocess bridge."""

    def __init__(self, sock_args) -> None:
        self.delay = 0.2
        self.__sock_args = sock_args
        self.length = sock_args["_length"] * 10
        self.__proc: Optional[subprocess.Popen[bytes]] = None
        self.__rx_buf = bytearray()

        sock_target = sock_args["sock"]
        if isinstance(sock_target, (tuple, list)):
            addr = str(sock_target[0])
            channel_id = int(sock_target[1]) if len(sock_target) > 1 and sock_target[1] else 0
        else:
            addr = str(sock_target)
            channel_id = 0

        cmd = self._build_bridge_command(addr, channel_id)
        env = self._build_bridge_env()
        self.__proc = subprocess.Popen(
            cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            bufsize=0,
            env=env,
        )

        try:
            self._wait_until_ready(timeout=12.0)
            if self.__proc.stdout is not None:
                os.set_blocking(self.__proc.stdout.fileno(), False)
            time.sleep(0.15)
            self._write_cmd(b"R")
            time.sleep(0.15)
            self._drain_input()
        except Exception:
            self.close_socket()
            raise

    @staticmethod
    def _build_bridge_command(addr: str, channel_id: int) -> list[str]:
        if getattr(sys, "frozen", False):
            return [sys.executable, "--macos-bt-bridge", addr, str(int(channel_id))]
        return [
            sys.executable,
            "-m",
            "eConEXG.iRecorder.physical_interface.bt_macos_bridge",
            addr,
            str(int(channel_id)),
        ]

    @staticmethod
    def _build_bridge_env() -> dict[str, str]:
        env = os.environ.copy()
        pkg_parent = str(Path(__file__).resolve().parents[3])
        existing = env.get("PYTHONPATH", "")
        if pkg_parent not in existing.split(os.pathsep):
            env["PYTHONPATH"] = (
                f"{pkg_parent}{os.pathsep}{existing}" if existing else pkg_parent
            )
        return env

    @staticmethod
    def _format_bridge_exit_error(
        returncode: Optional[int], stderr_msg: str
    ) -> str:
        if returncode in (-int(signal.SIGABRT), 134):
            return (
                "macOS blocked Bluetooth access (TCC SIGABRT: missing "
                "NSBluetoothAlwaysUsageDescription in the host terminal app such as "
                "Apple Terminal.app). Run from iTerm2 / VS Code / Cursor (and grant "
                "Bluetooth permission) or launch the packaged eConEXG-Web.app bundle."
            )
        return stderr_msg or (
            f"macOS Bluetooth RFCOMM bridge exited unexpectedly (code={returncode})."
        )

    def _wait_until_ready(self, timeout: float = 12.0) -> None:
        assert self.__proc is not None and self.__proc.stderr is not None
        stderr_fd = self.__proc.stderr.fileno()
        os.set_blocking(stderr_fd, False)
        buf = bytearray()
        deadline = time.monotonic() + timeout
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                msg = buf.decode("utf-8", errors="replace").strip()
                raise RuntimeError(
                    msg or "Timed out waiting for macOS Bluetooth RFCOMM connection."
                )
            ready, _, _ = select.select([stderr_fd], [], [], min(remaining, 0.25))
            if not ready:
                if self.__proc.poll() is not None:
                    msg = buf.decode("utf-8", errors="replace").strip()
                    raise RuntimeError(
                        self._format_bridge_exit_error(self.__proc.returncode, msg)
                    )
                continue
            try:
                chunk = os.read(stderr_fd, 4096)
            except BlockingIOError:
                continue
            if not chunk:
                try:
                    rc = self.__proc.wait(timeout=1.0)
                except subprocess.TimeoutExpired:
                    rc = self.__proc.poll()
                msg = buf.decode("utf-8", errors="replace").strip()
                raise RuntimeError(self._format_bridge_exit_error(rc, msg))
            buf.extend(chunk)
            while b"\n" in buf:
                line_bytes, _, rest = buf.partition(b"\n")
                buf = bytearray(rest)
                line = line_bytes.decode("utf-8", errors="replace").strip()
                if line == "READY":
                    return
                if line.startswith("ERROR:"):
                    raise RuntimeError(line[6:].strip() or "macOS Bluetooth connection failed.")

    def _write_cmd(self, data: bytes) -> None:
        if self.__proc is None or self.__proc.stdin is None:
            raise ConnectionError("Bluetooth RFCOMM bridge is not running.")
        if self.__proc.poll() is not None:
            raise ConnectionError("Bluetooth RFCOMM bridge has terminated.")
        self.__proc.stdin.write(data)
        self.__proc.stdin.flush()

    def _drain_input(self) -> None:
        self.__rx_buf.clear()
        if self.__proc is None or self.__proc.stdout is None:
            return
        stdout_fd = self.__proc.stdout.fileno()
        while True:
            ready, _, _ = select.select([stdout_fd], [], [], 0.0)
            if not ready:
                break
            try:
                chunk = os.read(stdout_fd, 4096)
            except BlockingIOError:
                break
            if not chunk:
                break

    def close_socket(self) -> None:
        proc = self.__proc
        self.__proc = None
        if proc is None:
            return
        try:
            if proc.stdin is not None and not proc.stdin.closed:
                try:
                    if proc.poll() is None:
                        proc.stdin.write(b"R")
                        proc.stdin.flush()
                except Exception:
                    pass
                try:
                    proc.stdin.close()
                except Exception:
                    pass
            try:
                proc.wait(timeout=4.0)
            except subprocess.TimeoutExpired:
                proc.terminate()
                try:
                    proc.wait(timeout=1.5)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=1.0)
        finally:
            for stream in (proc.stdout, proc.stderr):
                if stream is not None:
                    try:
                        stream.close()
                    except Exception:
                        pass
            self.__rx_buf.clear()

    def start_impe(self) -> None:
        self._drain_input()
        self._write_cmd(b"Z")
        time.sleep(self.delay)

    def start_data(self) -> None:
        self._drain_input()
        self._write_cmd(b"W")
        time.sleep(self.delay)

    def recv_socket(self, buffersize: Optional[int] = None, timeout: float = 5.0) -> bytes:
        if buffersize is None:
            buffersize = self.length
        if self.__rx_buf:
            out = bytes(self.__rx_buf[:buffersize])
            del self.__rx_buf[:buffersize]
            return out
        if self.__proc is None or self.__proc.stdout is None:
            return b""

        stdout_fd = self.__proc.stdout.fileno()
        deadline = time.monotonic() + max(timeout, 0.0)
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return b""
            ready, _, _ = select.select([stdout_fd], [], [], remaining)
            if not ready:
                return b""
            try:
                chunk = os.read(stdout_fd, max(buffersize, 1))
            except BlockingIOError:
                continue
            if not chunk:
                return b""
            return chunk

    def stop_recv(self) -> None:
        self._write_cmd(b"R")
        time.sleep(self.delay)
        self._drain_input()

    def send_heartbeat(self) -> int:
        for attempt in range(3):
            self._drain_input()
            self._write_cmd(b"B")
            raw = self.recv_socket(1, timeout=2.0)
            if raw:
                return int.from_bytes(raw[:1], byteorder="big")
            if attempt < 2:
                try:
                    self._write_cmd(b"R")
                except Exception:
                    pass
                time.sleep(0.3)
                self._drain_input()
        raise Exception("Device not ready, please retry.")

    def set_fs(self, fs) -> None:
        pass


class bluetooth_linux_ctypes_rfcomm_socket:
    """Linux AF_BLUETOOTH RFCOMM transport via libc syscalls.

    Used as a fallback when Python's stdlib `_socket` module was compiled
    without `<bluetooth/bluetooth.h>` (e.g. standalone/CI/conda Python builds).
    """

    def __init__(
        self,
        sock_args,
        *,
        connect_timeout: float = 15.0,
        io_timeout: float = 5.0,
        libc=None,
    ) -> None:
        import socket as _socket

        self.delay = 0.2
        self._io_timeout = float(io_timeout)
        self.__sock_args = sock_args
        self.length = sock_args["_length"] * 10
        self._libc = libc if libc is not None else _load_linux_libc()
        self.__fd: Optional[int] = None

        sock_target = sock_args["sock"]
        if not isinstance(sock_target, (tuple, list)) or len(sock_target) < 2:
            raise ValueError(
                f"Expected (mac, channel) tuple for Linux RFCOMM socket, got {sock_target!r}."
            )
        addr = _pack_linux_sockaddr_rc(str(sock_target[0]), int(sock_target[1]))

        ctypes.set_errno(0)
        fd = int(
            self._libc.socket(
                _LINUX_AF_BLUETOOTH,
                int(_socket.SOCK_STREAM),
                _LINUX_BTPROTO_RFCOMM,
            )
        )
        if fd < 0:
            err = ctypes.get_errno()
            raise OSError(
                err, os.strerror(err) if err else "socket(AF_BLUETOOTH) failed"
            )

        try:
            os.set_blocking(fd, False)
            ctypes.set_errno(0)
            rc = int(self._libc.connect(fd, ctypes.byref(addr), ctypes.sizeof(addr)))
            if rc != 0:
                err = ctypes.get_errno()
                if err in (errno.EINPROGRESS, errno.EINTR):
                    self._wait_connect(fd, float(connect_timeout))
                else:
                    raise OSError(
                        err,
                        os.strerror(err) if err else "Bluetooth RFCOMM connect failed",
                    )
            self.__fd = fd
        except Exception:
            try:
                os.close(fd)
            except OSError:
                pass
            raise

        time.sleep(self.delay)

    def _wait_connect(self, fd: int, timeout: float) -> None:
        import socket as _socket

        deadline = time.monotonic() + max(timeout, 0.0)
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise _socket.timeout("Bluetooth RFCOMM connect timed out.")
            try:
                _, writable, _ = select.select([], [fd], [], remaining)
            except InterruptedError:
                continue
            if not writable:
                raise _socket.timeout("Bluetooth RFCOMM connect timed out.")
            so_err = ctypes.c_int(0)
            optlen = ctypes.c_uint32(ctypes.sizeof(so_err))
            ctypes.set_errno(0)
            rc = int(
                self._libc.getsockopt(
                    fd,
                    int(_socket.SOL_SOCKET),
                    int(_socket.SO_ERROR),
                    ctypes.byref(so_err),
                    ctypes.byref(optlen),
                )
            )
            if rc != 0:
                err = ctypes.get_errno()
                raise OSError(
                    err, os.strerror(err) if err else "getsockopt(SO_ERROR) failed"
                )
            if so_err.value != 0:
                raise OSError(so_err.value, os.strerror(so_err.value))
            return

    def _send_all(self, data: bytes) -> None:
        import socket as _socket

        fd = self.__fd
        if fd is None:
            raise ConnectionError("Bluetooth RFCOMM socket is closed.")
        view = memoryview(data)
        sent = 0
        deadline = time.monotonic() + self._io_timeout
        while sent < len(view):
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise _socket.timeout("timed out")
            try:
                _, writable, _ = select.select([], [fd], [], remaining)
            except InterruptedError:
                continue
            if not writable:
                raise _socket.timeout("timed out")
            try:
                n = os.write(fd, view[sent:])
            except (BlockingIOError, InterruptedError):
                continue
            if n <= 0:
                raise ConnectionError("Bluetooth RFCOMM write failed.")
            sent += n

    def close_socket(self) -> None:
        import socket as _socket

        fd = self.__fd
        self.__fd = None
        if fd is None:
            return
        try:
            try:
                self._libc.shutdown(fd, int(getattr(_socket, "SHUT_RDWR", 2)))
            except Exception:
                pass
        finally:
            try:
                os.close(fd)
            except OSError:
                pass
        time.sleep(self.delay)

    def start_impe(self) -> None:
        self._send_all(b"Z")
        time.sleep(self.delay)

    def start_data(self) -> None:
        self._send_all(b"W")
        time.sleep(self.delay)

    def recv_socket(self, buffersize: Optional[int] = None) -> bytes:
        import socket as _socket

        if buffersize is None:
            buffersize = self.length
        fd = self.__fd
        if fd is None:
            return b""
        deadline = time.monotonic() + self._io_timeout
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise _socket.timeout("timed out")
            try:
                readable, _, _ = select.select([fd], [], [], remaining)
            except InterruptedError:
                continue
            if not readable:
                raise _socket.timeout("timed out")
            try:
                return os.read(fd, max(int(buffersize), 1))
            except (BlockingIOError, InterruptedError):
                continue

    def stop_recv(self) -> None:
        self._send_all(b"R")
        time.sleep(self.delay)

    def send_heartbeat(self) -> int:
        self._send_all(b"B")
        time.sleep(self.delay)
        raw = self.recv_socket(1)
        if not raw:
            raise ConnectionError("Device not ready or connection closed.")
        return int.from_bytes(raw, byteorder="big")

    def set_fs(self, fs) -> None:
        pass


class bluetooth_socket:
    def __init__(self, sock_args) -> None:
        self.__serial_delegate = None
        self.__socket = None
        if isinstance(sock_args.get("sock"), str):
            self.__serial_delegate = bluetooth_serial_socket(sock_args)
            return
        if platform.system() == "Darwin":
            self.__serial_delegate = bluetooth_macos_rfcomm_socket(sock_args)
            return

        import socket as _socket

        af_bt = getattr(_socket, "AF_BLUETOOTH", None)
        btproto_rfcomm = getattr(_socket, "BTPROTO_RFCOMM", None)
        if af_bt is None or btproto_rfcomm is None:
            if platform.system() == "Linux":
                self.__serial_delegate = bluetooth_linux_ctypes_rfcomm_socket(sock_args)
                return
            raise RuntimeError(
                "Current Python runtime was built without socket.AF_BLUETOOTH / BTPROTO_RFCOMM support."
            )

        self.delay = 0.2
        self.__sock_args = sock_args
        self.length = sock_args["_length"] * 10
        sock = _socket.socket(af_bt, _socket.SOCK_STREAM, btproto_rfcomm)
        try:
            sock.connect(self.__sock_args["sock"])
            sock.settimeout(5)
        except Exception:
            try:
                sock.close()
            except Exception:
                pass
            raise
        self.__socket = sock
        time.sleep(self.delay)

    def close_socket(self):
        if self.__serial_delegate is not None:
            self.__serial_delegate.close_socket()
            return
        if self.__socket is None:
            return
        try:
            try:
                self.__socket.shutdown(2)
            except OSError:
                pass
        finally:
            self.__socket.close()
            self.__socket = None
        time.sleep(self.delay)

    def start_impe(self):
        if self.__serial_delegate is not None:
            self.__serial_delegate.start_impe()
            return
        self.__socket.send(b"Z")
        time.sleep(self.delay)

    def start_data(self):
        if self.__serial_delegate is not None:
            self.__serial_delegate.start_data()
            return
        self.__socket.send(b"W")
        time.sleep(self.delay)

    def recv_socket(self, buffersize: Optional[int] = None):
        if self.__serial_delegate is not None:
            return self.__serial_delegate.recv_socket(buffersize)
        if buffersize is None:
            buffersize = self.length
        return self.__socket.recv(buffersize)

    def stop_recv(self):
        if self.__serial_delegate is not None:
            self.__serial_delegate.stop_recv()
            return
        self.__socket.send(b"R")
        time.sleep(self.delay)

    def send_heartbeat(self):
        if self.__serial_delegate is not None:
            return self.__serial_delegate.send_heartbeat()
        self.__socket.send(b"B")
        time.sleep(self.delay)
        raw = self.recv_socket(1)
        if not raw:
            raise ConnectionError("Device not ready or connection closed.")
        bettery = int.from_bytes(raw, byteorder="big")
        return bettery

    def set_fs(self, fs):
        pass


class com_socket:
    cmd = {
        500: b"\x55\x66\x52\x41\x54\x45\x01\x0a",
        1000: b"\x55\x66\x52\x41\x54\x45\x02\x0a",
        2000: b"\x55\x66\x52\x41\x54\x45\x03\x0a",
        4000: b"\x55\x66\x52\x41\x54\x45\x04\x0a",
        8000: b"\x55\x66\x52\x41\x54\x45\x05\x0a",
        "W": b"\x55\x66\x4d\x4f\x44\x45\x57\x0a",
        "Z": b"\x55\x66\x4d\x4f\x44\x45\x5a\x0a",
        "R": b"\x55\x66\x4d\x4f\x44\x45\x52\x0a",
        "B": b"\x55\x66\x42\x41\x54\x54\x42\x0a",
        "close": b"\x55\x66\x44\x49\x53\x43\x01\x0a",
    }

    def __init__(self, sock_args) -> None:
        from serial import Serial

        self.command_wait = 0.05
        self.__sock_args = sock_args
        self.length = sock_args["_length"] * 10
        self.__socket = Serial(timeout=5)
        self.__socket.port = self.__sock_args["sock"]
        self.__socket.open()
        self.__socket.write(self.cmd[self.__sock_args["fs"]])
        time.sleep(self.command_wait)
        self.__socket.read_all()

    def close_socket(self):
        try:
            self.__socket.write(self.cmd["R"])
            # self.__socket.write(self.order['close'])
            time.sleep(self.command_wait)
            self.__socket.flush()
        except Exception:
            pass
        self.__socket.close()
        self.__socket = None

    def start_impe(self):
        ack = self.__socket.write(self.cmd["Z"])
        self.__socket.read(ack)

    def start_data(self):
        ack = self.__socket.write(self.cmd["W"])
        self.__socket.read(ack)

    def recv_socket(self, buffersize: Optional[int] = None):
        if buffersize is None:
            buffersize = self.length
        return self.__socket.read(buffersize)

    def stop_recv(self):
        self.__socket.write(self.cmd["R"])
        time.sleep(self.command_wait)
        self.__socket.flush()

    def send_heartbeat(self):
        ack = self.__socket.write(self.cmd["B"])
        ret = self.__socket.read(ack + 1)
        # print(ret.hex())
        if not ret:
            raise Exception("Device not ready, please retry.")
        if len(ret) != ack + 1:
            raise Exception("Invalid response length from battery query.")
        battery = ret[-1]
        return battery

    def set_fs(self, fs):
        ack = self.__socket.write(self.cmd[fs])
        time.sleep(self.command_wait)
        self.__socket.read(ack)
