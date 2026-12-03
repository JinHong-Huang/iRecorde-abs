from types import SimpleNamespace

import pytest

from tcipa_psychopy.config import SessionConfig
from tcipa_psychopy.engine import ExperimentEngine
from tcipa_psychopy.experiment import PsychoPyExperiment
from tcipa_psychopy.models import Participant
from tcipa_psychopy.storage import LocalSessionWriter


def test_input_mode_default_validation_and_persistence(tmp_path):
    assert SessionConfig().input_mode == "KEYBOARD"
    path = tmp_path / "config.ini"
    SessionConfig(input_mode="BUTTON").save_ini(path)
    assert SessionConfig.from_legacy_ini(path).input_mode == "BUTTON"
    path.write_text("[General]\nTIME=900\n", encoding="utf-8")
    assert SessionConfig.from_legacy_ini(path).input_mode == "KEYBOARD"
    with pytest.raises(ValueError, match="input_mode"):
        SessionConfig(input_mode="invalid").validate()


def test_button_layout_persistence_and_legacy_default(tmp_path):
    path = tmp_path / "config.ini"
    SessionConfig(input_mode="BUTTON", button_layout="TRIANGLE").save_ini(path)
    assert SessionConfig.from_legacy_ini(path).button_layout == "TRIANGLE"
    path.write_text("[General]\nTIME=900\n", encoding="utf-8")
    assert SessionConfig.from_legacy_ini(path).button_layout == "ROW"
    with pytest.raises(ValueError, match="button_layout"):
        SessionConfig(button_layout="invalid").validate()


@pytest.mark.parametrize("size,label_height", [((170, 54), 24), ((80, 80), 20)])
def test_button_feedback_animates_and_restores_without_waiting(monkeypatch, size, label_height):
    from tcipa_psychopy import experiment
    now = [10.0]
    monkeypatch.setattr(experiment, "perf_counter", lambda: now[0])
    app = PsychoPyExperiment.__new__(PsychoPyExperiment)
    app._button_feedback = ("Y", 10.0)
    app._response_button_size = size
    app._response_label_height = label_height
    app.response_buttons = [
        (decision, SimpleNamespace(fillColor=color, draw=lambda: None), SimpleNamespace(draw=lambda: None))
        for decision, color in [("I", "yellow"), ("Y", "red"), ("N", "blue")]
    ]
    app._draw_response_buttons()
    assert app.response_buttons[1][1].size == pytest.approx(tuple(d * .92 for d in size))
    assert app.response_buttons[0][1].size == size
    now[0] += .2
    app._draw_response_buttons()
    assert app._button_feedback is None
    for _, button, label in app.response_buttons:
        assert button.size == size
        assert button.lineColor == button.fillColor
        assert label.height == label_height


@pytest.mark.parametrize("decision", ["I", "Y", "N"])
def test_click_uses_engine_and_does_not_repeat_while_held(tmp_path, decision):
    config = SessionConfig(input_mode="BUTTON", seed=1, monitor_enabled=True)
    writer = LocalSessionWriter(tmp_path, Participant("buttons"), {"config": config.__dict__})
    engine = ExperimentEngine(config, Participant("buttons"), writer, lambda: 0)
    engine.prepare()
    engine.begin()
    engine.presented()
    app = PsychoPyExperiment.__new__(PsychoPyExperiment)
    app.engine = engine
    monitor_updates = []
    app.hurst_monitor = SimpleNamespace(update=lambda: monitor_updates.append(engine.order))
    app.response_clock = SimpleNamespace(getTime=lambda: .25)
    app._set_page = lambda page: None
    app._flip_for_response = engine.presented
    app.response_buttons = [(decision, SimpleNamespace(contains=lambda pos: pos == (0, 0)), None)]
    app.exit_button = SimpleNamespace(contains=lambda pos: False)
    app._mouse_was_down = False
    pressed = [True]
    app.mouse = SimpleNamespace(getPressed=lambda: [pressed[0], False, False], getPos=lambda: (0, 0))
    assert not app._exit_clicked()
    assert app._handle_button_click()
    assert engine.order == 1
    app._exit_clicked()
    assert not app._handle_button_click()
    assert engine.order == 1
    pressed[0] = False
    app._exit_clicked()
    pressed[0] = True
    app._exit_clicked()
    assert app._handle_button_click()
    assert engine.order == 2
    assert monitor_updates == [1, 2]
    assert engine.hurst_state.count == 2
    engine.abort()
    import csv
    with writer.trials_path.open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    assert [row["real_decision"] for row in rows] == [decision, decision]
    assert all(row["flip_to_key_rt_seconds"] == "0.25" for row in rows)


def test_click_outside_buttons_is_ignored():
    app = PsychoPyExperiment.__new__(PsychoPyExperiment)
    app._mouse_clicked_position = (99, 99)
    app.response_buttons = [("I", SimpleNamespace(contains=lambda pos: False), None)]
    assert not app._handle_button_click()


def test_button_clock_resets_on_flip_only():
    app = PsychoPyExperiment.__new__(PsychoPyExperiment)
    app.config = SessionConfig(input_mode="BUTTON")
    callbacks, resets = [], []
    app.window = SimpleNamespace(callOnFlip=callbacks.append, flip=lambda: [callback() for callback in callbacks])
    app.response_clock = SimpleNamespace(reset=lambda: resets.append("clock"))
    app.keyboard = SimpleNamespace(reset_on_flip=lambda window: None)
    app.engine = SimpleNamespace(presented=lambda: resets.append("presented"))
    app._draw_page = lambda: None
    app._flip_for_response()
    assert resets == ["clock", "presented"]


def test_gui_returns_to_setup_after_each_session(tmp_path, monkeypatch):
    from tcipa_psychopy import __main__ as entry
    path = tmp_path / "config.ini"
    SessionConfig().save_ini(path)
    selected = SessionConfig(input_mode="BUTTON")
    participant = Participant("P001")
    selections = iter([(selected, participant), (selected, participant), None])
    configs, runs = [], []
    def setup(config, config_path):
        configs.append(config)
        return next(selections)
    monkeypatch.setattr(entry, "setup_flow", setup)
    monkeypatch.setattr(entry, "run_session", lambda config, participant: (runs.append(config) or "trials", "legacy", "meta"))
    assert entry.main(["--config", str(path)]) == 0
    assert len(runs) == 2 and len(configs) == 3
    assert configs[1].input_mode == configs[2].input_mode == "BUTTON"


@pytest.mark.parametrize("mode,expected", [("KEYBOARD", ["j", "k", "l", "escape"]), ("BUTTON", ["escape"])])
def test_input_mode_filters_keyboard_responses(mode, expected):
    app = PsychoPyExperiment.__new__(PsychoPyExperiment)
    app.config = SessionConfig(input_mode=mode)
    ticks = iter([False, True])
    app.engine = SimpleNamespace(prepare=lambda: None, begin=lambda: None, tick=lambda: next(ticks))
    app.window = SimpleNamespace(flip=lambda: None, close=lambda: None)
    queried = []
    app.keyboard = SimpleNamespace(get_keys=lambda keys: queried.append(keys) or [])
    app._wait_for_start = lambda: True
    app._open_hurst_monitor = lambda: None
    app._set_page = lambda page: None
    app._flip_for_response = lambda: None
    app._exit_clicked = lambda: False
    app._handle_button_click = lambda: False
    app._draw_page = lambda: None
    app._finish_report = lambda: (None, None, None, None)
    app._show_end_page = lambda *args: None
    app.run()
    assert queried == [expected]
