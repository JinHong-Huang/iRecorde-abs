import sys
from types import SimpleNamespace

import pytest

from tcipa_psychopy import experiment
from tcipa_psychopy.config import SessionConfig
from tcipa_psychopy.fonts import UIFont
from tcipa_psychopy.models import Participant


@pytest.fixture
def startup_environment(monkeypatch, tmp_path):
    calls = []
    window = SimpleNamespace(
        flip=lambda: calls.append("flip"), close=lambda: calls.append("close"),
        getActualFrameRate=lambda **kwargs: calls.append("measure") or 60,
    )

    def make_window(**kwargs):
        calls.append(kwargs)
        return window

    monkeypatch.setitem(sys.modules, "psychopy", SimpleNamespace(
        core=SimpleNamespace(Clock=lambda: object(), getTime=lambda: 0),
        event=SimpleNamespace(Mouse=lambda **kwargs: object()),
        visual=SimpleNamespace(Window=make_window, TextStim=lambda *args, **kwargs: SimpleNamespace(draw=lambda: None)),
    ))
    image = SimpleNamespace(convert=lambda mode: SimpleNamespace(copy=lambda: object()))
    monkeypatch.setitem(sys.modules, "PIL", SimpleNamespace(Image=SimpleNamespace(open=lambda path: image)))
    monkeypatch.setattr(experiment, "DATA_DIR", tmp_path)
    monkeypatch.setattr(experiment, "restore_window_context", lambda window: calls.append("restore"))
    monkeypatch.setattr(experiment, "create_keyboard_input", lambda: SimpleNamespace(backend_name="fake"))
    monkeypatch.setattr(experiment, "select_ui_font", lambda: UIFont("Arial", None, True))
    monkeypatch.setattr(experiment, "BackgroundEnvironmentTask", lambda config: SimpleNamespace(start=lambda: None))
    monkeypatch.setattr(experiment.PsychoPyExperiment, "_create_stimuli", lambda self: calls.append("stimuli"))
    return calls, window, SimpleNamespace(python_version="3.11", psychopy_version="test")


@pytest.mark.parametrize("platform,check_timing,rate", [("win32", False, None), ("linux", True, 60)])
def test_startup_skips_both_windows_refresh_probes(monkeypatch, startup_environment, platform, check_timing, rate):
    calls, window, preflight = startup_environment
    monkeypatch.setattr(experiment, "sys", SimpleNamespace(platform=platform))
    app = experiment.PsychoPyExperiment(SessionConfig(), Participant("synthetic"), preflight)
    assert calls[0]["checkTiming"] is check_timing
    assert ("measure" in calls) is check_timing
    assert app.actual_refresh_hz == rate
    assert calls.index("flip") < calls.index("stimuli")
    assert "Ready for instructions" in app.startup_log.read_text(encoding="utf-8")
    assert app.writer._metadata["startup_refresh_probe"] == ("skipped_windows" if platform == "win32" else "enabled")


def test_initialization_error_closes_white_window_and_records_traceback(monkeypatch, startup_environment):
    calls, window, preflight = startup_environment

    def fail(self):
        raise RuntimeError("synthetic display failure")

    monkeypatch.setattr(experiment.PsychoPyExperiment, "_create_stimuli", fail)
    with pytest.raises(RuntimeError, match="synthetic display failure"):
        experiment.PsychoPyExperiment(SessionConfig(), Participant("synthetic"), preflight)
    assert calls[-1] == "close"
    log = (experiment.DATA_DIR / "startup-latest.log").read_text(encoding="utf-8")
    assert "Startup failed" in log and "Traceback" in log and "synthetic display failure" in log


def test_instructions_rebind_context_before_drawing_without_monitor(monkeypatch):
    calls = []
    app = experiment.PsychoPyExperiment.__new__(experiment.PsychoPyExperiment)
    app.config = SessionConfig(monitor_enabled=False)
    app.window = SimpleNamespace(flip=lambda: calls.append("flip"))
    app.keyboard = SimpleNamespace(clear_events=lambda: None, get_keys=lambda keys: [SimpleNamespace(name="return")])
    app._exit_clicked = lambda: False
    app._startup_stage = lambda *args, **kwargs: None
    for name in ("rule_image", "rule_explanation", "instructions"):
        setattr(app, name, SimpleNamespace(draw=lambda: calls.append("draw")))
    app._draw_exit_button = lambda: calls.append("draw")
    monkeypatch.setattr(experiment, "restore_window_context", lambda window: calls.append("restore"))
    assert app._wait_for_start()
    assert calls == ["restore", "draw", "draw", "draw", "draw", "flip"]


def test_experiment_rebinds_context_before_first_draw_without_monitor(monkeypatch):
    calls = []
    app = experiment.PsychoPyExperiment.__new__(experiment.PsychoPyExperiment)
    app.config = SessionConfig(monitor_enabled=False)
    app.engine = SimpleNamespace(page=object())
    app.window = object()

    class FirstDrawReached(Exception):
        pass

    def first_draw():
        calls.append("draw")
        raise FirstDrawReached

    app.symbol_grid = [SimpleNamespace(draw=first_draw)]
    monkeypatch.setattr(experiment, "restore_window_context", lambda window: calls.append("restore"))
    with pytest.raises(FirstDrawReached):
        app._draw_page()
    assert calls == ["restore", "draw"]
