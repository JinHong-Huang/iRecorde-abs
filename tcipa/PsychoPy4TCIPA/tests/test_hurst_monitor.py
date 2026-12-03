import ast
import math
from pathlib import Path
import unittest

import numpy as np
import pytest

from tcipa_psychopy.hurst_monitor import HurstState


ROOT = Path(__file__).resolve().parents[1]


class HurstStateTests(unittest.TestCase):
    def test_matches_reference_experiment_at_every_prefix(self):
        # Load just the reference functions: no plotting, fgn or missing .npy files.
        source = ast.parse((ROOT / "hurst_iter_experiment.py").read_text(encoding="utf-8"))
        functions = [node for node in source.body if isinstance(node, ast.FunctionDef)
                     and node.name in {"mean_iter", "std_iter", "fit_curve",
                                       "iterative_prefix_statistics"}]
        ers, ers_al = np.zeros(400), np.zeros(400)
        for n in range(3, 401):
            ratio = (n - .5) / n * sum(math.sqrt((n - k) / k) for k in range(1, n))
            factor = (1 / math.sqrt(.5 * math.pi * n) if n > 340 else
                      math.gamma(.5 * (n - 1)) / math.gamma(.5 * n) / math.sqrt(math.pi))
            ers[n - 1], ers_al[n - 1] = math.sqrt(.5 * math.pi * n), factor * ratio
        namespace = {"np": np, "INITIAL_LENGTH": 3, "ERS": ers, "ERS_AL": ers_al}
        exec(compile(ast.Module(body=functions, type_ignores=[]), "reference", "exec"), namespace)
        series = np.random.default_rng(42).lognormal(-1, .6, 400)
        reference = namespace["iterative_prefix_statistics"](series)
        state = HurstState()
        for n, value in enumerate(series, 1):
            state.append(value)
            if n < 3:
                continue
            i = n - 3
            for actual, key in ((state.mean, "means"), (state.std, "stds"),
                                (state.range, "ranges"), (state.rs, "rs")):
                self.assertAlmostEqual(actual, reference[key][i], places=10)
            if n >= 4:
                slope, intercept = namespace["fit_curve"](reference["scales"][:i + 1],
                                                          reference["rs"][:i + 1])
                np.testing.assert_allclose(state.fit[:2], [slope, intercept], atol=1e-10)
                y = np.log10(reference["rs"][:i + 1])
                residual = y - (slope * np.log10(reference["scales"][:i + 1]) + intercept)
                self.assertAlmostEqual(state.fit[2], 1 - np.sum(residual**2) / np.sum((y - y.mean())**2))
                self.assertAlmostEqual(state.fit[3], np.sqrt(np.mean(residual**2)))
                self.assertAlmostEqual(state.mse, np.mean(residual**2))
                self.assertAlmostEqual(state.mae, np.mean(np.abs(residual)))

    def test_constant_prefix_and_invalid_values(self):
        state = HurstState()
        for value in [1.0] * 6:
            state.append(value)
        self.assertEqual(state.count, 6)
        self.assertEqual(state.scales, [])
        self.assertIsNone(state.fit)
        for value in [float("nan"), float("inf"), -1]:
            self.assertFalse(state.append(value))
        self.assertEqual(state.count, 6)
        state.append(2)
        state.append(0)
        self.assertEqual(state.scales, [7, 8])
        self.assertTrue(np.isfinite(state.fit).all())

    def test_units_do_not_change_rs_or_h(self):
        seconds, milliseconds = HurstState(), HurstState()
        for value in np.random.default_rng(17).uniform(.1, 2, 100):
            seconds.append(value)
            milliseconds.append(value * 1000)
        np.testing.assert_allclose(seconds.statistics, milliseconds.statistics, atol=1e-10)
        np.testing.assert_allclose(seconds.fit, milliseconds.fit, atol=1e-10)


def test_monitor_tracks_accepted_rts_across_pages_and_stops_at_deadline(tmp_path):
    from tcipa_psychopy.config import SessionConfig
    from tcipa_psychopy.engine import ExperimentEngine
    from tcipa_psychopy.models import Participant
    from tcipa_psychopy.storage import LocalSessionWriter

    config = SessionConfig(rows=4, columns=10, duration_seconds=60, seed=1, monitor_enabled=True)
    now = [0.0]
    participant = Participant("monitor")
    writer = LocalSessionWriter(tmp_path, participant, {})
    engine = ExperimentEngine(config, participant, writer, lambda: now[0])
    engine.prepare()
    now[0] = 10.0  # Instructions time must not enter the RT sequence.
    engine.begin()
    reference = HurstState()
    for i in range(45):
        engine.presented()
        now[0] += .3
        rt = .1 + .001 * i
        record = engine.record_response("I", rt)
        assert record is not None
        reference.append(rt)
    assert engine.page_count == 2
    assert engine.hurst_state.count == 45
    assert engine.hurst_state.mean == reference.mean
    assert engine.hurst_state.fit == reference.fit
    engine.presented()
    now[0] = 70.0
    assert engine.record_response("N", .5) is None
    assert engine.hurst_state.count == 45
    fresh = ExperimentEngine(config, participant, writer, lambda: now[0])
    assert fresh.hurst_state.count == 0


def test_view_fits_independent_window_and_updates_line_geometry():
    from types import SimpleNamespace
    from tcipa_psychopy.hurst_monitor_view import HurstMonitorView

    class Stimulus:
        def __init__(self, window, **kwargs):
            self.__dict__.update(kwargs)
        def draw(self):
            pass

    visual = SimpleNamespace(Line=Stimulus, TextStim=Stimulus, ElementArrayStim=Stimulus)
    state = HurstState()
    view = HurstMonitorView(visual, SimpleNamespace(size=(520, 850)), state, {}, True)
    assert -260 < view.bounds[0] < view.bounds[1] < 260
    assert -425 < view.bounds[2] < view.bounds[3] < 425
    assert "4" in view.fit_text.text
    for rt in [.2, .5, .1, .8, .4]:
        state.append(rt)
        view.update()
        view.draw()
    assert "H =" in view.fit_text.text
    assert "R²" in view.fit_text.text
    vertices = view.scatter.xys[:len(state.scales)]
    assert np.count_nonzero(view.scatter.opacities) == len(state.scales)
    assert "MSE =" in view.fit_text.text and "MAE =" in view.fit_text.text
    x0, x1, y0, y1 = view.bounds
    assert np.all((vertices[:, 0] >= x0) & (vertices[:, 0] <= x1))
    assert np.all((vertices[:, 1] >= y0) & (vertices[:, 1] <= y1))
    assert np.isfinite([view.fit_line.start, view.fit_line.end]).all()
    for value in np.random.default_rng(15).uniform(.1, .5, 140):
        state.append(value)
    view.update()
    assert view.scatter_capacity >= len(state.scales)
    assert np.count_nonzero(view.scatter.opacities) == len(state.scales)


def test_l1_recovers_line_despite_outlier():
    from tcipa_psychopy.hurst_monitor import fit_l1
    xs = np.arange(8, dtype=float)
    ys = .7 * xs + .2
    ys[-1] += 10
    slope, intercept = fit_l1(xs, ys, np.ones(8))
    np.testing.assert_allclose([slope, intercept], [.7, .2], atol=1e-8)
    l2 = np.polyfit(xs, ys, 1)
    assert np.mean(np.abs(ys - (slope * xs + intercept))) < np.mean(np.abs(ys - np.polyval(l2, xs)))


def test_l1_state_reports_unweighted_scatter_losses():
    from tcipa_psychopy.hurst_monitor import fit_l1
    state = HurstState("L1")
    for value in np.random.default_rng(10).uniform(.1, 2, 65):
        state.append(value)
        if state.fit is None:
            continue
        xs, ys = np.asarray(state.log_scales), np.asarray(state.log_statistics)
        weights = (np.bincount(np.linspace(0, len(xs) - 1, 50, dtype=int), minlength=len(xs))
                   if len(xs) < 50 else np.ones(len(xs)))
        slope, intercept = fit_l1(xs, ys, weights)
        residuals = ys - (slope * xs + intercept)
        np.testing.assert_allclose(state.fit[:2], [slope, intercept])
        np.testing.assert_allclose([state.mse, state.mae],
                                   [np.mean(residuals**2), np.mean(np.abs(residuals))])
        # Check the solver's optimality independently against every line through
        # two observed points (an optimum of two-parameter LAD occurs there).
        candidates = []
        for i in range(len(xs)):
            for j in range(i):
                a = (ys[i] - ys[j]) / (xs[i] - xs[j])
                b = ys[i] - a * xs[i]
                candidates.append(np.sum(weights * np.abs(ys - a * xs - b)))
        assert np.sum(weights * np.abs(residuals)) <= min(candidates) + 1e-7


def test_fit_method_config_default_validation_and_roundtrip(tmp_path):
    import pytest
    from tcipa_psychopy.config import SessionConfig
    assert SessionConfig().hurst_fit_method == "L2"
    path = tmp_path / "config.ini"
    path.write_text("[General]\nTIME=900\n", encoding="utf-8")
    assert SessionConfig.from_legacy_ini(path).hurst_fit_method == "L2"
    for method in ("L1", "L2"):
        SessionConfig(hurst_fit_method=method).save_ini(path)
        assert SessionConfig.from_legacy_ini(path).hurst_fit_method == method
    with pytest.raises(ValueError, match="hurst_fit_method"):
        SessionConfig(hurst_fit_method="invalid").validate()


def test_engine_uses_selected_fit_method(tmp_path):
    from tcipa_psychopy.config import SessionConfig
    from tcipa_psychopy.engine import ExperimentEngine
    from tcipa_psychopy.models import Participant
    from tcipa_psychopy.storage import LocalSessionWriter
    participant = Participant("l1")
    config = SessionConfig(hurst_fit_method="L1", monitor_enabled=True)
    engine = ExperimentEngine(config, participant, LocalSessionWriter(tmp_path, participant, {}), lambda: 0)
    assert engine.hurst_state.fit_method == "L1"


def test_disabled_monitor_skips_calculation_and_still_saves_trials(tmp_path):
    import csv
    from tcipa_psychopy.config import SessionConfig
    from tcipa_psychopy.engine import ExperimentEngine
    from tcipa_psychopy.models import Participant
    from tcipa_psychopy.storage import LocalSessionWriter

    participant = Participant("no-monitor")
    config = SessionConfig()
    assert not config.monitor_enabled
    path = tmp_path / "config.ini"
    config.save_ini(path)
    assert not SessionConfig.from_legacy_ini(path).monitor_enabled
    SessionConfig(monitor_enabled=True).save_ini(path)
    assert SessionConfig.from_legacy_ini(path).monitor_enabled
    writer = LocalSessionWriter(tmp_path, participant, {})
    engine = ExperimentEngine(config, participant, writer, lambda: 0)
    engine.prepare()
    engine.begin()
    engine.presented()
    assert engine.record_response("I", .2) is not None
    assert engine.hurst_state.count == 0
    with writer.trials_path.open(encoding="utf-8", newline="") as handle:
        assert len(list(csv.DictReader(handle))) == 1


def test_monitor_window_refresh_and_manual_close(monkeypatch):
    from types import SimpleNamespace
    from tcipa_psychopy.hurst_monitor_view import HurstMonitorWindow
    monkeypatch.setattr("tcipa_psychopy.hurst_monitor_view.restore_window_context", lambda window: None)
    calls = []
    handlers = {}

    class Stimulus:
        def __init__(self, window, **kwargs):
            self.__dict__.update(kwargs)
        def draw(self):
            pass

    def make_window(**kwargs):
        assert kwargs["waitBlanking"] is False
        assert kwargs["allowGUI"] is True
        return SimpleNamespace(size=kwargs["size"],
            winHandle=SimpleNamespace(push_handlers=lambda **values: handlers.update(values),
                minimize=lambda: calls.append("minimize"), dispatch_events=lambda: None),
            flip=lambda: calls.append("flip"), close=lambda: calls.append("close"))

    visual = SimpleNamespace(Window=make_window, Line=Stimulus,
                             TextStim=Stimulus, ElementArrayStim=Stimulus)
    state = HurstState()
    monitor = HurstMonitorWindow(visual, state, {}, True)
    assert calls == ["flip", "minimize"]
    assert monitor.hidden
    for rt in [.1, .3, .2, .6]:
        state.append(rt)
        monitor.update()
    assert calls.count("flip") == 1
    handlers["on_show"]()
    monitor.poll_events()
    assert "m = 4" in monitor.view.summary.text
    assert calls.count("flip") == 2
    handlers["on_hide"]()
    state.append(.5)
    monitor.update()
    monitor.poll_events()
    assert calls.count("flip") == 2
    assert state.count == 5
    assert handlers["on_close"]() is True
    monitor.update()
    monitor.close()
    assert calls.count("close") == 1
    assert calls.count("flip") == 2


def test_monitor_lifecycle_starts_before_timer_and_closes_before_end_page(monkeypatch):
    from types import SimpleNamespace
    from tcipa_psychopy import experiment as module
    from tcipa_psychopy.config import SessionConfig
    calls = []
    state = HurstState()

    class Monitor:
        def __init__(self, visual, supplied_state, font, chinese):
            assert supplied_state is state
            calls.append("monitor-open")
        def close(self):
            calls.append("monitor-close")
        def poll_events(self):
            pass

    monkeypatch.setattr(module, "HurstMonitorWindow", Monitor)
    for started, fail, enabled in [(True, False, True), (False, False, True),
                                  (True, True, True), (True, False, False)]:
        calls.clear()
        app = module.PsychoPyExperiment.__new__(module.PsychoPyExperiment)
        app.config = SessionConfig(monitor_enabled=enabled)
        app.visual, app.text_font = object(), {}
        app.ui_font = SimpleNamespace(supports_chinese=True)
        ticks = iter([False, True])
        app.engine = SimpleNamespace(prepare=lambda: calls.append("prepare"),
            begin=lambda: calls.append("begin"), tick=lambda: next(ticks), hurst_state=state,
            fail=lambda: calls.append("failed"))
        app.window = SimpleNamespace(flip=lambda: None,
            winHandle=SimpleNamespace(activate=lambda: calls.append("activate-main")),
            close=lambda: calls.append("main-close"))
        def keys(names):
            if fail:
                raise RuntimeError("response error")
            return []
        app.keyboard = SimpleNamespace(get_keys=keys)
        app.writer = SimpleNamespace(update_metadata=lambda **kwargs: None)
        app._wait_for_start = lambda: started
        app._set_page = lambda page: None
        app._flip_for_response = lambda: None
        app._exit_clicked = lambda: False
        app._draw_page = lambda: None
        app._finish_report = lambda: (None, None, None, None)
        app._show_end_page = lambda *args: calls.append("end-page")
        if fail:
            import pytest
            with pytest.raises(RuntimeError, match="response error"):
                app.run()
        else:
            app.run()
        if started and enabled:
            assert calls.index("monitor-open") < calls.index("activate-main") < calls.index("begin")
            assert calls.index("monitor-close") < calls.index("end-page") < calls.index("main-close")
        else:
            assert "monitor-open" not in calls and "monitor-close" not in calls
        assert calls.count("main-close") == 1


def test_linux_restore_without_show_event_displays_accumulated_points(monkeypatch):
    from types import SimpleNamespace
    from tcipa_psychopy import hurst_monitor_view as module
    handlers, flips = {}, []
    cache = SimpleNamespace(currWindow="other-context")
    monkeypatch.setitem(__import__("sys").modules, "psychopy.visual", SimpleNamespace(globalVars=cache))
    monkeypatch.setattr(module.sys, "platform", "linux")

    class Stimulus:
        def __init__(self, window, **kwargs):
            self.__dict__.update(kwargs)
        def draw(self):
            pass

    handle = SimpleNamespace(_mapped=True,
        push_handlers=lambda **values: handlers.update(values),
        minimize=lambda: setattr(handle, "_mapped", False), dispatch_events=lambda: None)
    current = []
    window = SimpleNamespace(size=(520,850), winHandle=handle,
        flip=lambda: flips.append(True), close=lambda: None,
        _setCurrent=lambda: current.append(cache.currWindow))
    visual = SimpleNamespace(Window=lambda **kwargs: window, Line=Stimulus,
        TextStim=Stimulus, ElementArrayStim=Stimulus)
    state = HurstState()
    monitor = module.HurstMonitorWindow(visual,state,{},False)
    for rt in [.125,.3,.2,.45]:
        state.append(rt)
        monitor.update()
    assert state.count == 4
    assert len(flips) == 1
    handle._mapped = True
    handlers["on_expose"]()  # Window manager restores without on_show.
    monitor.poll_events()
    assert not monitor.hidden
    assert "m = 4" in monitor.view.summary.text
    assert np.count_nonzero(monitor.view.scatter.opacities) == 2
    assert len(flips) == 2
    assert current and all(value is None for value in current)
    # Actual native visibility wins over a stale hide callback.
    handlers["on_hide"]()
    monitor.poll_events()
    assert not monitor.hidden
    handle._mapped = False
    monitor.poll_events()
    state.append(.5)
    monitor.update()
    assert monitor.hidden
    assert len(flips) == 3
    monitor.close()


@pytest.mark.parametrize("platform", ["linux", "win32"])
def test_two_windows_preserve_response_clock_and_feed_monitor(tmp_path, monkeypatch, platform):
    import csv
    import sys
    from types import SimpleNamespace
    from tcipa_psychopy import hurst_monitor_view as module
    from tcipa_psychopy.config import SessionConfig
    from tcipa_psychopy.engine import ExperimentEngine
    from tcipa_psychopy.experiment import PsychoPyExperiment
    from tcipa_psychopy.keyboard_input import EventKeyboardInput
    from tcipa_psychopy.models import Participant
    from tcipa_psychopy.storage import LocalSessionWriter

    cache = SimpleNamespace(currWindow=None)
    monkeypatch.setitem(sys.modules,"psychopy.visual",SimpleNamespace(globalVars=cache))
    monkeypatch.setattr(module, "sys", SimpleNamespace(platform=platform))
    now, base, resets = [0.0], [0.0], []
    def reset():
        base[0]=now[0]
        resets.append(now[0])
    clock=SimpleNamespace(reset=reset,getTime=lambda: now[0]-base[0])
    events=SimpleNamespace(clearEvents=lambda **kwargs: None,
        getKeys=lambda **kwargs: [("j",kwargs["timeStamped"].getTime())])
    callbacks=[]
    def current():
        assert cache.currWindow is None
        cache.currWindow="main"
    def flip():
        assert cache.currWindow == "main"
        for callback in list(callbacks):
            callback()
        callbacks.clear()
    window=SimpleNamespace(_setCurrent=current,callOnFlip=callbacks.append,flip=flip)
    config=SessionConfig(monitor_enabled=True)
    participant=Participant("two-windows")
    writer=LocalSessionWriter(tmp_path,participant,{})
    engine=ExperimentEngine(config,participant,writer,lambda: now[0])
    engine.prepare()
    engine.begin()
    app=PsychoPyExperiment.__new__(PsychoPyExperiment)
    app.config,app.engine,app.window=config,engine,window
    app.keyboard=EventKeyboardInput(events,clock)
    app._draw_page=lambda: module.restore_window_context(window)
    app._set_page=lambda page: None
    updates=[]
    def monitor_update():
        updates.append(engine.hurst_state.count)
        cache.currWindow="monitor"
    app.hurst_monitor=SimpleNamespace(update=monitor_update)
    app.discarded_response_events=0
    app._flip_for_response()
    rts=[.125,.3,.2,.45]
    for rt in rts:
        now[0]+=rt
        app._handle_response_keys(app.keyboard.get_keys(["j","escape"]))
    assert updates == [1,2,3,4]
    assert len(resets) == 5  # Initial stimulus plus four subsequent targets.
    assert engine.hurst_state.count == 4
    assert len(engine.hurst_state.scales) == 2
    np.testing.assert_allclose(engine.hurst_state.mean,np.mean(rts))
    assert engine.hurst_state.fit is not None
    with writer.trials_path.open(encoding="utf-8",newline="") as handle:
        records=list(csv.DictReader(handle))
    assert len(records) == 4
    np.testing.assert_allclose([float(row["flip_to_key_rt_seconds"]) for row in records],
                               [float(f"{rt:.2f}") for rt in rts])
