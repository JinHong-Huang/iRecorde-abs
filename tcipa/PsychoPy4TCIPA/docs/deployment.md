# Linux 安装、开发与源码发布

本项目仅维护 Linux x86_64 开发版本，运行环境为 64 位 Python 3.11 / PsychoPy 2026.2.2。当前版本见根目录 `VERSION`。正式实验前需完成目标硬件计时和现场验收；历史验收记录不代表当前机器已合格。

## 项目结构

- `tcipa_psychopy/`：实验逻辑、界面、数据保存与可选网络服务。
- `figure/`、`SZU-SymbolTable-3G808.txt`：正式刺激资源与符号表。
- `tests/`、`samples/`：回归测试与基准样本。
- `tools/`：源码发布与校验工具。
- `docs/`：部署、操作和阶段记录。
- `hurst_iter_experiment.py`：Hurst 算法参考，测试用于比对递推结果。
- `data/`：本地实验输出，不随源码包发布。
- `.python/`、`.venv-psychopy/`：本机解释器与虚拟环境，不随源码包发布。

## 创建环境

新电脑从零安装请先阅读 [Python 3.11 与项目依赖安装教程](Python311与依赖安装教程.md)，完成解释器、系统库和虚拟环境配置。联网测试接着执行[单机测试与多机 FTP 连接流程](单机测试与多机连接流程.md)。下列命令是已有 Python 3.11 时的简版。

本机已经配置 Python 3.11.17 和虚拟环境，可直接运行 `sh ./start.sh`。在新机器上，先准备 64 位 Python 3.11，再于项目目录执行：

```bash
python3.11 -m venv .venv-psychopy
.venv-psychopy/bin/python -m pip install -r requirements-runtime.linux.lock.txt
.venv-psychopy/bin/python -m pip check
.venv-psychopy/bin/python -c 'from tcipa_psychopy.preflight import check_environment; print(check_environment())'
sh ./start.sh
```

`requirements-runtime.txt` 固定 PsychoPy 版本；`requirements-runtime.linux.lock.txt` 固定本机解析的完整运行依赖。快照面向 Linux x86_64 / Python 3.11，其他发行版仍需检查图形、音频和桌面系统库。需要更新依赖时先在隔离环境验证，再更新快照。

Ubuntu 中文字体可通过系统包安装：

```bash
sudo apt install fonts-noto-cjk
fc-cache -f
```

桌面需提供可用的 OpenGL 显示环境和 Qt 图形依赖。缺少中文字库时程序会回退到英文。PsychoPy 首次启动会在用户目录创建 `.psychopy3/` 配置。

## 开发与验证

```bash
.venv-psychopy/bin/python -m pip install -r requirements-dev.txt
.venv-psychopy/bin/python -m pytest -q
sh ./start.sh --help
```

测试使用临时目录保存模拟结果。一个历史分析兼容性测试需要上级旧工程中的 `dataAnalysis.py`、`figtypeAnalysis.py` 和 `HurstIndexSolver.py`；独立开发目录缺少这些文件时明确跳过，常规实验与数据写入测试继续运行。

可选离线分析依赖见 `requirements-analysis.txt`，建议安装在单独的分析环境中，避免覆盖实验运行依赖。

## 构建与校验

```bash
.venv-psychopy/bin/python tools/build_release.py
```

输出 `releases/PsychoPy4TCIPA-<版本>-Linux-x86_64-source.zip` 及其 SHA-256 文件。包内包含源码、测试、算法参考、样本、文档、正式图元、依赖文件和默认配置，不包含实验数据、解释器、虚拟环境、缓存或凭据。相同版本的输出已存在时拒绝覆盖。

首次解压后、修改配置前，在解压目录运行：

```bash
python3.11 tools/verify_release.py
```

校验清单用于检测内容变化，不是数字签名。合法修改配置后，其哈希不再匹配是预期行为。源码包不携带 Python 和系统依赖，部署后仍须重新创建环境。

## 现场与恢复

用虚拟参与者完成短时测试，检查 `data/` 中每场三个输出文件；重启与断网后复测。正式使用前按 `week4_acceptance.md` 完成目标显示器、按键计时及连续会话验收。

更新前保留可用版本与配置，备份 `data/`。故障时停止新会话，保留原始 CSV 与 metadata；恢复到已验证的 Linux 版本，不覆盖历史数据。

## 当前 Linux 整理验证（2026-10-16）

- 回归测试：269 通过，1 项因未提供上级旧工程分析模块而跳过。
- `pip check` 与启动入口帮助检查通过。
- Linux 源码包构建、解压、88 个文件哈希及正式资源检查通过。
- 真实显示器上的实验计时验收仍待完成。
