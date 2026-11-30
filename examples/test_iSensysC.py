
"""
iSense SDK Tutorial

安装依赖：
pip install pylsl websockets

总体流程：
1. 搜索局域网内可用的 iSense 设备
2. 创建 iSense 对象并连接目标设备
3. 连接对应的 LSL 数据流
4. 启动数据采集，并从数据流中读取数据
5. 停止数据采集
6. 启动阻抗采集，并获取各通道阻抗
7. 关闭设备连接，释放资源
"""

if __name__ == "__main__":
    from eConEXG import iSensysC as iSense
    import time

    dev = None

    try:
        """
        使用 find_devs() 搜索局域网内可用的 iSense 设备。
        返回设备名称列表，若未搜索到设备则返回空列表。
        """
        devices = iSense.find_devs()
        if not devices:
            raise RuntimeError("No available iSense device found.")

        print("Available devices:", devices)

        """
        创建 iSense 对象，并传入目标设备名称。
        使用 connect_device() 建立 WebSocket 连接。
        """
        dev = iSense(devices[0])
        dev.connect_device()

        """
        使用 connect_lsl() 连接设备对应的 LSL 数据流。
        数据采集和阻抗获取均依赖该数据流。
        """
        dev.connect_lsl()

        """
        获取设备基本信息。
        get_dev_info()：获取设备信息。
        get_battery_value()：获取电池电量。
        get_channel_headers()：获取通道信息。
        get_available_frequency()：获取支持的采样率。
        """
        print("Device info:", dev.get_dev_info())
        print("Battery:", dev.get_battery_value(), "%")
        print("Sampling frequency:", dev.fs, "Hz")
        print("Available frequencies:", iSense.get_available_frequency())
        print("Channel headers:", dev.get_channel_headers())

        """
        使用 set_frequency() 设置采样率。
        支持的采样率：[250, 500, 1000, 2000, 4000, 8000]。
        设备必须处于空闲状态才能正常设置采样率。
        """
        dev.set_frequency(1000)

        """
        使用 start_acquisition_data() 启动数据采集。
        使用 get_data(timeout) 获取当前可用的数据帧。
        timeout 表示最长等待时间，单位为秒。
        返回值为数据帧列表，每帧包含各通道的数据。
        """
        dev.start_acquisition_data()
        print("Start data acquisition.")

        start = time.time()
        duration = 3

        while time.time() - start < duration:
            data = dev.get_data(timeout=0.1)
            if data:
                print("Data frames:", len(data))
                print("Latest frame:", data[-1])

        """
        使用 stop_acquisition() 停止当前数据采集。
        """
        dev.stop_acquisition()
        print("Stop data acquisition.")

        """
        使用 start_acquisition_impedance() 启动阻抗采集。
        使用 get_impedance() 获取各通道的阻抗值。
        阻抗单位为 Ohm，建议每隔约 2 秒获取一次。
        """
        dev.start_acquisition_impedance()
        print("Start impedance acquisition.")

        start = time.time()

        while time.time() - start < duration:
            impedance = dev.get_impedance()
            if impedance is not None:
                print("Impedance:", impedance)
            time.sleep(2)

        """
        停止阻抗采集，并关闭设备连接。
        close_dev() 会释放 LSL、WebSocket 和事件循环资源。
        """
        dev.stop_acquisition()
        print("Stop impedance acquisition.")

    except KeyboardInterrupt:
        print("Acquisition interrupted by user.")

    except Exception as e:
        print("Error:", e)

    finally:
        """
        无论程序正常结束还是发生异常，
        均尝试停止采集并释放设备资源。
        """
        if dev is not None:
            try:
                if dev.get_dev_status() in ("SIGNAL", "IMPEDANCE"):
                    dev.stop_acquisition()
            except Exception:
                pass

            try:
                dev.close_dev()
            except Exception as e:
                print("Failed to close device:", e)

        print("Finished.")
