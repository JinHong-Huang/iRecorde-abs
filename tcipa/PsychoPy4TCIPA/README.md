# TCIPA PsychoPy 实验应用

版本 `0.4.0-rc2`。Linux 和 Windows 均使用 64 位 Python 3.11 和 PsychoPy 2026.2.2。安装见 [Linux 部署说明](docs/deployment.md) 和下方 Windows 启动说明，操作与恢复见 [实验员手册](docs/operator_guide.md)。目标显示器计时与现场验收仍待完成。

## 运行与开发

项目内已安装 Python 3.11.17（`.python/`）及虚拟环境（`.venv-psychopy/`）。在项目目录执行：

```bash
sh ./start.sh
# 调试：跳过参与者表单
sh ./start.sh --participant-id P001 --name ZhangSan --seed 123
# 激活开发环境（可选）
source .venv-psychopy/bin/activate
```

安装新环境、运行测试和构建源码包的命令见部署说明。运行依赖入口是 `requirements-runtime.txt`，当前 Linux 依赖快照是 `requirements-runtime.linux.lock.txt`。本地解释器与虚拟环境需一同保留；移动项目后应重建虚拟环境。

### Windows 启动

已有安装了项目依赖的 Windows 64 位 Python 3.11 环境时，可以直接复用。`start.bat` 会依次使用 `TCIPA_PYTHON` 指定的解释器、当前激活的 Windows 虚拟环境、`.venv-psychopy\Scripts\python.exe` 或 `.venv-psychopy-win\Scripts\python.exe`。如果环境在其他目录，可在 PowerShell 中指定解释器的绝对路径后启动：

```powershell
$env:TCIPA_PYTHON = 'C:\path\to\venv\Scripts\python.exe'
.\start.bat
```

本项目随 Linux 环境保留的 `.venv-psychopy/bin/python` 是 Linux 解释器。本地 `.venv-network-test` 使用 Python 3.15，供命令行测试使用。若没有可复用的 Windows 图形运行环境，在项目目录使用 64 位 Python 3.11 创建环境并安装依赖：

```powershell
py -3.11 -m venv .venv-psychopy-win
.\.venv-psychopy-win\Scripts\python.exe -m pip install -r requirements-runtime.txt
```

安装完成后，双击 `start.bat` 打开实验界面，也可以在 PowerShell 中启动并传入参数：

```powershell
.\start.bat
.\start.bat --help
.\start.bat --mode teacher
```

Windows 启动实验时会显示加载阶段，并跳过启动时的两次刷新率探测，避免部分显卡驱动下在人员信息提交后长时间白屏。正常实验仍保留画面同步及逐帧间隔记录，Windows 会话的 `actual_refresh_hz` 为 `null`，`startup_refresh_probe` 为 `skipped_windows`，不代表已完成显示器计时校准。若加载停住，可查看 `data/startup-latest.log` 的最后一个阶段；初始化异常会记录详细错误并关闭实验窗口。

说明页、实验页和结束页在绘制前均恢复实验窗口的绘图上下文，即使监控窗口未启用也执行，防止 Windows 原生窗口事件切换绘图目标后出现白屏。可用 `.venv-psychopy-win\Scripts\python.exe tools/check_window_context.py data/context-check` 做真实绘制检查（输出目录需尚不存在）：脚本使用模拟参与者，主动切换绘图上下文，保存显示缓冲区中的各阶段图像并检查是否为空白。

### 构建本机可执行版本

在要发布的系统上，进入已经安装 `requirements-runtime.txt` 的 Python 3.11 环境，在项目目录运行：

```text
python -m pip install "PyInstaller>=6.11,<7" -r requirements-ftp.txt
python tools/build_executable.py
```

脚本自动识别 Windows 或 Linux，在 `dist/` 下生成按版本、系统和架构命名的目录。Windows 运行目录里的 `.exe`，Linux 运行同名可执行文件。分发时复制整个目录，程序会在其中保存 `config.ini` 和实验 `data/`。请将目录放在用户可写的位置。可通过 `--output` 指定输出目录。需要两个平台的包时，在 Windows 和 Linux 上各运行一次脚本。

## 实验流程与配置

在「修改并保存设置」的「图元类型」中选择 `cistercian`，即可使用 [Cistercian 数字符号](figure/cistercian/symbol-table.png)。图元来自 [CTAN cistercian 宏包](https://ctan.org/pkg/cistercian) v0.6，编号 `S0`–`S9` 对应数字 0–9。

如需使用其他配置文件，可显式传入 `--config /path/to/config.ini`。

默认以窗口模式运行。按 `J`、`K`、`L` 分别记录为 `I`、`Y`、`N`；每次有效按键后移至下一个单元格。页面完成而倒计时未到会自动生成下一页；只有倒计时到期才会正常结束。按 `Escape` 会安全中止，已完成试次仍保留。

在“修改并保存设置”中可选择“作答模式”：默认“键盘”，也可选“按钮”。按钮模式在底部显示黄色 Ignore、红色 Yes、蓝色 No，点击一次提交一个答案，按住不会重复提交；此模式下 J/K/L 不提交答案，Escape 仍可中止。模式保存在 INI 的 `INPUT_MODE` 和会话配置快照中。按钮反应时从目标显示的 flip 起算，到程序检测到鼠标按下为止，metadata 的 `response_timing` 用于区分鼠标轮询和键盘事件计时。

“按钮排列”设置仅在选择“按钮”作答模式后可用，可选择“一行三列”或“等边三角形”（上方 Ignore，左下 Yes，右下 No），保存在 `BUTTON_LAYOUT` 中。等边三角形排列采用三个圆形按钮，不绘制背景连线，按钮中心间距为 140 像素，按钮底部距窗口下边缘留白 30 像素。按钮组的横向中心位于距右边缘四分之一屏宽处；点击后有短暂缩放和描边反馈，不等待动画即可继续作答。三角形排列会为底部按钮区预留空间。

每场实验的阳性符号和特殊符号只在第一页生成，后续页保持一致；困难模式下各行仍使用各自在第一页的规则。右侧待判断序列继续按所选序列模式生成。左右两侧图元均配有浅灰色网格。

开始界面提供“启用监控窗口”复选框，默认不勾选。未启用时不创建监控窗口、不计算在线 Hurst，反应时间仍正常保存。只有勾选后，点击开始作答才会同步启动独立的 Hurst 状态监视窗口，默认最小化到后台，可从任务栏恢复并单独移动查看；实验主窗口不再预留右侧监视区域。监视窗口使用整场会话的刺激显示至作答反应时（`flip_to_key_rt_seconds`，秒），每次有效作答后递推更新均值、样本标准差、累计偏差极差和修正 R/S。蓝色散点表示各前缀的 `log10(m)`–`log10(R/S)`，红色直线为当前拟合，面板显示拟合方法、斜率 H、R²、MSE 和 MAE；换页继续累计，新会话重新开始。实验结束或中止时自动关闭监视窗口；手动关闭监视窗口不影响作答和数据保存。打开监视窗口后，键盘焦点自动返回实验主窗口，监视窗口最小化期间继续累计数据，不自动弹出或抢占焦点；恢复后显示最新结果。可见时仅在新增作答或恢复窗口时刷新。在“修改并保存设置”中选择“Hurst 拟合方法”：L1 最小化绝对残差，L2 最小化平方残差（默认）；选择保存在 INI 的 `HURST_FIT_METHOD` 和会话配置快照中。MSE、MAE 与 R² 均使用双对数空间中全部有效散点的残差，每个前缀计算一次；MSE 是残差平方的均值，MAE 是残差绝对值的均值。至少 3 次反应产生首个有效点，至少 2 个有效前缀点才拟合；零方差前缀跳过。短序列的拟合用于观察，不自动判定长期相关性。算法沿用 `hurst_iter_experiment.py` 的前缀递推与短序列拟合权重，缺失的 ERS 表由修正公式直接计算；历史累计偏差更新仍为每次 O(n)。L1 每次对当前有效点重新求解绝对偏差拟合，耗时随点数增加。

通过图形界面启动时，实验完成或人工中止后，在结果页点击“退出”（或按 Space/Enter/Escape）返回开始界面，可继续下一场；在开始界面取消才退出程序。命令行指定参与者的启动方式仍只运行一场。

每场会话在 `data/` 下写入三个文件：

- `session-*-trials.csv`：规范逐试次数据，包含相邻判决间隔和 flip-to-key RT 两种时间口径。
- `YYYY-...fignum*.csv`：旧分析兼容文件，保留 `order / IdealDecision / RealDecision / correctness / time / FigNum`。
- `session-*-metadata.json`：原子更新的侧车元数据，包含参与者、配置、环境、上传结果、错误类型、刷新率和会话状态。

文件名会清理不适合导出和传输的字符，并使用毫秒级时间与会话 UUID 防止覆盖。数据中的日期时间保留到毫秒；兼容 CSV 的 `time` 列与规范 CSV 的 `legacy_interval_seconds` 均以秒为单位保留四位小数，`flip_to_key_rt_seconds` 仍保留两位小数。每个试次会同步追加到两个 CSV；网络任务不会改写正在记录的 CSV。规则页、答题页和结束页右下角均提供可点击的“退出”按钮。

## 可选网络服务

实验没有网络配置时会正常离线完成。在启动前通过终端 `export` 设置以下环境变量，可启用：

- `TCIPA_AMAP_API_KEY`：后台环境信息，单次请求有明确超时。
- `TCIPA_UPLOAD_URL`：HTTPS PUT 上传根地址。
- `TCIPA_UPLOAD_TOKEN`：可选 Bearer Token。
- `TCIPA_NETWORK_TIMEOUT_SECONDS`：网络超时，默认 2 秒。

真实凭据不得写入源码、INI 或提交记录。上述整场上传接口不接受 FTP/HTTP；旧远程服务器应升级为 HTTPS 或 SFTP。另有独立的 FTP 事件中转入口，默认只监听回环地址，可显式配置用于受信任局域网，见下文。

详细操作见 [实验员手册](docs/operator_guide.md)；`docs/week*_acceptance.md` 保留阶段开发记录。

保留第一周 PoC 入口：

```bash
sh ./start.sh --poc --rows 4 --columns 10 --symbol-type cvam --seed 123
```

在 Linux/Debian 上，程序直接读取 PsychoPy 原始键盘事件队列，避免 PsychoPy 2026.2.2 的 `Keyboard(event)` 时间戳事件无法匹配按键名，以及普通用户缺少 Psychtoolbox 实时调度权限的问题。J/K/L 与 Escape 均使用这一路径；反应时钟仍在刺激实际 `flip` 时重置。

Ubuntu 上程序会自动查找支持中文的系统字体，优先使用 `Noto Sans CJK SC`。如果没有找到中文字库，界面会自动改用英文，避免显示方框乱码。推荐在实验电脑安装 Noto CJK 字体：

```bash
sudo apt update
sudo apt install fonts-noto-cjk
fc-cache -f
```

程序只从本项目的 `figure/` 读取 30 张图元和 `rule.png`，不再读取上级工程的图元目录。`SZU-SymbolTable-3G808.txt` 仍优先读取项目内文件，并兼容旧工程布局。独立部署到 Linux 时，需要把整个 `PsychoPy4TCIPA` 目录一同复制。

## 教师端 / 学生端（本机共享目录）

新增 `sh ./start.sh --mode teacher` 和 `sh ./start.sh --mode student`；默认仍为原单机模式。学生真实采集、保存原始数据并后台发布，强制关闭本地监控；教师可接收多个独立会话，暂停/恢复、模拟延时及开启全部会话的 Hurst 监控。本阶段只支持同机文件中转。启动一个教师和两个学生、存储位置、补发边界及验证方法见 [本机联调说明](docs/local_relay.md)。

## 键盘与记录验证

真实桌面合成键盘事件、三场记录与教师接收核查的方法、结果和限制见 [Linux 键盘与记录联调](docs/runtime_validation.md)。通过的测试数据随源码包保存在 `samples/runtime-validation-20261016/`，均为明确标注的虚构参与者数据。

## 本机 FTP 协议中转

可选 `--transport ftp`：学生经 FTP 上传、教师经 FTP 下载。`sh ./start.sh --ftp-server` 默认监听 `127.0.0.1:2121`；跨机时服务端设置 `--ftp-bind` 和 `--ftp-passive-ports`，客户端设置 `--ftp-host`。账户密码通过环境变量设置。完整单机和多机命令见 [连接流程](docs/单机测试与多机连接流程.md)，传输恢复细节见 [FTP 使用说明](docs/ftp_relay.md)。普通 FTP 不加密，仅用于受信任局域网或 VPN；未增加 TLS 或学生账户隔离，现场多机和计时验收仍需完成。
