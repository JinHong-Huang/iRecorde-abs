import csv
import json
import shutil
from dataclasses import asdict
from datetime import datetime
from pathlib import Path

import numpy as np
import pytest

from tcipa_psychopy.config import SessionConfig
from tcipa_psychopy.engine import ExperimentEngine
from tcipa_psychopy.experiment import mode_config
from tcipa_psychopy.hurst_monitor import HurstState
from tcipa_psychopy.local_relay import StudentPublisher, TeacherReceiver
from tcipa_psychopy.models import Participant
from tcipa_psychopy.storage import LocalSessionWriter


def collect(root, relay, student='synthetic-A', status='completed', method='L2', count=12):
    config = mode_config(SessionConfig(monitor_enabled=True, hurst_fit_method=method), 'student')
    participant = Participant(student, '合成数据 ' + student)
    writer = LocalSessionWriter(root, participant, {'config': asdict(config), 'local_relay': str(relay.resolve()),
        'session_created_wall_time': datetime.now().astimezone().isoformat()})
    engine = ExperimentEngine(config, participant, writer, lambda: 0)
    engine.prepare()
    engine.begin()
    for i in range(count):
        engine.presented()
        engine.record_response('I', [.125, .34, .231, .55, .89][i % 5])
    assert engine.hurst_state.count == 0
    if status == 'completed':
        engine.tick(config.duration_seconds)
    elif status == 'aborted':
        engine.abort()
    elif status == 'failed':
        engine.fail()
    return writer


def test_multiple_repeat_sessions_duplicates_restart_and_privacy(tmp_path):
    raw, relay, received = [tmp_path / n for n in ('raw', 'relay', 'received')]
    writers = [collect(raw, relay, s) for s in ['synthetic-A', 'synthetic-B', 'synthetic-A']]
    publisher = StudentPublisher(raw, relay)
    publisher.poll()
    receiver = TeacherReceiver(relay, received)
    for _ in range(3):
        receiver.poll()
    assert len(receiver.sessions) == 3
    assert [r['count'] for r in receiver.get_snapshot()] == [12] * 3
    original = next(relay.glob('*/*trial.json'))
    shutil.copy(original, original.with_name('duplicate.json'))
    receiver.poll()
    restarted = TeacherReceiver(relay, received)
    restarted.poll()
    assert sorted((r['session_id'], r['count']) for r in restarted.get_snapshot()) == sorted((r['session_id'], r['count']) for r in receiver.get_snapshot())
    payload = json.loads(original.read_text())
    assert not {'age', 'gender', 'vision', 'infection_history', 'identity_type'} & payload.keys()
    from tcipa_psychopy.local_relay import display_participant
    assert '110105' not in str(display_participant({'participant_id': '110105200001020037', 'name': '测试', 'identity_type': '身份证'}))


def test_delay_pause_resume_exact_orders(tmp_path, monkeypatch):
    relay = tmp_path / 'relay'
    writer = collect(tmp_path / 'raw', relay)
    StudentPublisher(tmp_path / 'raw', relay).poll()
    now = [0.]
    monkeypatch.setattr('tcipa_psychopy.local_relay.time.monotonic', lambda: now[0])
    receiver = TeacherReceiver(relay, tmp_path / 'received', delay=5)
    receiver.poll()
    assert not receiver.sessions
    now[0] = 10
    receiver.paused = True
    receiver.poll()
    assert not receiver.sessions
    receiver.paused = False
    receiver.poll()
    with writer.trials_path.open() as handle:
        orders = [int(r['order']) for r in csv.DictReader(handle)]
    assert sorted(next(iter(receiver.sessions.values()))['trials']) == orders


def test_partial_corrupt_conflicting_and_end_states(tmp_path):
    relay = tmp_path / 'relay'
    writers = [collect(tmp_path / 'raw', relay, status=s) for s in ['completed', 'aborted', 'running', 'failed']]
    StudentPublisher(tmp_path / 'raw', relay).poll()
    session = next(relay.iterdir())
    (session / 'unpublished.json.tmp').write_text('{')
    (session / 'corrupt.json').write_text('{')
    receiver = TeacherReceiver(relay, tmp_path / 'received')
    receiver.poll()
    assert len(receiver.errors) == 1
    assert {r['status'] for r in receiver.get_snapshot()} == {'正常结束', '已中止', '正在采集', '异常结束'}
    unfinished = next(s for s in receiver.sessions.values() if not s['end'])
    unfinished['last_received'] = 0
    receiver.poll()
    assert any('长时间未收到' in r['status'] for r in receiver.get_snapshot())
    original = next(relay.glob('*/*trial.json'))
    altered = json.loads(original.read_text())
    altered['rt'] += 1
    (session / 'conflict.json').write_text(json.dumps(altered))
    receiver.poll()
    assert len(receiver.errors) == 2
    assert all(r['count'] == 12 for r in receiver.get_snapshot())


def test_failed_write_retry_preserves_raw(tmp_path, monkeypatch):
    relay = tmp_path / 'relay'
    writer = collect(tmp_path / 'raw', relay)
    before = writer.trials_path.read_bytes()
    publisher = StudentPublisher(tmp_path / 'raw', relay)
    import tcipa_psychopy.local_relay as module
    real = module.atomic_json
    def fail(*args):
        raise OSError('synthetic permission failure')
    monkeypatch.setattr(module, 'atomic_json', fail)
    publisher.poll()
    assert publisher.error and not publisher.sent
    assert '异常' in next(iter(publisher.status.values()))
    assert writer.trials_path.read_bytes() == before
    monkeypatch.setattr(module, 'atomic_json', real)
    publisher.poll()
    assert not publisher.error
    receiver = TeacherReceiver(relay, tmp_path / 'received')
    receiver.poll()
    assert receiver.get_snapshot()[0]['count'] == 12


@pytest.mark.parametrize('method', ['L1', 'L2'])
def test_monitor_toggle_and_direct_algorithm(tmp_path, method):
    raw, relay = tmp_path / 'raw', tmp_path / 'relay'
    writer = collect(raw, relay, method=method, status='running', count=8)
    publisher = StudentPublisher(raw, relay)
    publisher.poll()
    receiver = TeacherReceiver(relay, tmp_path / 'received')
    receiver.poll()
    assert receiver.get_snapshot()[0]['calculated'] == 0
    receiver.monitor_enabled = True
    receiver.poll()
    session = next(iter(receiver.sessions.values()))
    state = session['state']
    reference = HurstState(method)
    for trial in sorted(session['trials'].values(), key=lambda t: t['order']):
        reference.append(trial['rt'])
    np.testing.assert_allclose(state.fit, reference.fit)
    receiver.monitor_enabled = False
    # Append another real canonical row while monitoring is off.
    with writer.trials_path.open() as handle:
        row = list(csv.DictReader(handle))[-1]
    row['order'] = 9
    row['flip_to_key_rt_seconds'] = '.42'
    with writer.trials_path.open('a', newline='') as handle:
        csv.DictWriter(handle, fieldnames=writer.fieldnames).writerow(row)
    publisher.poll()
    receiver.poll()
    assert state.count == 8 and receiver.get_snapshot()[0]['count'] == 9
    receiver.monitor_enabled = True
    receiver.poll()
    reference.append(.42)
    receiver.poll()
    assert state.count == 9
    np.testing.assert_allclose(state.fit, reference.fit)
    np.testing.assert_allclose([state.mse, state.mae], [reference.mse, reference.mae])
    assert state.log_statistics == reference.log_statistics


def test_student_forces_monitor_off_before_gui(monkeypatch):
    import sys
    from types import SimpleNamespace
    from tcipa_psychopy import experiment as module
    def no_monitor(*args, **kwargs):
        pytest.fail('student instantiated a monitor')
    monkeypatch.setattr(module, 'HurstMonitorWindow', no_monitor)
    app = module.PsychoPyExperiment.__new__(module.PsychoPyExperiment)
    app.config = mode_config(SessionConfig(monitor_enabled=True), 'student')
    app.engine = SimpleNamespace(prepare=lambda: None, begin=lambda: None, tick=lambda: True)
    app.window = SimpleNamespace(close=lambda: None)
    app._wait_for_start = lambda: True
    app._set_page = lambda page: None
    app._flip_for_response = lambda: None
    app._finish_report = lambda: (None, None, None, None)
    app._show_end_page = lambda *args: None
    app.run()


def test_unterminated_raw_row_waits_for_newline(tmp_path):
    relay = tmp_path / 'relay'
    writer = collect(tmp_path / 'raw', relay, status='running', count=2)
    data = writer.trials_path.read_bytes()
    writer.trials_path.write_bytes(data.rstrip(b'\r\n'))
    publisher = StudentPublisher(tmp_path / 'raw', relay)
    publisher.poll()
    assert len(list(relay.glob('*/*trial.json'))) == 1
    writer.trials_path.write_bytes(data)
    publisher.poll()
    assert len(list(relay.glob('*/*trial.json'))) == 2


def test_restart_restores_without_relay_and_receive_disk_failure_retries(tmp_path, monkeypatch):
    import tcipa_psychopy.local_relay as module
    relay, raw = tmp_path / 'relay', tmp_path / 'raw'
    collect(raw, relay)
    # A fresh publisher recovers the outbox from original files.
    StudentPublisher(raw, relay).poll()
    receiver = TeacherReceiver(relay, tmp_path / 'received')
    real = module.atomic_json
    monkeypatch.setattr(module, 'atomic_json', lambda *args: (_ for _ in ()).throw(OSError('disk unavailable')))
    receiver.poll()
    assert not receiver.sessions and receiver.errors
    monkeypatch.setattr(module, 'atomic_json', real)
    receiver.poll()
    assert receiver.get_snapshot()[0]['count'] == 12
    shutil.rmtree(relay)
    restored = TeacherReceiver(relay, tmp_path / 'received')
    restored.poll()
    assert restored.get_snapshot()[0]['count'] == 12
    assert restored.get_snapshot()[0]['status'] == '正常结束'


def test_out_of_order_waits_for_contiguous_prefix(tmp_path):
    relay = tmp_path / 'relay'
    collect(tmp_path / 'raw', relay, count=5)
    StudentPublisher(tmp_path / 'raw', relay).poll()
    first = next(relay.glob('*/000000001-trial.json'))
    saved = first.read_bytes()
    first.unlink()
    receiver = TeacherReceiver(relay, tmp_path / 'received')
    receiver.monitor_enabled = True
    receiver.poll()
    row = receiver.get_snapshot()[0]
    assert row['count'] == 4 and row['calculated'] == 0 and row['status'] == '等待缺失试次'
    first.write_bytes(saved)
    receiver.poll()
    row = receiver.get_snapshot()[0]
    assert row['count'] == row['calculated'] == 5 and row['status'] == '正常结束'


def test_cli_routes_teacher_without_participant_and_student_disables_monitor(monkeypatch, tmp_path):
    from tcipa_psychopy import __main__ as cli
    import tcipa_psychopy.teacher_view as teacher
    monkeypatch.setattr(teacher, 'run_teacher', lambda *args: 17)
    monkeypatch.setattr(cli, 'setup_flow', lambda *args: pytest.fail('teacher opened participant form'))
    assert cli.main(['--mode', 'teacher']) == 17
    calls = []
    monkeypatch.setattr(cli, 'run_session', lambda config, participant, **kwargs: (calls.append((config, kwargs)) or (None, None, None)))
    config = tmp_path / 'config.ini'
    SessionConfig(monitor_enabled=True).save_ini(config)
    assert cli.main(['--mode', 'student', '--config', str(config), '--participant-id', 'S001', '--name', '合成测试']) == 0
    assert calls[0][0].monitor_enabled is False
    assert calls[0][1]['mode'] == 'student'
