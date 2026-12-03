import csv
import json
import sys
import types
from datetime import date
from pathlib import Path

import pytest

from tcipa_psychopy.config import SessionConfig
from tcipa_psychopy.dialogs import (
    CUSTOM_DURATION,
    duration_choice_label,
    edit_settings,
    resolve_duration_choice,
)
from tcipa_psychopy.engine import ExperimentEngine
from tcipa_psychopy.models import Participant
from tcipa_psychopy.network import NetworkConfig, upload_files
from tcipa_psychopy.participant import validate_participant
from tcipa_psychopy.storage import LocalSessionWriter, safe_filename_part


class FakeClock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now


def valid_participant(**overrides):
    values = {
        "participant_id": "S001",
        "name": "测试者",
        "age": 18,
        "gender": "其他",
        "identity_type": "学生证",
        "infection_history": "否",
        "vision": "正常",
    }
    values.update(overrides)
    return Participant(**values)


def test_identity_card_derives_age_and_gender_from_experiment_date():
    participant = valid_participant(
        participant_id="110105200001020037",
        identity_type="身份证",
        age=99,
        gender="女",
    )
    validated = validate_participant(participant, date(2026, 1, 1))
    assert validated.age == 25
    assert validated.gender == "男"


@pytest.mark.parametrize(
    "participant, message",
    [
        (valid_participant(name=""), "姓名不能为空"),
        (valid_participant(participant_id=""), "证件号不能为空"),
        (valid_participant(age=5), "年龄必须"),
        (valid_participant(gender="未知"), "性别必须"),
        (valid_participant(identity_type="未知证件"), "证件类型必须"),
    ],
)
def test_invalid_participant_is_rejected(participant, message):
    with pytest.raises(ValueError, match=message):
        validate_participant(participant)


def test_settings_save_reload_and_restore_defaults(tmp_path):
    path = tmp_path / "config.ini"
    selected = SessionConfig(rows=10, columns=25, symbol_type="cvam", figure_count=7, duration_seconds=300)
    selected.save_ini(path)
    assert SessionConfig.from_legacy_ini(path) == selected
    assert SessionConfig.restore_defaults(path) == SessionConfig()
    assert SessionConfig.from_legacy_ini(path) == SessionConfig()
    assert not path.with_suffix(".ini.tmp").exists()


@pytest.mark.parametrize(
    "seconds, label",
    [
        (300, "300（5分钟）"),
        (600, "600（10分钟）"),
        (900, "900（15分钟）"),
        (1200, "1200（20分钟）"),
        (1800, "1800（30分钟）"),
    ],
)
def test_preset_duration_labels_show_minutes(seconds, label):
    assert duration_choice_label(seconds) == label
    assert resolve_duration_choice(label, "") == seconds


def test_custom_duration_accepts_any_positive_integer_seconds():
    assert resolve_duration_choice(CUSTOM_DURATION, "75") == 75
    with pytest.raises(ValueError, match="正整数"):
        resolve_duration_choice(CUSTOM_DURATION, "0")
    with pytest.raises(ValueError, match="正整数"):
        resolve_duration_choice(CUSTOM_DURATION, "1.5")


def test_settings_dialog_offers_three_figures_and_custom_duration(tmp_path, monkeypatch):
    class FakeDialog:
        instance = None

        def __init__(self, title):
            self.title = title
            self.fields = []
            self.OK = True
            FakeDialog.instance = self

        def addField(self, label, initial=None, choices=None):
            self.fields.append((label, initial, choices))

        def show(self):
            return [6, 20, "cauc", 3, "EASY", "SIMULATOR", CUSTOM_DURATION, "75", "键盘", "L2", "一行三列"]

    monkeypatch.setitem(sys.modules, "psychopy", types.SimpleNamespace(gui=types.SimpleNamespace(Dlg=FakeDialog)))
    config_path = tmp_path / "config.ini"
    updated = edit_settings(SessionConfig(), config_path)

    assert updated.figure_count == 3
    assert updated.duration_seconds == 75
    assert FakeDialog.instance.fields[3][2][0] == 3
    assert FakeDialog.instance.fields[6][2] == [
        "300（5分钟）",
        "600（10分钟）",
        "900（15分钟）",
        "1200（20分钟）",
        "1800（30分钟）",
        CUSTOM_DURATION,
    ]
    assert SessionConfig.from_legacy_ini(config_path) == updated


@pytest.mark.parametrize("interval, saved_time", [(1.25, "1.2500"), (1.23456, "1.2346")])
def test_writer_emits_normalized_and_analysis_compatible_csv(tmp_path, interval, saved_time):
    participant = valid_participant(name='王<老师>:一')
    config = SessionConfig(rows=4, columns=10, duration_seconds=300, seed=3)
    writer = LocalSessionWriter(tmp_path, participant, {"config": config.__dict__})
    clock = FakeClock()
    engine = ExperimentEngine(config, participant, writer, clock)
    engine.prepare()
    engine.begin()
    engine.presented()
    clock.now = interval
    record = engine.record_response("I", .356, now=clock.now)
    engine.abort()

    assert record.legacy_interval_seconds == pytest.approx(interval)
    with writer.trials_path.open(encoding="utf-8", newline="") as handle:
        normalized = list(csv.DictReader(handle))
    with writer.compatibility_path.open(encoding="utf-8", newline="") as handle:
        rows = list(csv.reader(handle))
    assert normalized[0]["flip_to_key_rt_seconds"] == "0.36"
    assert normalized[0]["legacy_interval_seconds"] == saved_time
    assert len(record.response_wall_time.split(".", 1)[1].split("+", 1)[0]) == 3
    assert rows[4] == LocalSessionWriter.compatibility_fieldnames
    assert rows[5][3] in {"T", "F"}
    assert rows[5][4] == saved_time
    assert all(char not in writer.compatibility_path.name for char in '<>:"/\\|?*')
    metadata = json.loads(writer.metadata_path.read_text(encoding="utf-8"))
    assert metadata["status"] == "aborted"
    assert metadata["files"]["compatibility_csv"] == writer.compatibility_path.name
    assert not list(tmp_path.glob("*.tmp"))


def test_same_participant_sessions_never_overwrite(tmp_path):
    config = SessionConfig()
    metadata = {"config": config.__dict__}
    first = LocalSessionWriter(tmp_path, valid_participant(), metadata)
    second = LocalSessionWriter(tmp_path, valid_participant(), metadata)
    assert first.trials_path != second.trials_path
    assert first.compatibility_path != second.compatibility_path
    assert first.metadata_path != second.metadata_path


def test_compatibility_csv_runs_through_both_existing_analysis_readers(tmp_path):
    participant = valid_participant()
    config = SessionConfig(rows=4, columns=10, duration_seconds=300, seed=8)
    writer = LocalSessionWriter(tmp_path, participant, {"config": config.__dict__})
    clock = FakeClock()
    engine = ExperimentEngine(config, participant, writer, clock)
    engine.prepare()
    engine.begin()
    engine.presented()
    for _ in range(25):
        clock.now += .2
        engine.record_response("I", .1, now=clock.now)
        engine.presented()
    engine.abort()

    repository_root = Path(__file__).resolve().parents[2]
    legacy_modules = ("dataAnalysis.py", "figtypeAnalysis.py", "HurstIndexSolver.py")
    if not all((repository_root / name).is_file() for name in legacy_modules):
        pytest.skip("Optional legacy analysis modules are not bundled with the Linux project")
    sys.path.insert(0, str(repository_root))
    try:
        from dataAnalysis import read_csv_with_auto_skiprows as data_reader
        from figtypeAnalysis import (
            analyze_one_file,
            read_csv_with_auto_skiprows as figtype_reader,
        )
        from HurstIndexSolver import HurstIndexSolver

        assert len(data_reader(writer.compatibility_path)) == 25
        assert len(figtype_reader(writer.compatibility_path)) == 25
        result = analyze_one_file(writer.compatibility_path, HurstIndexSolver())
        assert result is not None
        assert result["total_trials"] == 25
        assert result["fig_type"] == config.symbol_type
        assert result["fig_num"] == config.figure_count
    finally:
        sys.path.remove(str(repository_root))


def test_upload_is_disabled_without_configuration_and_rejects_plaintext(tmp_path):
    path = tmp_path / "trials.csv"
    path.write_text("data", encoding="utf-8")
    assert upload_files(NetworkConfig(), [path]).status == "disabled"
    result = upload_files(NetworkConfig(upload_url="ftp://example.test/data"), [path])
    assert result.status == "failed"
    assert result.retryable is False
    assert result.error_type == "InsecureUploadURL"


@pytest.mark.parametrize("value, expected", [("CON", "_CON"), ("a:b?c", "a_b_c"), (". ", "unknown")])
def test_export_filename_sanitization(value, expected):
    assert safe_filename_part(value) == expected
