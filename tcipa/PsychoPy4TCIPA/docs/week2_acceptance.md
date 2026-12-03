# 第二周验收记录

实现日期：2026-08-27

## 已交付

- `SessionConfig`、`Participant`、`TrialRecord`、`SessionSummary` 领域模型，以及旧 INI 迁移读取。
- 纯函数理想判决、可复现的 FIG_NUM + 2 状态 SIMULATOR 序列、EXAMINE 表过滤与长度检查。
- `PREPARE -> INSTRUCTIONS -> BUILD_PAGE -> PRESENT_TARGET -> WAIT_RESPONSE -> RECORD -> FINALIZE` 状态机；正常完成仅由时间截止触发。
- PsychoPy 本地实验入口，支持 EASY/HARD 和 SIMULATOR/EXAMINE，以及 Escape 中止。
- 追加式逐试次 CSV 和原子 metadata JSON；已完成试次在中止与异常收尾后保留。

## 自动验证

在项目固定 Python 3.11 / PsychoPy 2026.2.2 环境运行：

```bash
.venv-psychopy/bin/python -m pytest tests -q
```

结果：37 passed。

覆盖：独立部署配置和图元路径、Ubuntu 中文字体选择及英文回退、Ubuntu Escape/J/K/L 直接事件输入及 flip 时钟重置、配置迁移、资源与布局、判决真值表和固定序列的新旧规则对照、五种 FIG_NUM、随机种子复现、EXAMINE 长度失败、EASY/HARD × SIMULATOR/EXAMINE、连续换页、时间完成只收尾一次和 Escape 数据保留。

## 待人工验收

- 在目标显示器以四种模式组合各运行一次，确认规则图元和当前单元格高亮。
- 让页面完整作答一次但不等待倒计时结束，确认会进入下一页。
- 以正式时长运行并检查 metadata 中刷新率及帧间隔。
