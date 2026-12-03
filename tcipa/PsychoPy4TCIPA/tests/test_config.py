import pytest

from tcipa_psychopy.config import PocConfig, SessionConfig
from tcipa_psychopy.paths import CONFIG_FILE, PROJECT_ROOT


def test_maximum_configuration_is_valid():
    PocConfig(rows=10, columns=25, symbol_type="cvam").validate()


@pytest.mark.parametrize("kwargs", [{"rows": 5}, {"columns": 12}, {"symbol_type": "unknown"}])
def test_invalid_configuration_is_rejected(kwargs):
    with pytest.raises(ValueError):
        PocConfig(**kwargs).validate()


def test_legacy_fatigue_configuration_migrates_to_time_mode(tmp_path):
    config_path = tmp_path / "config.ini"
    config_path.write_text(
        "[General]\nROW_VALUE=4\nCOLUMN_VALUE=10\nTYPE_VALUE=cauc\nFIG_NUM=4\n"
        "DIFFICULTY=EASY\nQUIZ_TYPE=SIMULATOR\nQUIZ_MODE=FATIGUE\nTIME=300\n",
        encoding="utf-8",
    )
    with pytest.warns(UserWarning, match="FATIGUE"):
        config = SessionConfig.from_legacy_ini(config_path)
    assert config.duration_seconds == 300


def test_deployment_uses_the_configuration_bundled_with_the_project():
    assert CONFIG_FILE == PROJECT_ROOT / "config.ini"
    # Local settings are editable; deployment must load a valid project config.
    SessionConfig.from_legacy_ini(CONFIG_FILE).validate()


def test_three_figures_and_custom_positive_duration_are_valid(tmp_path):
    config = SessionConfig(figure_count=3, duration_seconds=75)
    config.validate()
    path = tmp_path / "config.ini"
    config.save_ini(path)
    assert SessionConfig.from_legacy_ini(path) == config


@pytest.mark.parametrize("duration", [0, -1, 1.5, "300"])
def test_non_positive_or_non_integer_duration_is_rejected(duration):
    with pytest.raises(ValueError, match="positive integer"):
        SessionConfig(duration_seconds=duration).validate()
