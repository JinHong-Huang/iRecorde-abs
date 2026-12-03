# 操作实例：一台电脑启动 FTP、教师端和两个学生端

适用版本：PsychoPy4TCIPA 新版，Linux x86_64、Python 3.11。

本例在一台电脑上运行四个独立进程，数据实际经过 FTP 上传和下载，地址为 `127.0.0.1:2121`。不涉及跨电脑通信。学生通过真实实验窗口作答；另附无需人工作答的合成联调命令。

## 1. 准备项目和运行环境

本机项目目录为：

```bash
cd /home/zqfeng/Documents/Project/PsychoPy4TCIPA
```

如果使用刚下载的源码压缩包，先解压，再进入解压后的 `PsychoPy4TCIPA` 目录；后续四个终端都进入这一目录。下列路径以项目根目录为基准。

源码包不含 Python 解释器和 venv。新电脑先安装 64 位 Python 3.11，然后执行一次：

```bash
python3.11 tools/verify_release.py
python3.11 -m venv .venv-psychopy
.venv-psychopy/bin/python -m pip install -r requirements-runtime.linux.lock.txt
.venv-psychopy/bin/python -m pip install -r requirements-ftp.txt
.venv-psychopy/bin/python -m pip check
```

`verify_release.py` 只用于未经修改的解压源码包。当前开发目录没有发布清单时跳过该命令。本机已有 `.venv-psychopy` 时不用重建，只需确认 FTP 依赖已安装。图形作答需要可用的 Linux 桌面和 OpenGL；系统依赖见项目的 `docs/deployment.md`。

## 2. 创建本例专用的 3 分钟配置

在任意一个终端中执行一次：

```bash
.venv-psychopy/bin/python - <<'PY'
from dataclasses import replace
from pathlib import Path
from tcipa_psychopy.config import SessionConfig

folder = Path('data/ftp-example')
folder.mkdir(parents=True, exist_ok=True)
config = replace(SessionConfig(), duration_seconds=180, input_mode='KEYBOARD', monitor_enabled=False)
config.save_ini(folder / 'session.ini')
print('已创建 data/ftp-example/session.ini：键盘作答，180 秒')
PY
```

这里只创建演示配置，不修改项目根目录的 `config.ini`。想延长操作时间，可修改命令中的 `180` 后重新执行；正在运行的学生会话不会因此改变。

## 3. 四个终端分别设置同一个密码

打开四个 Bash 终端，分别进入同一个项目目录。**每个终端都执行下面的命令，并输入同一个非空测试密码**：

```bash
export TCIPA_FTP_USER=tcipa
read -r -s -p '请输入本次FTP测试密码: ' TCIPA_FTP_PASSWORD
printf '\n'
export TCIPA_FTP_PASSWORD
```

输入密码时屏幕没有字符显示是正常的。密码只用于本次本机服务，不是系统登录密码；不要把真实密码写进源码、配置或操作记录。不同终端不会自动共享这里设置的环境变量。

## 4. 按顺序启动四个进程

### 终端 1：启动 FTP 服务

```bash
sh ./start.sh --ftp-server --ftp-root ./data/ftp-example/server
```

预期：终端显示本机 FTP 地址 `127.0.0.1:2121` 和服务目录，并保持运行。此时不出现学生作答窗口。

### 终端 2：启动教师端

```bash
sh ./start.sh --mode teacher --transport ftp \
  --received-dir ./data/ftp-example/received
```

预期：直接出现教师接收界面，不填写参与者信息；顶部显示“本机 FTP”。首次使用专用服务目录且没有历史补发时，列表为空。勾选“监控所有学生”。

### 终端 3：启动演示学生 A

```bash
sh ./start.sh --mode student --transport ftp \
  --config ./data/ftp-example/session.ini \
  --participant-id DEMO-S001 --name 演示学生A --seed 123
```

### 终端 4：启动演示学生 B

```bash
sh ./start.sh --mode student --transport ftp \
  --config ./data/ftp-example/session.ini \
  --participant-id DEMO-S002 --name 演示学生B --seed 456
```

上面的编号与姓名都是演示信息，命令行参数会跳过参与者表单，但仍显示规则页并真实采集作答。要演示填写表单，去掉 `--participant-id` 和 `--name` 两个参数即可。

学生窗口操作：

1. 阅读规则，按 Space 或 Enter 开始。
2. 根据当前符号按 J / K / L，分别代表 Ignore / Yes / No。
3. 分别切换到 A、B 窗口，各完成若干次作答。
4. 教师端应出现两个不同会话，显示姓名、编号、接收数、正确率和时间。
5. 点击不同会话行，查看各自的详细指标、R/S 散点和 Hurst 拟合线。数据不足时会提示“数据不足”；不要为演示数值而一直按同一个键或伪造数据。

学生端没有本地监控窗口，也不计算在线 Hurst。“已提交至本机 FTP 中转”只表示文件发布成功，不代表教师已经接收。同一个人切换窗口进行演示不能用于验证真实作答计时。

## 5. 依次演示四种场景

| 场景 | 怎么操作 | 应看到什么 |
| --- | --- | --- |
| 暂停与补收 | 教师点击“暂停接收”；学生再答约 5–10 次，然后教师“恢复接收” | 暂停时教师计数停留；恢复后补齐，学生原始记录持续保存 |
| 模拟延时 | 教师把延时设为 5 秒；学生继续作答 | 新下载到缓存的文件等待后才计入，数据产生时间与接收时间不同；该值不等于真实网络延迟 |
| 关闭与重开监控 | 取消“监控所有学生”；继续作答，再勾选 | 关闭时继续接收但不更新计算；重开补算新增记录，原有试次不重复计算 |
| 教师重启 | 关闭教师窗口，在终端 2 用原命令重新启动 | 从原接收目录恢复会话并补收新数据，不重复计数；监控开关需重新勾选 |

为方便后续观察，可把延时恢复为 0 秒。若延迟文件已进入待处理队列，稍等后台轮询完成。

## 6. 演示 FTP 服务中断与恢复

确保学生仍处于作答状态，然后：

1. 在终端 1 按 Ctrl+C 停止 FTP 服务。
2. 学生继续完成若干次作答。提交状态应提示异常/等待重试，已采集数据仍写在本地；测试不应因为 FTP 中断退出。
3. 教师保留已有会话，并在恢复接收状态下提示 FTP 错误。
4. 在终端 1 再次执行同一个服务命令：

```bash
sh ./start.sh --ftp-server --ftp-root ./data/ftp-example/server
```

5. 保持同一密码、端口、服务目录。等待后台重新连接，教师应补收到积压数据。若教师暂停，先恢复接收。

不要删除服务目录来模拟断线，删除文件与暂时停机是不同情况。已退出的学生可在设置好相同 FTP 账户、密码的终端中手动补发一次：

```bash
sh ./start.sh --mode student --transport ftp --retry-relay
```

该命令不打开测试窗口，重试项目 `data/` 中同一端口/账户标记的历史 FTP 会话。原始 metadata 和规范 CSV 都需保留。端口/账户相同的历史会话可能出现在本例列表中；可按 `DEMO-S001`、`DEMO-S002`、最新时间及会话 UUID 识别本轮数据。更换服务器目录不会自动隔离同一目标的历史补发。

## 7. 演示两种结束状态并查看文件

- A：让 3 分钟倒计时走完，预期“正常结束”。完成一页不代表正常结束，程序会继续下一页直到计时结束。
- B：作答后按 Escape，预期“已中止”，已完成试次保留。
- 同一编号重新测试会创建新 UUID，显示为新的会话。
- 强制杀进程可能没有结束记录，教师不能据此显示“正常结束”。超过 30 秒无新接收只提示等待，不能证明学生离线。

本例文件位置：

| 文件 | 位置 |
| --- | --- |
| 演示配置 | `data/ftp-example/session.ini` |
| 学生原始逐试次数据 | `data/session-*-trials.csv`，通过编号与时间识别 |
| 学生完整 metadata 与兼容 CSV | 项目 `data/` 根目录，各会话对应的另外两个文件 |
| FTP 事件文件 | `data/ftp-example/server/<会话UUID>/` |
| 教师接收存档 | `data/ftp-example/received/<会话UUID>/` |
| 教师下载缓存 | `data/ftp-example/received/.ftp-cache/` |

核对方法：学生规范 CSV 中每个 `order` 应对应教师存档中一条同序号的 `trial` 事件。开始、结束事件不算作答数；`.tmp` 是未发布文件，不算有效记录。等补收完成后再比较总数。教师经 FTP 下载数据，即使所有进程在一台电脑上，也没有直接读取服务器目录来绕过协议。

## 8. 不方便手动作答时，运行合成联调

先完成环境安装，然后在项目根目录执行：

```bash
QT_QPA_PLATFORM=offscreen MPLCONFIGDIR=/tmp/tcipa-mpl \
  .venv-psychopy/bin/python tools/check_local_relay.py --transport ftp --gui
```

脚本自己启动临时 FTP 服务、两个独立合成学生进程和 offscreen 教师界面，自动生成临时密码并选择空闲端口，不需要手动启动前述四个进程。预期终端输出 `PASS`，结果和 `teacher.png` 位于终端打印的 `data/relay-integration-<日期时间>/`。

合成联调通常不会在桌面上显示窗口，不能替代上述人工窗口操作、显示器计时验收或多台电脑测试。

## 9. 常见问题与退出

- 提示找不到 `.venv-psychopy/bin/python`：源码包不带 venv，先按第 1 步创建环境。
- 提示缺少 FTP 依赖：执行 `.venv-psychopy/bin/python -m pip install -r requirements-ftp.txt`。
- 提示未设置密码：在当前终端重新执行第 3 步；设置后再启动该进程。
- 登录失败：核对四个终端的账户和密码是否一致；修改密码后需重启相关进程。
- 端口 2121 被占用：四个启动命令、重启命令和补发命令均添加 `--ftp-port 2122`。端口改变视为新的历史补发目标。
- 教师没有曲线：确认勾选“监控所有学生”，并有足够的有效 RT 前缀点；零方差数据不拟合。
- 无法打开学生窗口：确认在 Linux 桌面中运行且 OpenGL/Qt 依赖可用；不要用 `offscreen` 启动真人作答窗口。

演示结束时，先让学生正常结束或用 Escape 中止并退出窗口，等待提交/补收完成；再关闭教师，最后在 FTP 服务终端按 Ctrl+C。保留原始数据和接收存档，不需要删除任何文件。

本文件是操作实例，不代表这些真人图形操作已经在本次环境中全部验收。本文保留单机示例；0.4.0-rc2 的远程 FTP 参数和多机流程见《单机测试与多机连接流程.md》。
