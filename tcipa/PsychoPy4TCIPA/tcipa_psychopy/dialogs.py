from __future__ import annotations

from dataclasses import replace
from datetime import date
from pathlib import Path

from .config import (
    VALID_COLUMNS,
    VALID_DIFFICULTIES,
    VALID_DURATIONS,
    VALID_FIGURE_COUNTS,
    VALID_HURST_FIT_METHODS,
    VALID_ROWS,
    VALID_SEQUENCE_SOURCES,
    SessionConfig,
)
from .models import Participant
from .participant import GENDERS, IDENTITY_TYPES, INFECTION_OPTIONS, validate_participant
from .paths import SYMBOL_TYPES


CUSTOM_DURATION = "自定义"
INPUT_MODE_LABELS = {"KEYBOARD": "键盘", "BUTTON": "按钮"}
BUTTON_LAYOUT_LABELS = {"ROW": "一行三列", "TRIANGLE": "等边三角形"}


def duration_choice_label(seconds: int) -> str:
    return f"{seconds}（{seconds // 60}分钟）"


def resolve_duration_choice(choice: str, custom_value: object) -> int:
    preset_labels = {duration_choice_label(seconds): seconds for seconds in VALID_DURATIONS}
    if choice in preset_labels:
        return preset_labels[choice]
    if choice != CUSTOM_DURATION:
        raise ValueError("请选择有效的测试时长")
    try:
        duration = int(str(custom_value).strip())
    except ValueError as exc:
        raise ValueError("自定义时长必须填写正整数秒数") from exc
    if duration <= 0:
        raise ValueError("自定义时长必须填写正整数秒数")
    return duration


def _message(text: str, title: str = "TCIPA") -> None:
    from psychopy import gui

    dialog = gui.Dlg(title=title)
    dialog.addText(text)
    dialog.validate()
    dialog.cancelBtn.hide()
    dialog.okBtn.setText("确定")
    dialog.show()


def edit_settings(config: SessionConfig, config_path: Path) -> SessionConfig | None:
    from psychopy import gui

    duration_choices = [duration_choice_label(seconds) for seconds in VALID_DURATIONS] + [CUSTOM_DURATION]
    selected_duration = (
        duration_choice_label(config.duration_seconds)
        if config.duration_seconds in VALID_DURATIONS
        else CUSTOM_DURATION
    )
    defaults = [
        config.rows,
        config.columns,
        config.symbol_type,
        config.figure_count,
        config.difficulty,
        config.sequence_source,
        selected_duration,
        "" if config.duration_seconds in VALID_DURATIONS else str(config.duration_seconds),
        INPUT_MODE_LABELS[config.input_mode],
        config.hurst_fit_method,
        BUTTON_LAYOUT_LABELS[config.button_layout],
    ]
    while True:
        dialog = gui.Dlg(title="TCIPA 实验设置")
        dialog.addField("行数", initial=defaults[0], choices=list(VALID_ROWS))
        dialog.addField("列数", initial=defaults[1], choices=list(VALID_COLUMNS))
        dialog.addField("图元类型", initial=defaults[2], choices=list(SYMBOL_TYPES))
        dialog.addField("普通图元数量", initial=defaults[3], choices=list(VALID_FIGURE_COUNTS))
        dialog.addField("难度", initial=defaults[4], choices=list(VALID_DIFFICULTIES))
        dialog.addField("序列来源", initial=defaults[5], choices=list(VALID_SEQUENCE_SOURCES))
        dialog.addField("测试时长", initial=defaults[6], choices=duration_choices)
        dialog.addField("自定义时长（秒）", initial=defaults[7])
        mode_field = dialog.addField("作答模式", initial=defaults[8], choices=list(INPUT_MODE_LABELS.values()))
        dialog.addField("Hurst 拟合方法", initial=defaults[9], choices=list(VALID_HURST_FIT_METHODS))
        layout_field = dialog.addField("按钮排列（仅按钮模式）", initial=defaults[10], choices=list(BUTTON_LAYOUT_LABELS.values()))
        if mode_field is not None and layout_field is not None:
            def update_layout_enabled(*_):
                layout_field.setEnabled(mode_field.currentText() == INPUT_MODE_LABELS["BUTTON"])
            mode_field.currentIndexChanged.connect(update_layout_enabled)
            update_layout_enabled()
        values = dialog.show()
        if not dialog.OK:
            return None
        defaults = [values[index] for index in range(len(defaults))]
        try:
            updated = replace(
                config,
                rows=int(values[0]),
                columns=int(values[1]),
                symbol_type=str(values[2]),
                figure_count=int(values[3]),
                difficulty=str(values[4]),
                sequence_source=str(values[5]),
                duration_seconds=resolve_duration_choice(str(values[6]), values[7]),
                input_mode=next(mode for mode, label in INPUT_MODE_LABELS.items() if label == str(values[8])),
                hurst_fit_method=str(values[9]),
                button_layout=next(layout for layout, label in BUTTON_LAYOUT_LABELS.items() if label == str(values[10])),
            )
            updated.validate()
        except (TypeError, ValueError) as exc:
            _message(str(exc), "实验设置有误")
            continue
        updated.save_ini(config_path)
        return updated


def collect_participant(experiment_date: date | None = None) -> Participant | None:
    from psychopy import gui

    experiment_date = experiment_date or date.today()
    defaults = [IDENTITY_TYPES[0], "", "", 18, GENDERS[0], INFECTION_OPTIONS[0], "正常或矫正正常"]
    while True:
        dialog = gui.Dlg(title="TCIPA 参与者信息")
        dialog.addText("请填写或选择所有必填项。选择身份证时，年龄和性别由证件号自动确定。")
        dialog.addField("证件类型（必选）", initial=defaults[0], choices=list(IDENTITY_TYPES))
        dialog.addField("证件号（必填）", initial=defaults[1])
        dialog.addField("姓名（必填）", initial=defaults[2])
        dialog.addField("年龄（非身份证必填，6–100岁）", initial=str(defaults[3]))
        dialog.addField("性别（非身份证必选）", initial=defaults[4], choices=list(GENDERS))
        dialog.addField("曾感染新冠（必选）", initial=defaults[5], choices=list(INFECTION_OPTIONS))
        dialog.addField("视力（必填）", initial=defaults[6])
        dialog.requiredMsg.hide()
        values = dialog.show()
        if not dialog.OK:
            return None
        defaults = [values[index] for index in range(len(defaults))]
        try:
            age = None
            if str(values[0]) != "身份证":
                try:
                    age = int(str(values[3]).strip())
                except ValueError as exc:
                    raise ValueError("年龄为必填项，请输入 6 至 100 岁之间的整数") from exc
            participant = Participant(
                participant_id=str(values[1]),
                name=str(values[2]),
                age=age,
                gender=str(values[4]),
                identity_type=str(values[0]),
                infection_history=str(values[5]),
                vision=str(values[6]),
            )
            return validate_participant(participant, experiment_date)
        except (TypeError, ValueError) as exc:
            _message(str(exc), "参与者信息有误")


def setup_flow(config: SessionConfig, config_path: Path, mode="standalone") -> tuple[SessionConfig, Participant] | None:
    from psychopy import gui

    while True:
        dialog = gui.Dlg(title="TCIPA · 学生端" if mode == "student" else "TCIPA · 单机模式")
        if mode == "student":
            dialog.addText("学生端：本地保存并提交至共享中转；本地监控强制关闭。")
        dialog.addText(
            f"当前设置：{config.rows}×{config.columns}，{config.symbol_type}，"
            f"{config.figure_count} 个普通图元，{config.duration_seconds} 秒"
            f"（{config.duration_seconds / 60:g} 分钟）"
            f"，{INPUT_MODE_LABELS[config.input_mode]}模式"
            f"，Hurst {config.hurst_fit_method} 拟合"
        )
        dialog.addField("操作", choices=["开始实验", "修改并保存设置", "恢复默认设置"])
        dialog.addField("启用监控窗口", initial=config.monitor_enabled)
        values = dialog.show()
        if not dialog.OK:
            return None
        action = str(values[0])
        config = replace(config, monitor_enabled=bool(values[1]) and mode != "student")
        if action == "修改并保存设置":
            updated = edit_settings(config, config_path)
            if updated is not None:
                config = updated
                _message("设置已保存。")
            continue
        if action == "恢复默认设置":
            config = SessionConfig.restore_defaults(config_path)
            _message("已恢复并保存默认设置。")
            continue
        participant = collect_participant()
        return (config, participant) if participant is not None else None
