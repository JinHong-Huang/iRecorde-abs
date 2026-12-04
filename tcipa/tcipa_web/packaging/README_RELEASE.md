# TCIPA Web (持续注意力实验 & TriggerBox 联动平台)

开箱即用的跨平台 TCIPA 认知持续注意力实验软件（基于 Vue 3 + FastAPI + pyserial 独立打包，无需安装 Python / PsychoPy / Node.js，内置全部图元、Hurst 指数计算与多模式 TriggerBox 打标）。

## 快速使用

### Windows (amd64)
1. 解压压缩包后双击运行 **`TCIPA-Web.exe`**。
2. 程序会自动查找空闲端口（默认从 `18090` 起）并打开默认浏览器进入实验设置页。
3. 配置与实验结果统一保存在程序同级专属目录 **`user_data/`** 中：实验原始文件按被试和小时自动分目录保存至 `user_data/data/<编号>_<姓名>/<YYYY-MM-DD_HHh>/`（如 `user_data/data/P001_张三/2026-12-04_15h/`），配置文件保存至 `user_data/config.ini`。更新软件时保留或复制 `user_data/` 文件夹即可完整保留历史数据与配置。

### Linux (amd64 / arm64, Ubuntu 22.04+ / Debian 12+ / Fedora / Rocky / openEuler / Kylin)
- **方式一：系统安装包（推荐，自动配置 `tcipa-web` 命令、桌面图标与 TriggerBox 串口 udev 权限）**
  - **Debian / Ubuntu / UOS / 麒麟（`.deb`）**：
    ```bash
    sudo apt install ./TCIPA-Web-linux-amd64.deb   # ARM64 请换为 linux-arm64.deb
    tcipa-web
    ```
  - **Fedora / RHEL / Rocky / openEuler / 银河麒麟（`.rpm`）**：
    ```bash
    sudo dnf install ./TCIPA-Web-linux-amd64.rpm   # 或 sudo rpm -Uvh ...（ARM64 请换为 linux-arm64.rpm）
    tcipa-web
    ```
  > 安装后程序位于 `/opt/tcipa-web/`，配置与实验数据默认统一保存至 `~/TCIPA-Web/user_data/`（原始结果位于 `~/TCIPA-Web/user_data/data/<编号>_<姓名>/<YYYY-MM-DD_HHh>/`，卸载/升级包不会丢失数据；也可通过 `--user-data-dir` 或 `--data-dir` 自定义）。

- **方式二：免安装便携压缩包（`.tar.gz`）**
  1. 如需通过串口直连硬件 TriggerBox（`wireless` / `wired` 模式），首次运行前建议先配置串口权限（仅需一次）：
     ```bash
     chmod +x TCIPA-Web install_udev_rules.sh
     sudo ./install_udev_rules.sh
     ```
     > 重新登录或重新插拔 TriggerBox 后串口权限生效。
  2. 启动程序：
     ```bash
     ./TCIPA-Web
     ```

## 双屏监控与实验操作
- 点击右上角 **「打开副屏监控 (/monitor)」**（或直接访问 `http://127.0.0.1:<port>/monitor`）可在另一块显示器实时查看试次进度、正确率、反应时、Hurst 指数及 Trigger 发送日志。
- 进入实验前可通过 **「答题规则与示例」** 或说明页 5 格热身试做熟悉规则；正式实验支持键盘（`J` = Ignore、`K` = Yes、`L` = No）或鼠标/触屏按键。

## 联合采集与打标模式
1. **无线直连 TriggerBox (`wireless`)**：电脑连接 433 MHz 无线发射器后，在 TCIPA Web 中选择串口连接（软件会自动优先筛选 `wireless` 串口并跳过 `iRecorder` 放大器串口）。
2. **有线串口 TriggerBox (`wired`)**：直接连接带串口的 TriggerBox 硬件，波特率自动配置。
3. **HTTP Relay 联合转发 (`http_relay`)**：当本机同时运行 `eConEXG-Web`（例如通过 USB 串口连接在 `eConEXG-Web` 上控制 TriggerBox）时，可在 TCIPA Web 中将打标模式设为 `http_relay`（默认转发至 `http://127.0.0.1:18080`），实现双软件无串口冲突协同打标。

## 常用启动参数
- `--host 0.0.0.0`：允许局域网内其他设备（如平板/被试端屏幕）通过浏览器访问。
- `--port 18090`：指定固定监听端口（默认自动选择空闲端口）。
- `--no-browser`：仅启动本地服务，不自动打开浏览器。
- `--user-data-dir /path/to/user_data`：统一指定数据根目录（包含 `config.ini` 与 `data/`，也可通过环境变量 `TCIPA_DATA_DIR` 指定）。
- `--data-dir /path/to/dir`：单独自定义实验 `.csv` / `.json` 结果保存目录（默认为 `user_data/data/`）。
- `--config-file /path/to/config.ini`：单独自定义配置文件路径（默认为 `user_data/config.ini`）。
