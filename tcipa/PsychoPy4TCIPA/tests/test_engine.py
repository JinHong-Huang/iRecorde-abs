import csv
import json

import pytest

from tcipa_psychopy.config import SessionConfig
from tcipa_psychopy.engine import ExperimentEngine
from tcipa_psychopy.models import Participant, SessionState
from tcipa_psychopy.storage import LocalSessionWriter


class FakeClock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now


def make_engine(tmp_path, **overrides):
    clock = FakeClock()
    config = SessionConfig(rows=4, columns=10, duration_seconds=300, seed=5, **overrides)
    writer = LocalSessionWriter(tmp_path, Participant("p01"), {"config": config.__dict__})
    engine = ExperimentEngine(config, Participant("p01"), writer, clock)
    engine.prepare()
    engine.begin()
    engine.presented()
    return engine, clock, writer


def test_completed_page_creates_next_page_until_time_expires(tmp_path):
    engine, clock, writer = make_engine(tmp_path)
    first_page = engine.page.number
    for _ in range(40):
        engine.record_response("I", .1, now=clock.now)
        if not engine.is_finished:
            engine.presented()
    assert engine.page.number == first_page + 1
    assert engine.state is SessionState.WAIT_RESPONSE
    with writer.trials_path.open(encoding="utf-8", newline="") as handle:
        assert len(list(csv.DictReader(handle))) == 40


def test_only_deadline_normally_completes_and_finalizes_once(tmp_path):
    engine, clock, writer = make_engine(tmp_path)
    clock.now = 300
    assert engine.tick()
    assert engine.state is SessionState.COMPLETED
    engine.tick()
    metadata = json.loads(writer.metadata_path.read_text(encoding="utf-8"))
    assert metadata["status"] == "completed"
    assert metadata["summary"]["response_count"] == 0


def test_escape_aborts_but_retains_already_appended_trial(tmp_path):
    engine, clock, writer = make_engine(tmp_path)
    engine.record_response("I", .2, now=clock.now)
    engine.abort()
    assert engine.state is SessionState.ABORTED
    with writer.trials_path.open(encoding="utf-8", newline="") as handle:
        assert len(list(csv.DictReader(handle))) == 1


@pytest.mark.parametrize("difficulty", ["EASY", "HARD"])
@pytest.mark.parametrize("source", ["SIMULATOR", "EXAMINE"])
def test_all_basic_mode_combinations_build_and_accept_a_response(tmp_path, difficulty, source):
    table = tmp_path / "symbols.txt"
    table.write_text(" ".join(str(value) for value in (list(range(10)) * 10)), encoding="utf-8")
    clock = FakeClock()
    config = SessionConfig(
        rows=4, columns=10, duration_seconds=300, seed=9, difficulty=difficulty, sequence_source=source,
    )
    writer = LocalSessionWriter(tmp_path, Participant("p02"), {"config": config.__dict__})
    engine = ExperimentEngine(config, Participant("p02"), writer, clock, examine_table=table)
    engine.prepare()
    page = engine.begin()
    engine.presented()
    engine.record_response("I", .1, now=clock.now)
    assert len(page.symbols) == 40
    assert engine.order == 1
    assert engine.state is SessionState.PRESENT_TARGET


@pytest.mark.parametrize("difficulty", ["EASY", "HARD"])
@pytest.mark.parametrize("source", ["SIMULATOR", "EXAMINE"])
def test_row_rules_remain_identical_to_first_page(tmp_path, difficulty, source):
    engine, clock, writer = make_engine(tmp_path, difficulty=difficulty, sequence_source=source)
    first_rules = engine.page.rules
    for _ in range(80):
        engine.record_response("I", .1, now=clock.now)
        engine.presented()
        assert engine.page.rules == first_rules
    assert engine.page_count == 3
    engine.abort()
