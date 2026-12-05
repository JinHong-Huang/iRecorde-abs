from __future__ import annotations
import asyncio
from pylsl import resolve_streams, StreamInlet
import websockets
from websockets.asyncio.client import ClientConnection
from typing import Optional
from json import loads
from enum import Enum
from threading import Thread

VERSION = "26.1130"


class iSense:
    infos = {}

    class Dev(Enum):
        SIGNAL = 10  # signal transmission mode
        IMPEDANCE = 20  # impedance transmission mode
        IDLE = 30  # idle mode
        TERMINATE = 40  # Init state

    def __init__(self, dev: str):
        self.dev_name = dev
        self.offline_recording = False  # Indicate whether iSense is offline recording
        self.data_stream = None
        self.__uri = iSense.infos[dev]
        self.__status = self.Dev.TERMINATE
        self.bat = 0
        self.fs = 0
        self.ch_info = {}
        self._loop = asyncio.new_event_loop()
        self.task = Thread(target=self.run_loop_with_error_handling, daemon=True)
        self.task.start()

    def run_loop_with_error_handling(self):
        try:
            self._loop.run_forever()
        except Exception as e:
            print(f"Error in event loop thread: {e}")

    @staticmethod
    def find_devs() -> list:
        """
        Get available iSense devices in the local network.

        Returns:
            all available iSense devices in the local network.

        """
        # infos = {}
        ret = []
        res = resolve_streams()
        for i in res:
            if "iSense" in i.type():
                iSense.infos[i.name()] = i.source_id()
                ret.append(i.name())
        return ret

    def connect_device(self):
        result = asyncio.run_coroutine_threadsafe(self._connect_device(), self._loop)
        return result.result()

    async def _connect_device(self):
        print(f"Connecting to iSense:{self.__uri}")
        self.dev: ClientConnection = await websockets.connect(self.__uri)
        await self._get_battery_value()
        await self._get_dev_info()
        if not self.offline_recording:
            await self._stop_acquisition()
            self.__status = self.Dev.IDLE
        else:
            self.__status = self.Dev.SIGNAL
        print("Connected to iSense.")
        return

    def get_channel_headers(self) -> dict:
        """
        get headers of all 64 eeg + 8 exg + 3 imu + 1 eda + 1 SpO2 + 1 heartrate channel.
        Returns:
            A dictionary containing channel headers, which includes:
                `label`: channel name;
                `sample_frequency`: sample frequency in Hz, all channels share the same sample frequency;
                `physical_max`: maximum value of the physical quantity being measured;
                `physical_min`: minimum value of the physical quantity being measured;
                `digital_max`: maximum value of the digital quantity being measured;
                `digital_min`: minimum value of the digital quantity being measured;
                `dimension`: physical unit of the measurement.
        Raises:
            Exception if iSense connection has not been established.
        """
        if self.ch_info == {}:
            raise Exception("iSense connection not established.")
        infos = {}
        scale = 2 ** 23
        for i in range(0, 72):
            infos[str(i)] = {
                "label": self.ch_info[str(i)],
                "sample_frequency": self.fs,
                "physical_max": int(round((scale - 1) * 0.02235174 * 2)),
                "physical_min": int(round(-scale * 0.02235174 * 2)),
                "digital_max": scale - 1,
                "digital_min": -scale,
                "dimension": "uV",
            }
        for i in range(72, 75):
            infos[str(i)] = {
                "label": self.ch_info[str(i)],
                "sample_frequency": self.fs,
                "physical_max": 180,
                "physical_min": -180,
                "digital_max": scale - 1,
                "digital_min": -scale,
                "dimension": "degree",
            }
        i = 75
        infos[str(i)] = {
            "label": self.ch_info[str(i)],
            "sample_frequency": self.fs,
            "physical_max": 329900,
            "physical_min": 0,
            "digital_max": 329900,
            "digital_min": 0,
            "dimension": "kOhm",
        }
        i += 1
        infos[str(i)] = {
            "label": self.ch_info[str(i)],
            "sample_frequency": self.fs,
            "physical_max": 100,
            "physical_min": 0,
            "digital_max": 100,
            "digital_min": 0,
            "dimension": "percent",
        }
        i += 1
        infos[str(i)] = {
            "label": self.ch_info[str(i)],
            "sample_frequency": self.fs,
            "physical_max": 511,
            "physical_min": 0,
            "digital_max": 511,
            "digital_min": 0,
            "dimension": "bpm",
        }
        return infos

    def get_dev_info(self) -> dict:
        result = asyncio.run_coroutine_threadsafe(self._get_dev_info(), self._loop)
        return result.result()

    async def _get_dev_info(self) -> dict:
        """
        Get current device information.

        Returns:
            A dictionary containing device information, which includes:
                `offline_recording`: whether device is recording offline data;
                `name`: hardware name;
                `fs`: sample frequency in Hz;
                `ch_info`: channel dictionary, used for offline recording, can be altered by `update_channels()`.
        """
        await self.dev.send("get_dev_info")
        ret = loads(await self.dev.recv())
        if not isinstance(ret, dict):
            raise Exception("iSense ERROR: get_dev_info")
        self.offline_recording = ret.get("offline_recording", False)
        self.fs = ret.get("fs", 1000)
        self.ch_info = ret.get("ch_info", {})
        return ret

    def get_dev_status(self) -> str:
        """
        Get current device status.

        Returns:
            "SIGNAL": data acquisition mode
            "IMPEDANCE": impedance acquisition mode
            "IDLE": idle mode
            "TERMINATE": device not connected or connection closed.
        """
        return self.__status.name

    def get_sensor_status(self) -> dict[str, bool]:
        result = asyncio.run_coroutine_threadsafe(self._get_sensor_status(), self._loop)
        return result.result()

    async def _get_sensor_status(self) -> dict[str, bool]:
        """
        Get current sensor status.

        Returns:
            A dict with sensor_name to on/off status mapping

        Raises:
            Exception if connection is broken
        """
        await self.dev.send("get_sensor_status")
        ret = loads(await self.dev.recv())
        if not isinstance(ret, dict):
            raise Exception("iSense ERROR: get_sensor_status")
        return ret

    def get_battery_value(self) -> int:
        result = asyncio.run_coroutine_threadsafe(self._get_battery_value(), self._loop)
        return result.result()

    async def _get_battery_value(self):
        """
        Query battery level.

        Returns:
            battery level in percentage, range from `0` to `100`.

        Raises:
            Exception if iSense connection is broken.
        """
        await self.dev.send("get_battery")
        ret = int(await asyncio.wait_for(self.dev.recv(), timeout=3))
        if (ret >= 0) and (ret <= 100):
            self.bat = ret
        return self.bat

    def create_offline_file(self, filename: str, duration=99999):
        result = asyncio.run_coroutine_threadsafe(
            self._create_offline_file(filename, duration), self._loop
        )
        return result.result()

    async def _create_offline_file(self, filename: str, duration=99999):
        """
        Create a offline BDF file and save data to it, invoke it after `start_acquisition_data()`.

        Args:
            filename: file name to save data, no not include spaces(" ") in it.
            duration: the duration of file to record in seconds, Default to as long as possible.

        Raises:
            Exception: if BDF file creation failed, this may be caused by invalid file path.
            Exception: if already created one offline recording.
        """
        await self._get_dev_info()
        if self.offline_recording:
            raise Exception(
                "offline recording in progress, please close_offline_file first"
            )

        filename = "".join(filename.split())
        await self.dev.send(f"record_offline {filename} {duration}")
        await self._check_output()
        self.offline_recording = True

    def close_offline_file(self):
        result = asyncio.run_coroutine_threadsafe(
            self._close_offline_file(), self._loop
        )
        return result.result()

    async def _close_offline_file(self):
        """
        Close and save offline BDF file manually.

        Raises:
            Exception if iSense connection is broken.
        """
        await self.dev.send("stop_record_offline")
        await self._check_output()
        self.offline_recording = False

    def open_closed_loop_control(self):
        result = asyncio.run_coroutine_threadsafe(
            self._open_closed_loop_control(), self._loop
        )
        return result.result()

    async def _open_closed_loop_control(self):
        await self.dev.send("start_closed_loop_control")
        await self._check_output()

    def close_closed_loop_control(self):
        result = asyncio.run_coroutine_threadsafe(
            self._close_closed_loop_control(), self._loop
        )
        return result.result()

    async def _close_closed_loop_control(self):
        await self.dev.send("stop_closed_loop_control")
        await self._check_output()

    def set_frequency(self, fs: int):
        result = asyncio.run_coroutine_threadsafe(self._set_frequency(fs), self._loop)
        return result.result()

    @staticmethod
    def get_available_frequency():
        return [250, 500, 1000, 2000, 4000, 8000]

    async def _set_frequency(self, fs):
        """Update device sample frequency, invoke this method when device in IDLE mode.

        Args:
            fs: sample frequency in Hz, available in [250,500,1000,2000].

        Raises:
            Exception: if fs is not valid or iSense connection is broken.

        """
        if fs not in [250, 500, 1000, 2000, 4000, 8000]:
            raise Exception("Invalid sample frequency")
        if fs == self.fs:
            return
        if self.__status in [self.Dev.SIGNAL, self.Dev.IMPEDANCE]:
            await self._stop_acquisition()
        await self.dev.send(f"set_fs {fs}")
        await self._check_output()
        self.fs = fs
        self.__status = self.Dev.IDLE

    def update_channels(self, channels=None):
        if channels is None:
            channels = {}
        result = asyncio.run_coroutine_threadsafe(
            self._update_channels(channels), self._loop
        )
        return result.result()

    async def _update_channels(self, channels=None):
        """
        Update channels to acquire, invoke this method when device is not acquiring data or impedance.
        This method only affects file headers of offline_recording file, defaults to channels in `self.ch_info` with item key not equal to "_".

        Args:
            channels: channel number and name mapping, e.g. `{0: "FPz", 1: "Oz", 2: "CPz"}`,
                if empty dict is given, reset to default channels.

        Raises:
            Exception: if iSense connection is broken.
        """
        if channels is None:
            channels = {}
        if self.__status in [self.Dev.SIGNAL, self.Dev.IMPEDANCE]:
            await self._stop_acquisition()
        await self.dev.send(f"update_channels {str(channels)}")
        await self._check_output()
        await self._connect_lsl()
        self.ch_info = channels
        self.__status = self.Dev.IDLE

    def start_acquisition_data(self):
        result = asyncio.run_coroutine_threadsafe(
            self._start_acquisition_data(), self._loop
        )
        return result.result()

    async def _start_acquisition_data(self):
        """
        Send data acquisition command to device
        Raises:
        Exception: if iSense error.
        """
        await self.dev.send("acquisition_data")
        await self._check_output()
        self.data_stream.flush()
        self.__status = self.Dev.SIGNAL

    def start_acquisition_impedance(self):
        result = asyncio.run_coroutine_threadsafe(
            self._start_acquisition_impedance(), self._loop
        )
        return result.result()

    async def _start_acquisition_impedance(self):
        await self.dev.send("acquisition_impedance")
        await self._check_output()
        self.data_stream.flush()
        self.__status = self.Dev.IMPEDANCE

    def stop_acquisition(self):
        result = asyncio.run_coroutine_threadsafe(self._stop_acquisition(), self._loop)
        return result.result()

    async def _stop_acquisition(self):
        """
        Send stop acquisition command to device.
        Raises:
            Exception: if iSense error.
        """
        if self.__status == self.Dev.IDLE:
            self.offline_recording = False
            return
        await self.dev.send("stop_acquisition")
        await self._check_output()
        self.__status = self.Dev.IDLE
        self.offline_recording = False

    def get_data(self, timeout: float = 0.01) -> list[Optional[list]]:
        """
        Acquire all available data.

        Args:
            timeout: Non-negative value, blocks at most `timeout` seconds and return.

        Returns:
            A list of frames, each frame is a list contains 64 eeg + 8 exg + 3 imu + 1 eda + 1 SpO2 + 1 heartrate + 1 trigger box channel.

        Data Unit:
            - eeg, exg, imu, edg, SpO2 & heartrate: refers to `get_channel_headers()`
            - triggerbox: integer, from `0` to `255`, but in the form of float64

        Raises:
            Exception: if data_stream broken or device status not in SIGNAL mode.
        """
        if self.__status not in [self.Dev.SIGNAL]:
            raise Exception("invoke start_acquisition_data first")
        data, _ = self.data_stream.pull_chunk(timeout=timeout)
        return data

    def get_packet_drop_times(self) -> int:
        """
        Retrieve packet drop times.

        Returns:
            accumulated packet drop times.
        """
        return 0

    def get_impedance(self) -> Optional[list]:
        """
        Acquire channel impedance, we suggest a 2 seconds invocation interval.

        Return:
             A list contains impedance of all channels described in `get_data`.

        Data Unit: Ohm, in the form of float32, math.nan for unavailable channels.

        Rasies:
            Exception: if impedance stream is broken or device status not in IMPEDANCE mode.
        """
        if self.__status not in [self.Dev.IMPEDANCE]:
            raise Exception("invoke start_acquisition_impedance first")
        data, _ = self.data_stream.pull_chunk()
        if data == []:
            return None
        data = data[-1]
        return data

    def close_dev(self):
        self.__status = self.Dev.TERMINATE
        if self.data_stream:
            self.data_stream.close_stream()
        asyncio.run_coroutine_threadsafe(self._close_dev(), self._loop).result()
        self._loop.call_soon_threadsafe(self._loop.stop)
        self.task.join()
        self._loop.close()

    async def _close_dev(self):
        """
        Close device connection and release resources, resources are automatically released on device error.
        """
        if hasattr(self, 'dev'):
            await self.dev.close(1000, "Remote client closed.")

    def firmware_version(self):
        result = asyncio.run_coroutine_threadsafe(
            self._firmware_version(), loop=self._loop
        )
        return result.result()

    async def _firmware_version(self):
        """
        Query firmware version.

        Returns:
            version that matches with Changelog.md.

        Raises:
            Exception if iSense connection is broken.
        """
        await self.dev.send("version")
        ret = await self.dev.recv()
        if ret != VERSION:
            print(
                f"firmware version is {ret}, not matching with API version {VERSION}, problems may occur."
            )
        return ret

    async def _check_output(self):
        ret = await self.dev.recv()
        if ret != "OK":
            if "iSense Warning" in ret:
                raise Warning(f"{ret}")
            else:
                self.__status = self.Dev.TERMINATE
                raise Exception(f"iSense ERROR:{ret}")

    def connect_lsl(self):
        """连接当前设备对应的 LSL 数据流。"""
        result = asyncio.run_coroutine_threadsafe(self._connect_lsl(), self._loop)
        return result.result()

    async def _connect_lsl(self):
        if self.data_stream:
            self.data_stream.close_stream()
            self.data_stream = None
        streams = resolve_streams(1)
        for stream in streams:
            if stream.name() == self.dev_name + "Data":
                self.data_stream = StreamInlet(stream, recover=False)
                return
        else:
            self.__status = self.Dev.TERMINATE
            raise Exception("data stream lost")
