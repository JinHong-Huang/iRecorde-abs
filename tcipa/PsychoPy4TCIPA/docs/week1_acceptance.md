# 第一周验收记录

## 自动检查

```bash
.venv-psychopy/bin/python -m pip install -r requirements-dev.txt
.venv-psychopy/bin/python -m pytest
.venv-psychopy/bin/python -m tcipa_psychopy --poc --rows 10 --columns 25 --symbol-type cauc
```

预期：测试通过；启动前检查 Python/PsychoPy 版本、30 张图元、规则图、符号表和 `data/` 写入权限；退出后 `data/poc-*.json` 存在。

## 人工检查（由项目负责人填写）

| 项目 | 结果/证据 |
|---|---|
| 最小矩阵（4×10）可见、无溢出 | |
| 最大矩阵（10×25）可见、无溢出 | |
| 当前单元格红框按 J/K/L 顺序移动 | |
| 连续快速输入 500 次：报告 `response_count` 与人工计数一致，事件无重复/乱序 | |
| 每条事件有 `flip_to_key_rt_seconds` | |
| 运行至少 15 分钟：无未处理异常、卡顿或内存异常 | |
| 100% 桌面缩放：清晰度与布局 | |
| 125% 桌面缩放：清晰度与布局 | |
| 报告中的实际刷新率、平均/最大帧间隔、掉帧估计 | |

掉帧阈值需在目标显示器首次验收后填入并冻结，不能在第四周临时放宽。
