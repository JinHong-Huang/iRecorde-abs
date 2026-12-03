import csv
import json
from dataclasses import asdict
from urllib.error import HTTPError, URLError

import pytest

from tcipa_psychopy.config import SessionConfig
from tcipa_psychopy.engine import ExperimentEngine
from tcipa_psychopy.models import Participant
from tcipa_psychopy.network import NetworkConfig, upload_files
from tcipa_psychopy.paths import SYMBOL_TABLE, SYMBOL_TYPES
from tcipa_psychopy.storage import LocalSessionWriter


@pytest.mark.parametrize("kind", SYMBOL_TYPES)
@pytest.mark.parametrize("difficulty", ["EASY", "HARD"])
@pytest.mark.parametrize("source", ["SIMULATOR", "EXAMINE"])
@pytest.mark.parametrize("shape", [(4, 10), (10, 25)])
@pytest.mark.parametrize("count", [3, 4, 5, 6, 7, 8])
def test_configuration_matrix(tmp_path, kind, difficulty, source, shape, count):
    config = SessionConfig(rows=shape[0], columns=shape[1], symbol_type=kind,
                           difficulty=difficulty, sequence_source=source, figure_count=count, seed=123)
    writer = LocalSessionWriter(tmp_path, Participant("regression"), {"config": asdict(config)})
    engine = ExperimentEngine(config, Participant("regression"), writer, lambda: 0)
    engine.prepare()
    page = engine.begin()
    assert len(page.symbols) == shape[0] * shape[1]
    assert set(page.symbols) <= set(range(count)) | {8, 9}
    engine.presented()
    engine.record_response("Y", .125, now=.2)
    engine.abort()
    assert json.loads(writer.metadata_path.read_text(encoding="utf-8"))["status"] == "aborted"


@pytest.mark.parametrize("source", ["SIMULATOR", "EXAMINE"])
@pytest.mark.parametrize("ending", ["completed", "aborted", "failed"])
def test_500_responses_pages_and_dual_csv(tmp_path, source, ending):
    config = SessionConfig(rows=10, columns=25, sequence_source=source, seed=42, duration_seconds=1800)
    writer = LocalSessionWriter(tmp_path, Participant("stress"), {"config": asdict(config)})
    clock = [0.0]
    engine = ExperimentEngine(config, Participant("stress"), writer, lambda: clock[0])
    engine.prepare()
    engine.begin()
    expected = []
    for index in range(500):
        engine.presented()
        clock[0] += .1
        decision = ("I", "Y", "N")[index % 3]
        expected.append(decision)
        engine.record_response(decision, .05)
    assert engine.page_count == 3 and not engine.is_finished
    if ending == "completed":
        clock[0] = 1800
        engine.tick()
    else:
        getattr(engine, "abort" if ending == "aborted" else "fail")()
    engine.tick()
    engine.abort()
    with writer.trials_path.open(encoding="utf-8", newline="") as handle:
        trials = list(csv.DictReader(handle))
    with writer.compatibility_path.open(encoding="utf-8", newline="") as handle:
        for _ in range(4):
            next(handle)
        legacy = list(csv.DictReader(handle))
    assert len(trials) == len(legacy) == 500
    assert [row["real_decision"] for row in trials] == expected
    for index, (trial, old) in enumerate(zip(trials, legacy), 1):
        assert trial["order"] == old["order"] == str(index)
        assert trial["ideal_decision"] == old["IdealDecision"]
        assert trial["real_decision"] == old["RealDecision"]
        assert trial["figure"] == old["FigNum"]
        assert trial["legacy_interval_seconds"] == old["time"]
        assert (trial["correctness"] == "True") == (old["correctness"] == "T")
    metadata = json.loads(writer.metadata_path.read_text(encoding="utf-8"))
    assert metadata["status"] == ending
    assert metadata["summary"]["response_count"] == 500


@pytest.mark.parametrize("error, retryable", [
    (TimeoutError("timeout"), True), (URLError("offline"), True),
    (HTTPError("https://example.test", 401, "unauthorized", {}, None), False),
    (HTTPError("https://example.test", 403, "forbidden", {}, None), False),
    (HTTPError("https://example.test", 503, "unavailable", {}, None), True),
])
def test_upload_faults_preserve_local_data(tmp_path, monkeypatch, error, retryable):
    path = tmp_path / "trial.csv"
    path.write_bytes(b"saved-local-data")
    def fail(*args, **kwargs):
        raise error
    monkeypatch.setattr("tcipa_psychopy.network.urlopen", fail)
    result = upload_files(NetworkConfig(upload_url="https://example.test"), [path])
    assert result.status == "failed" and result.retryable is retryable
    assert path.read_bytes() == b"saved-local-data"


def test_upload_success(tmp_path, monkeypatch):
    from contextlib import nullcontext
    from types import SimpleNamespace
    path = tmp_path / "trial.csv"
    path.write_bytes(b"saved")
    requests = []
    def accept(request, timeout):
        requests.append(request)
        return nullcontext(SimpleNamespace(status=201))
    monkeypatch.setattr("tcipa_psychopy.network.urlopen", accept)
    assert upload_files(NetworkConfig(upload_url="https://example.test"), [path]).status == "completed"
    assert requests[0].method == "PUT" and requests[0].data == b"saved"


def test_independent_symbol_table():
    from tcipa_psychopy.paths import PROJECT_ROOT
    assert SYMBOL_TABLE.parent == PROJECT_ROOT


def test_corrupt_configuration_rejected(tmp_path):
    path = tmp_path / "config.ini"
    path.write_text("[General]\nROW_VALUE=broken", encoding="utf-8")
    with pytest.raises(ValueError):
        SessionConfig.from_legacy_ini(path)


def test_unwritable_storage_reports_error(tmp_path, monkeypatch):
    def denied(*args, **kwargs):
        raise PermissionError("disk is not writable")
    monkeypatch.setattr(LocalSessionWriter, "_write_header", denied)
    with pytest.raises(PermissionError):
        LocalSessionWriter(tmp_path, Participant("disk"), {})


def test_process_exit_keeps_flushed_data_and_audit_detects_interruption(tmp_path):
    import subprocess
    import sys
    from tcipa_psychopy.paths import PROJECT_ROOT
    from tcipa_psychopy.session_tools import audit_session
    script = '''
import os, sys
from pathlib import Path
from tcipa_psychopy.config import SessionConfig
from tcipa_psychopy.models import Participant
from tcipa_psychopy.storage import LocalSessionWriter
from tcipa_psychopy.engine import ExperimentEngine
config = SessionConfig(seed=1)
writer = LocalSessionWriter(Path(sys.argv[1]), Participant("crash"), {"config": config.__dict__})
engine = ExperimentEngine(config, Participant("crash"), writer, lambda: 0)
engine.prepare()
engine.begin()
engine.presented()
engine.record_response("I", .1)
os._exit(17)
'''
    result = subprocess.run([sys.executable, "-c", script, str(tmp_path)], cwd=PROJECT_ROOT)
    assert result.returncode == 17
    report = audit_session(next(tmp_path.glob("*-metadata.json")))
    assert report["trial_count"] == report["compatibility_count"] == 1
    assert report["status"] == "running" and not report["consistent"]


def test_audit_detects_torn_dual_write(tmp_path):
    from tcipa_psychopy.session_tools import audit_session
    config = SessionConfig(seed=1)
    writer = LocalSessionWriter(tmp_path, Participant("audit"), {"config": asdict(config)})
    engine = ExperimentEngine(config, Participant("audit"), writer, lambda: 0)
    engine.prepare()
    engine.begin()
    engine.presented()
    engine.record_response("I", .1)
    engine.abort()
    assert audit_session(writer.metadata_path)["consistent"]
    with writer.compatibility_path.open("a", encoding="utf-8") as handle:
        handle.write("2,I,I,T,0.10,0\n")
    assert not audit_session(writer.metadata_path)["consistent"]


def test_window_closes_even_if_final_report_fails():
    from types import SimpleNamespace
    from tcipa_psychopy.experiment import PsychoPyExperiment
    experiment = PsychoPyExperiment.__new__(PsychoPyExperiment)
    experiment.engine = SimpleNamespace(prepare=lambda: None, tick=lambda: True)
    experiment._wait_for_start = lambda: False
    closed = []
    experiment.window = SimpleNamespace(close=lambda: closed.append(True))
    def fail():
        raise OSError("report failed")
    experiment._finish_report = fail
    with pytest.raises(OSError, match="report failed"):
        experiment.run()
    assert closed == [True]


def test_missing_resource_is_detected(tmp_path, monkeypatch):
    from tcipa_psychopy import preflight
    missing = tmp_path / "missing.png"
    monkeypatch.setattr(preflight, "RULE_IMAGE", missing)
    assert missing in preflight.check_resources()


def test_runtime_source_does_not_import_pyqt5():
    import ast
    from tcipa_psychopy.paths import PROJECT_ROOT
    for path in (PROJECT_ROOT / "tcipa_psychopy").glob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Import):
                assert all(not item.name.startswith("PyQt5") for item in node.names)
            elif isinstance(node, ast.ImportFrom):
                assert not (node.module or "").startswith("PyQt5")


def test_examine_pages_do_not_read_disk_during_session(tmp_path, monkeypatch):
    config = SessionConfig(rows=4, columns=10, sequence_source="EXAMINE", seed=1)
    writer = LocalSessionWriter(tmp_path, Participant("cache"), {"config": asdict(config)})
    engine = ExperimentEngine(config, Participant("cache"), writer, lambda: 0)
    engine.prepare()
    def unexpected_read(*args, **kwargs):
        raise AssertionError("Symbol table read during timed session")
    monkeypatch.setattr("tcipa_psychopy.engine.read_examine_sequence", unexpected_read)
    engine.begin()
    for _ in range(40):
        engine.presented()
        engine.record_response("I", .1)
    assert engine.page_count == 2
    engine.abort()


def test_batched_keys_cannot_be_assigned_to_unseen_targets():
    from types import SimpleNamespace
    from tcipa_psychopy.experiment import PsychoPyExperiment
    from tcipa_psychopy.keyboard_input import InputKey
    experiment = PsychoPyExperiment.__new__(PsychoPyExperiment)
    recorded, flipped = [], []
    experiment.discarded_response_events = 0
    experiment.engine = SimpleNamespace(
        record_response=lambda *args: recorded.append(args), is_finished=False, page=object(),
    )
    experiment._set_page = lambda page: None
    experiment._flip_for_response = lambda: flipped.append(True)
    experiment._handle_response_keys([InputKey("j", .1), InputKey("k", .11), InputKey("l", .12)])
    assert recorded == [("I", .1)]
    assert flipped == [True]
    assert experiment.discarded_response_events == 2


def test_escape_in_response_batch_aborts_without_recording():
    from types import SimpleNamespace
    from tcipa_psychopy.experiment import PsychoPyExperiment
    from tcipa_psychopy.keyboard_input import InputKey
    experiment = PsychoPyExperiment.__new__(PsychoPyExperiment)
    aborted = []
    experiment.engine = SimpleNamespace(abort=lambda: aborted.append(True))
    experiment._handle_response_keys([InputKey("j", .1), InputKey("escape", .2)])
    assert aborted == [True]


def test_waiting_refreshes_display_without_resetting_response_clock():
    from types import SimpleNamespace
    from tcipa_psychopy.experiment import PsychoPyExperiment
    experiment = PsychoPyExperiment.__new__(PsychoPyExperiment)
    experiment.config = SessionConfig()
    flips, resets = [], []
    ticks = iter([False, True])
    experiment.engine = SimpleNamespace(
        prepare=lambda: None, begin=lambda: object(), presented=lambda: None,
        tick=lambda: next(ticks),
    )
    experiment.window = SimpleNamespace(flip=lambda: flips.append(True), close=lambda: None)
    experiment.keyboard = SimpleNamespace(
        reset_on_flip=lambda window: resets.append(True), get_keys=lambda names: [],
    )
    experiment._wait_for_start = lambda: True
    experiment._open_hurst_monitor = lambda: None
    experiment._set_page = lambda page: None
    experiment._draw_page = lambda: None
    experiment._exit_clicked = lambda: False
    experiment._finish_report = lambda: (None, None, None, None)
    experiment._show_end_page = lambda *args: None
    experiment.run()
    assert len(flips) == 2 and len(resets) == 1
    assert experiment.window.recordFrameIntervals is False
