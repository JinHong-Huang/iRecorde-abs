# eConEXG Web Console

开箱即用的跨平台脑电/肌电信号采集与实时监控 Web 控制台（内置 Vue 3 前端 + FastAPI/eConEXG 后端）。

## 快速使用

### Windows (amd64)
1. 解压后双击运行 `eConEXG-Web.exe`。
2. 程序会自动寻找空闲端口并打开默认浏览器访问控制台。
3. 使用完毕后可点击页面右上角 **「退出软件」** 安全关闭服务并释放串口/USB 设备。

### Linux (amd64 / arm64, Ubuntu 22.04+ / Debian 12+)
1. 解压压缩包，首次连接真实硬件前请配置串口与 USB 权限（仅需一次）：
   ```bash
   chmod +x eConEXG-Web install_udev_rules.sh
   sudo ./install_udev_rules.sh
   ```
   > 重新登录或插拔设备后权限生效。
2. 启动程序：
   ```bash
   ./eConEXG-Web
   ```
3. 如使用 **iRecorder W8 / W16（蓝牙）**：建议先在系统蓝牙设置（或 `bluetoothctl`）完成一次配对，之后在界面中扫描或手动填写设备 MAC 地址（或 `MAC:通道号`、`/dev/rfcomm0`）连接。

### macOS (arm64)
1. 解压后在终端运行 `./eConEXG-Web`（若被系统 Gatekeeper 拦截，在「系统设置 -> 隐私与安全性」中允许运行，或执行 `xattr -dr com.apple.quarantine .`）。
2. 如使用 **iRecorder W8 / W16（蓝牙）**：请先在 **「系统设置 → 蓝牙」** 中与设备配对，系统会自动映射为 `/dev/cu.iRecorder*` 虚拟串口，然后在界面中选择 `W8`/`W16` 扫描或手动填入该 `/dev/cu.*` 路径连接。

## 常用启动参数

- `--host 0.0.0.0`：允许同一局域网下的其他电脑/平板通过浏览器访问。
- `--port 18080`：指定固定端口（默认自动选择空闲端口）。
- `--no-browser`：仅启动服务，不自动弹出浏览器。
- `--recordings-dir /path/to/dir`：自定义 BDF 文件保存目录（默认为程序同级 `recordings/` 目录）。
