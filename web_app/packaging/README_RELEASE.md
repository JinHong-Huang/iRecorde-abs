# eConEXG Web Console

开箱即用的跨平台脑电/肌电信号采集与实时监控 Web 控制台（内置 Vue 3 前端 + FastAPI/eConEXG 后端）。

## 快速使用

### Windows (amd64)
1. 解压后双击运行 `eConEXG-Web.exe`。
2. 程序会自动寻找空闲端口并打开默认浏览器访问控制台。
3. 使用完毕后可点击页面右上角 **「退出软件」** 安全关闭服务并释放串口/USB 设备。

### Linux (amd64 / arm64, Ubuntu 22.04+ / Debian 12+ / Fedora / Rocky / openEuler / Kylin)
- **方式一：系统安装包（推荐，自动配置命令行入口、桌面图标与 udev 串口/USB 权限）**
  - **Debian / Ubuntu / UOS / 麒麟（`.deb`）**：
    ```bash
    sudo apt install ./eConEXG-Web-linux-amd64.deb   # ARM64 请换为 linux-arm64.deb
    econexg-web
    ```
  - **Fedora / RHEL / Rocky / openEuler / 银河麒麟（`.rpm`）**：
    ```bash
    sudo dnf install ./eConEXG-Web-linux-amd64.rpm   # 或 sudo rpm -Uvh ...（ARM64 请换为 linux-arm64.rpm）
    econexg-web
    ```
  > 安装后程序位于 `/opt/econexg-web/`，配置、电极方案与 BDF 录制文件默认统一保存至当前用户目录 `~/eConEXG-Web/user_data/`（卸载或升级 `.deb`/`.rpm` 不会丢失数据；也可通过 `--data-dir` 自定义）；重新登录并插拔设备后串口/USB 权限生效。

- **方式二：免安装便携压缩包（`.tar.gz`）**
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
- 如使用 **iRecorder W8 / W16（蓝牙）**：建议先在系统蓝牙设置（或 `bluetoothctl`）完成一次配对，之后在界面中扫描或手动填写设备 MAC 地址（或 `MAC:通道号`、`/dev/rfcomm0`）连接。

### macOS (arm64)
1. 解压后双击打开 **`eConEXG-Web.app`**（如被系统 Gatekeeper 拦截，在「系统设置 → 隐私与安全性」中点击允许打开，或执行 `xattr -dr com.apple.quarantine eConEXG-Web.app`）；也可通过 `./eConEXG-Web.app/Contents/MacOS/eConEXG-Web` 带启动参数运行。
2. 如使用 **iRecorder W8 / W16（蓝牙）**：
   - 请先在 **「系统设置 → 蓝牙」** 中与设备配对（配对后系统中显示“未连接”属正常现象，点击网页端连接时会自动建立蓝牙 RFCOMM 连接）。
   - `eConEXG-Web.app` 已在 `Info.plist` 内置 `NSBluetoothAlwaysUsageDescription`，首次连接蓝牙设备时请在系统弹窗中点击 **「允许」**。
   - **源码开发提示**：如通过 `make dev` 从源码启动调试蓝牙设备，请使用 **iTerm2 / VS Code / Cursor** 等声明了蓝牙权限描述的终端运行；Apple 自带 `Terminal.app` 未声明 `NSBluetoothAlwaysUsageDescription`，会导致 macOS TCC 拦截子进程连接。

## 数据存放与更新说明

- **不会写入 `_internal/`**：所有用户数据统一存放在专属目录 **`user_data/`** 下（包含 `settings.json`、`montages/` 电极布置、`recordings/` BDF 录像）：
  - **Windows `.zip` / Linux `.tar.gz`**：默认位于程序同级目录 **`<程序目录>/user_data/`**（若安装到只读目录如 `Program Files`，自动回退至用户目录 `~/eConEXG-Web/user_data/`）。
  - **macOS `.app`**：若 `.app` 位于普通可写文件夹，默认保存在 `.app` 同级外部的 **`eConEXG-Web_data/`**；若安装在 `/Applications/`，自动保存至 **`~/eConEXG-Web/user_data/`**。
  - **Linux `.deb` / `.rpm`**：默认保存至 **`~/eConEXG-Web/user_data/`**。
- **更新/重装保数据**：绿色压缩包更新时，只需保留或把旧目录的 **`user_data/`** 整个文件夹复制到新版本目录即可 100% 保留设置、电极布置与录像。

## 常用启动参数

- `--host 0.0.0.0`：允许同一局域网下的其他电脑/平板通过浏览器访问。
- `--port 18080`：指定固定端口（默认自动选择空闲端口）。
- `--no-browser`：仅启动服务，不自动弹出浏览器。
- `--data-dir /path/to/user_data`：统一指定数据根目录（包含 `settings.json`、`montages/`、`recordings/`，也可通过环境变量 `ECONEXG_DATA_DIR` 指定）。
- `--recordings-dir /path/to/dir`：单独自定义 BDF 文件保存目录。
