# Python 3.11 与项目依赖安装教程

适用于本项目 Linux x86_64 发行包、Bash 终端。教师机和学生机均按本文安装；本教程不会把 Linux 发行包改为 Windows 版本。安装需联网，系统包操作需要管理员权限。本文提供操作方法，本次未在全新 Linux 机器执行安装验收。

## 1. 确认系统与架构

```bash
cat /etc/os-release
uname -m
command -v python3.11
```

`uname -m` 应为 `x86_64`。下文的 `apt` 命令适用于 Debian/Ubuntu 系列，其他发行版需使用对应包管理器。发行版不同，软件包名称可能不同；不要混用不同发行版的软件源。

如果已有 `python3.11`，先运行：

```bash
python3.11 --version
python3.11 -c 'import struct, ssl, sqlite3, bz2, lzma, ctypes; print("位数:", struct.calcsize("P") * 8)'
```

版本应为 `3.11.x`，位数应为 `64`；成功后可跳到第 3 节。所有安装命令应明确指定 Python 3.11，不要只使用可能指向 3.12/3.13 的 `python3`。

## 2. 安装 Python 3.11（二选一）

### 方法 A：系统软件源提供 Python 3.11

先查询候选包：

```bash
sudo apt update
apt-cache policy python3.11 python3.11-venv python3.11-dev
```

三个包都有可安装的 Candidate 时执行：

```bash
sudo apt install python3.11 python3.11-venv python3.11-dev
python3.11 --version
```

例如 Debian 12 的官方软件源包含 Python 3.11。如果显示没有候选版本，使用方法 B；不要将系统默认 Python 替换为 3.11，也不需要更改 `/usr/bin/python3` 或配置 `update-alternatives`。系统默认版本与本项目版本可以并存。

### 方法 B：从官方源码安装到用户目录

适用于软件源没有 Python 3.11 的情况。先安装编译工具和 Python 扩展依赖：

```bash
sudo apt update
sudo apt install build-essential pkg-config ca-certificates curl xz-utils \
  libssl-dev zlib1g-dev libbz2-dev libreadline-dev libsqlite3-dev \
  libffi-dev liblzma-dev libncurses-dev tk-dev uuid-dev
```

打开 [Python 官方源码下载页](https://www.python.org/downloads/source/)，选择当前可用的 **Python 3.11.x** 安全维护版本，下载其 `XZ compressed source tarball`。核对官方发布页提供的完整性/签名信息。不要下载其他主次版本或 Windows 安装程序。

将所选压缩包放入一个单独的工作目录并解压，例如用文件管理器解压。打开解压出的 `Python-3.11.x` 目录，在该目录的终端执行：

```bash
./configure --prefix="$HOME/.local/tcipa-python311" --with-ensurepip=install
make -j2
make altinstall
```

`make -j2` 使用两个编译任务，内存紧张可改成 `make -j1`。这里安装到当前用户目录，不使用 `sudo make install`。安装完成后让当前终端能找到解释器：

```bash
export PATH="$HOME/.local/tcipa-python311/bin:$PATH"
python3.11 --version
python3.11 -c 'import ssl, sqlite3, bz2, lzma, ctypes, venv; print("Python 基础模块正常")'
```

新开终端时需再次执行该 `export`，也可将它加入自己的 `~/.bashrc`。项目 venv 创建后会绑定这个 Python 的绝对路径，因此安装目录需要保留，不能在建好 venv 后删除。

若编译结束提示缺少 `_ssl`、`_sqlite3`、`_bz2`、`_lzma`、`_ctypes` 等模块，先补齐对应开发库，再重新解压源码、配置和编译；不要在缺少 SSL 的解释器上继续安装项目依赖。

## 3. 安装 Linux 图形、音频与字体库

以下是 Debian/Ubuntu 常见桌面运行库起点，具体名称以系统软件源为准：

```bash
sudo apt install libgl1 libegl1 libglib2.0-0 libdbus-1-3 \
  libxkbcommon-x11-0 libxcb-cursor0 libxcb-icccm4 libxcb-image0 \
  libxcb-keysyms1 libxcb-render-util0 libxcb-xinerama0 \
  libportaudio2 libsndfile1 ffmpeg fonts-noto-cjk
fc-cache -f
```

需要本机可登录的桌面会话、可用的显卡驱动和 OpenGL。仅有 SSH 终端或无显示器的服务器不能据此完成学生图形作答。`offscreen` 只适合自动界面检查，不用于真人实验。

如果某包提示“没有安装候选”或包名发生变化，先用 `apt-cache search 包名关键字` 查找本发行版替代包；不要为安装一个包而加入其他发行版的源。

## 4. 解压项目并创建专用虚拟环境

将 `PsychoPy4TCIPA-0.4.0-rc2-Linux-x86_64-source.zip` 解压到本机可写目录，进入解压后的 `PsychoPy4TCIPA`。后续命令均在这个项目根目录执行：

```bash
# 在修改配置或源码之前验证发行包
python3.11 tools/verify_release.py

python3.11 -m venv .venv-psychopy
.venv-psychopy/bin/python --version
.venv-psychopy/bin/python -m pip --version
```

`verify_release.py` 用于含有 `release-manifest.json` 的新解压发行包。当前开发目录没有该清单时不运行它。若 venv 创建提示 `ensurepip is not available`，方法 A 先安装匹配的 `python3.11-venv`；方法 B 检查源码安装的 ensurepip 和基础模块。

所有机器都创建自己的 venv；不要把另一台机器的 `.venv-psychopy` 或 Windows venv 复制过来。项目移动后也应在新位置重建环境。

## 5. 安装项目相关 Python 库

```bash
.venv-psychopy/bin/python -m pip install --upgrade pip setuptools wheel
.venv-psychopy/bin/python -m pip install -r requirements-runtime.linux.lock.txt
.venv-psychopy/bin/python -m pip install -r requirements-ftp.txt
.venv-psychopy/bin/python -m pip check
```

安装耗时取决于网络及是否存在对应 wheel。每条命令成功后再执行下一条。不要在系统 Python 上使用 `sudo pip`，也不要通过跳过依赖来掩盖安装失败。

| 文件 | 用途 |
| --- | --- |
| `requirements-runtime.linux.lock.txt` | 完整运行依赖快照，包括 PsychoPy 2026.2.2、NumPy、SciPy、Matplotlib、PyQt6 等；部署优先使用 |
| `requirements-ftp.txt` | 固定 pyftpdlib 2.1.0；FTP 服务依赖，客户端使用 Python 自带 ftplib |
| `requirements-runtime.txt` | 仅固定 PsychoPy 版本的依赖入口，不能等同于完整快照 |
| `requirements-dev.txt` | pytest、coverage 等开发检查依赖，日常实验可不安装 |
| `requirements-analysis.txt` | 可选离线分析，建议另建分析环境 |

这里沿用项目锁定版本，不跟随 PsychoPy 官网最新版自动升级。如果提示 `No matching distribution found`，先确认 Python 3.11、x86_64、软件源可达以及该精确版本是否存在；如果锁定版本在当前源不可用，应保留报错并重新验证依赖快照，不能视为已经安装成功。

如果 pip 改为从源码构建某库并失败，查看报错指出的开发库或编译器。只有确实需要构建相应组件时，再安装对应开发包，例如 GTK/wxPython、PortAudio 的开发库；不要直接照搬其他 Python 版本的 wheel。

## 6. 检查安装是否完成

```bash
.venv-psychopy/bin/python - <<'PY'
import sys, struct
import psychopy, numpy, scipy, matplotlib
from PyQt6 import QtCore
from importlib.metadata import version
from tcipa_psychopy.preflight import check_environment
assert sys.version_info[:2] == (3, 11)
assert struct.calcsize('P') * 8 == 64
assert psychopy.__version__ == '2026.2.2'
print('Python:', sys.version.split()[0])
print('PsychoPy:', psychopy.__version__)
print('NumPy / SciPy:', numpy.__version__, scipy.__version__)
print('Qt:', QtCore.QT_VERSION_STR)
print('pyftpdlib:', version('pyftpdlib'))
print(check_environment())
PY

sh ./start.sh --help
sh ./start.sh
```

预期：无导入异常，预检可找到图元与符号表、`data/` 可写；帮助中存在远程 FTP 参数；最后一条在当前桌面打开开始界面。虚拟参与者完成一次短时作答后检查 `data/` 三个输出文件。版本/导入检查不能证明 OpenGL、Qt 窗口或实验计时已经合格。

接下来按[单机测试与多机 FTP 连接流程](单机测试与多机连接流程.md)配置账户、服务地址、控制端口和被动端口。每台机器完成环境安装后再开始联网测试。

## 7. 常见问题

| 问题 | 处理 |
| --- | --- |
| `python3.11: command not found` | 检查方法 A 的包是否安装，或在当前终端设置方法 B 的 PATH |
| 环境中显示 Python 3.12/3.13 | 使用明确的 `python3.11` 新建独立 venv，原系统版本保留 |
| `externally-managed-environment` | 当前正在安装到系统 Python；改用 `.venv-psychopy/bin/python -m pip` |
| pip 超时、DNS 或证书错误 | 检查网络、代理、系统时间和 CA；不要关闭证书校验 |
| Qt `xcb` 插件加载失败 | 确认桌面可用，检查提示的缺失共享库并安装对应系统包；不要将其他 Qt 安装的插件路径强塞入本项目 |
| 字体显示方框 | 安装 Noto CJK 字体并刷新字体缓存 |
| `Python environment missing` | 确认项目根目录存在 `.venv-psychopy/bin/python`，且 venv 没被移动或损坏 |
| 无法写入 `data/` | 将项目放在当前用户可写目录，检查目录权限 |

## 官方参考

- [Python：Unix 下安装和编译，建议使用 altinstall 避免覆盖系统解释器](https://docs.python.org/3.11/using/unix.html)
- [Debian 12 的 python3.11 包](https://packages.debian.org/bookworm/python3.11)
- [Python 官方源码下载](https://www.python.org/downloads/source/)
- [PsychoPy 官方安装说明](https://psychopy.org/download.html)

系统包命令是面向本项目的部署建议，需按目标发行版检查；官方通用安装页不等同于本项目指定版本的完整环境锁定。
