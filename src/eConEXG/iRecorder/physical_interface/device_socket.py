import time
from typing import Optional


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
        self.__socket = Serial(self.__sock_args["sock"], baudrate=115200, timeout=5)
        time.sleep(self.delay)

    def close_socket(self):
        if self.__socket is None:
            return
        try:
            self.__socket.write(b"R")
            self.__socket.flush()
            time.sleep(self.delay)
        except Exception:
            pass
        try:
            self.__socket.close()
        finally:
            self.__socket = None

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
        self.__socket.write(b"B")
        self.__socket.flush()
        time.sleep(self.delay)
        raw = self.__socket.read(1)
        if not raw:
            raise Exception("Device not ready, please retry.")
        return int.from_bytes(raw, byteorder="big")

    def set_fs(self, fs):
        pass


class bluetooth_socket:
    def __init__(self, sock_args) -> None:
        self.__serial_delegate = None
        if isinstance(sock_args.get("sock"), str):
            self.__serial_delegate = bluetooth_serial_socket(sock_args)
            return

        from socket import AF_BLUETOOTH, socket, SOCK_STREAM, BTPROTO_RFCOMM

        self.delay = 0.2
        self.__sock_args = sock_args
        self.length = sock_args["_length"] * 10
        self.__socket = socket(AF_BLUETOOTH, SOCK_STREAM, BTPROTO_RFCOMM)
        self.__socket.connect(self.__sock_args["sock"])
        self.__socket.settimeout(5)
        time.sleep(self.delay)

    def close_socket(self):
        if self.__serial_delegate is not None:
            self.__serial_delegate.close_socket()
            return
        try:
            self.__socket.shutdown(2)
        finally:
            self.__socket.close()
        time.sleep(self.delay)
        self.__socket = None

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
        bettery = int.from_bytes(self.recv_socket(1), byteorder="big")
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
