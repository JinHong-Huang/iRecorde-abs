import sys
from datetime import date
from types import SimpleNamespace

import pytest

from tcipa_psychopy import dialogs


class DialogValues(dict):
    """PsychoPy IndexDict iterates keys but supports positional access."""

    def __getitem__(self, key):
        if isinstance(key, int):
            return list(self.values())[key]
        return super().__getitem__(key)


def install_dialog(monkeypatch, submissions):
    instances, messages = [], []

    class FakeDialog:
        def __init__(self, title):
            self.fields = []
            self.OK = True
            self.requiredMsg = SimpleNamespace(hide=lambda: None)
            instances.append(self)

        def addText(self, text):
            pass

        def addField(self, label, initial=None, choices=None):
            self.fields.append((label, initial))

        def show(self):
            return DialogValues(zip((label for label, _ in self.fields), submissions.pop(0)))

    monkeypatch.setitem(sys.modules, "psychopy", SimpleNamespace(gui=SimpleNamespace(Dlg=FakeDialog)))
    monkeypatch.setattr(dialogs, "_message", lambda text, title: messages.append(text))
    return instances, messages


@pytest.mark.parametrize("index,bad_value,error", [
    (1, "", "证件号"), (2, "", "姓名"), (3, "abc", "年龄"),
    (3, "", "年龄"), (3, "101", "年龄"), (6, "", "视力"),
])
def test_participant_retry_preserves_every_field(monkeypatch, index, bad_value, error):
    corrected = ["护照", "P001", "王老师", "25", "女", "是", "矫正正常"]
    invalid = corrected.copy()
    invalid[index] = bad_value
    instances, messages = install_dialog(monkeypatch, [invalid, corrected])
    result = dialogs.collect_participant(date(2026, 9, 18))
    assert [initial for _, initial in instances[1].fields] == invalid
    assert error in messages[0]
    assert result.name == "王老师" and result.age == 25
    assert all("必填" in label or "必选" in label for label, _ in instances[0].fields)


def test_identity_card_does_not_require_manual_age(monkeypatch):
    install_dialog(monkeypatch, [["身份证", "110105200001020037", "测试者", "", "男", "否", "正常"]])
    result = dialogs.collect_participant(date(2026, 9, 18))
    assert result.age == 26 and result.gender == "男"


def test_settings_retry_preserves_values(monkeypatch, tmp_path):
    invalid = [10, 25, "cvam", 6, "HARD", "EXAMINE", dialogs.CUSTOM_DURATION, "abc", "按钮", "L1", "等边三角形"]
    corrected = [*invalid[:7], "75", "按钮", "L1", "等边三角形"]
    instances, messages = install_dialog(monkeypatch, [invalid, corrected])
    result = dialogs.edit_settings(dialogs.SessionConfig(), tmp_path / "config.ini")
    assert [initial for _, initial in instances[1].fields] == invalid
    assert len(messages) == 1 and result.duration_seconds == 75
    assert result.input_mode == "BUTTON"
    assert result.hurst_fit_method == "L1"
    assert result.button_layout == "TRIANGLE"
    assert dialogs.SessionConfig.from_legacy_ini(tmp_path / "config.ini").hurst_fit_method == "L1"


@pytest.mark.parametrize("enabled", [False, True])
def test_start_checkbox_controls_monitor_for_session(monkeypatch, tmp_path, enabled):
    from tcipa_psychopy.models import Participant

    instances, _ = install_dialog(monkeypatch, [["开始实验", enabled]])
    participant = Participant("checkbox")
    monkeypatch.setattr(dialogs, "collect_participant", lambda: participant)
    config, selected = dialogs.setup_flow(dialogs.SessionConfig(), tmp_path / "config.ini")
    assert instances[0].fields[1] == ("启用监控窗口", False)
    assert config.monitor_enabled is enabled
    assert selected is participant
