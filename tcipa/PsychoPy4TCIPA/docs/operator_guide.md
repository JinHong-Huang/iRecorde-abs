# 实验员操作、配置与故障恢复

## 日常操作

运行 `sh ./start.sh` → 修改或确认设置 → 填写参与者 → 阅读规则 → Space/Enter 开始 → J/K/L 作答 → 查看结束状态。J=I、K=Y、L=N；页面做完会继续换页，仅时间到达正常结束。Escape 或“退出”按钮属于人工中止。

第一次正式使用前须完成 week4_acceptance.md 的现场项目。不要用真实参与者数据验证安装。

## 配置

配置保存在程序目录 config.ini，界面可保存和恢复默认。ROWS 可选 4/6/8/10，列数 10/15/20/25，普通图元数 3–8，图元类型可选 3G-808、cauc、cvam 或 cistercian，难度 EASY/HARD，序列 SIMULATOR/EXAMINE。时长为正整数秒，默认 900。旧 FATIGUE 配置迁移到 TIME 并警告。固定随机种子可通过 main.py 的 `--seed` 参数设置，并写入 metadata。

网络配置沿用 README 中的四个环境变量。没有网络配置即可离线运行。不得把真实密钥填进 config.ini。

## 数据与状态

每场三个文件：规范 trials CSV、旧分析兼容 CSV、metadata JSON。metadata.files 给出准确对应文件名。trials 的 row/column 从 0 开始，order 从 1 开始；时间单位是秒，兼容 CSV 的 time 与规范 CSV 的 legacy_interval_seconds 输出四位小数，flip_to_key_rt_seconds 输出两位小数。兼容 CSV 前四行为描述，第五行为字段名。

状态：completed=时间到；aborted=人工中止；failed=程序捕获错误；running=尚未收尾，可能正在运行或被强制关闭。上传状态独立于实验状态，上传失败不等于实验失败。

每次高亮一个目标后只接受一个响应。同一轮读取中额外的按键不会被分配给尚未显示的目标，数量记录为 discarded_response_events；请随高亮变化作答。帧统计中的 diagnostic_threshold_seconds 是 PsychoPy 诊断值，不代表项目负责人批准的验收阈值。

每个有效试次同步保存到两个 CSV，但两个文件不是一个事务；恰在两次写入之间断电可能造成一条差异，应保留原件并核查。

## 核查和上传重试

在程序目录打开终端，用实际 metadata 文件路径替换示例：

```bash
.venv-psychopy/bin/python -m tcipa_psychopy.session_tools audit "data/session-实际文件名-metadata.json"
```

工具只读核对条数、连续 order、关键字段和摘要。consistent=true 表示这些检查通过，不代表硬件计时合格。出现 running 时，先确认实验进程是否仍在运行；若已关闭，把该场登记为异常中断，备份三份原始文件，由研究人员决定是否纳入分析。不要把 running 手工改成 completed。

恢复网络和正确环境变量后，可重传已收尾且核查一致的会话：

```bash
.venv-psychopy/bin/python -m tcipa_psychopy.session_tools retry-upload "data/session-实际文件名-metadata.json"
```

该操作向已配置的 HTTPS 服务 PUT 三个文件，可能覆盖服务端同名副本；服务器须允许安全重试。结果另存 `*-upload-retry.json`，原始 metadata 不改写。running 或不一致的数据拒绝重传，交由研究人员处理。

## 故障处置

| 情况 | 下一步 |
|---|---|
| 环境缺失、版本错误 | 按安装说明创建独立 Python 3.11 环境 |
| 资源缺失 | 从同版本候选 ZIP 恢复资源，并校验 manifest |
| 数据目录不可写、磁盘空间不足 | 停止新实验，备份现有文件，检查目录权限与空间后用虚拟参与者复测 |
| INI 损坏 | 备份损坏文件，从原始包恢复默认 config.ini，再在界面设置 |
| 超时/断网 | 保留本地数据，网络恢复后执行核查与上传重试 |
| HTTP 401/403 | 联系服务器管理员修正授权；不要反复重启实验 |
| 强制关闭/掉电 | 备份原始文件、核查双 CSV，登记异常中断；不补造未保存的响应 |
| 图形界面错误 | 保存终端错误与 metadata，停止正式使用，完成目标电脑复测 |

数据含参与者信息，交接时按实验室既有数据管理流程保存。候选发布包不包含任何已有参与者文件。
