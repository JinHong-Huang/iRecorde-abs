"""Desktop integration check: OS-generated XSendEvent keys, real PsychoPy and real storage.
All participant identities and keyboard actions in the output are synthetic test data.
"""
import faulthandler
faulthandler.dump_traceback_later(90, exit=True)
import csv
import json
import math
from pathlib import Path
import sys
import threading
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from Xlib import X, XK, display, protocol
from tcipa_psychopy import experiment
from tcipa_psychopy.config import SessionConfig
from tcipa_psychopy.models import Participant, SessionState
from tcipa_psychopy.network import NetworkConfig
from tcipa_psychopy.preflight import check_environment
from tcipa_psychopy.session_tools import audit_session
from tcipa_psychopy.local_relay import TeacherReceiver, StudentPublisher
from tcipa_psychopy.hurst_monitor import HurstState

if len(sys.argv) != 2:
    raise SystemExit("Usage: .venv-psychopy/bin/python tools/check_keyboard_runtime.py /path/to/new-output-directory")
OUT = Path(sys.argv[1]).resolve()
OUT.mkdir(parents=True, exist_ok=False)
DATA = OUT / 'student-originals'
DATA.mkdir()
RELAY = OUT / 'relay'
RECEIVED = OUT / 'teacher-received'
experiment.DATA_DIR = DATA
report = {'synthetic_data': True, 'input_source': 'X11 XSendEvent OS keyboard events; not manual physical key presses',
          'scope': 'Real PsychoPy rendering, event backend, session engine, filesystem writes and local relay',
          'limitations': ['Does not calibrate physical keyboard latency or display timing', 'Short desktop integration run, not full-duration stability acceptance'],
          'sessions': []}

def wait_for(predicate, seconds=8):
    until = time.monotonic() + seconds
    while time.monotonic() < until:
        if predicate():
            return
        time.sleep(.01)
    raise AssertionError('Timed out waiting for runtime state / key response')


def session(mode, method, status, monitor):
    faulthandler.dump_traceback_later(180, exit=True)
    cfg = SessionConfig(rows=4, columns=10, duration_seconds=75 if status == 'completed' else 150,
                        seed=123, input_mode='KEYBOARD', hurst_fit_method=method, monitor_enabled=monitor)
    pid = f'SYNTHETIC-{mode}-{method}-{status}'
    print('CREATING', mode, flush=True)
    app = experiment.PsychoPyExperiment(cfg, Participant(pid, name='Synthetic keyboard validation', age=18),
                                      check_environment(), network_config=NetworkConfig(), mode=mode, relay_dir=RELAY)
    print('CREATED', mode, flush=True)
    app.window.winHandle.activate()
    stopped, errors = threading.Event(), []
    sequence = list('jkl' * 15)
    sent = []
    def drive():
        connection = None
        try:
            connection = display.Display()
            native = connection.create_resource_object('window', int(app.window.winHandle._window))
            native.set_input_focus(X.RevertToParent, X.CurrentTime)
            connection.sync()
            def press(key):
                code = connection.keysym_to_keycode(XK.string_to_keysym(key))
                assert code
                fields = dict(time=X.CurrentTime, root=connection.screen().root, window=native,
                              child=X.NONE, root_x=10, root_y=10, event_x=10, event_y=10,
                              state=0, detail=code, same_screen=1)
                native.send_event(protocol.event.KeyPress(**fields), event_mask=X.KeyPressMask)
                connection.sync()
                time.sleep(.02)
                native.send_event(protocol.event.KeyRelease(**fields), event_mask=X.KeyReleaseMask)
                connection.sync()
            wait_for(lambda: app.engine.state == SessionState.INSTRUCTIONS)
            time.sleep(.5)
            press('space')
            wait_for(lambda: app.engine.state == SessionState.WAIT_RESPONSE)
            for order, key in enumerate(sequence, 1):
                wait_for(lambda: app.engine.state == SessionState.WAIT_RESPONSE)
                time.sleep(.10 + (order % 4) * .025)
                press(key)
                sent.append(key)
                wait_for(lambda: app.engine.order == order)
            wait_for(lambda: app.engine.state == SessionState.WAIT_RESPONSE)
            if status == 'aborted':
                time.sleep(.2)
                press('Escape')
            wait_for(lambda: app.engine.is_finished, seconds=90)
            # Exercise the real end page. Repeat Return after it clears its event queue.
            while not stopped.wait(.3):
                press('Return')
        except BaseException as exc:
            errors.append(repr(exc))
            print('DRIVER ERROR', repr(exc), flush=True)
            if connection is not None:
                for _ in range(4):
                    try:
                        press('Escape')
                        time.sleep(.3)
                    except Exception:
                        break
        finally:
            if connection is not None:
                connection.close()
    thread = threading.Thread(target=drive, daemon=True)
    thread.start()
    try:
        app.run()
    finally:
        stopped.set()
        thread.join(3)
    assert not errors, errors
    audit = audit_session(app.writer.metadata_path)
    assert audit['consistent'], audit
    assert audit['status'] == status, audit
    with app.writer.trials_path.open(newline='', encoding='utf-8') as f:
        rows = list(csv.DictReader(f))
    assert len(rows) == len(sequence) == len(sent), (len(rows), len(sent))
    assert [r['real_decision'] for r in rows] == [{'j':'I','k':'Y','l':'N'}[k] for k in sequence]
    assert [int(r['order']) for r in rows] == list(range(1, 46))
    assert {int(r['page']) for r in rows} == {1, 2}
    assert all(math.isfinite(float(r['flip_to_key_rt_seconds'])) and 0 < float(r['flip_to_key_rt_seconds']) < 3 for r in rows)
    metadata = json.loads(app.writer.metadata_path.read_text())
    assert metadata['keyboard_backend'] == 'event-direct'
    assert metadata['discarded_response_events'] == 0
    if mode == 'student':
        assert not app.config.monitor_enabled and app.hurst_monitor is None
        publisher = StudentPublisher(DATA, RELAY)
        publisher.poll()
        assert not publisher.error, publisher.error
    result = {'participant_id': pid, 'session_id': metadata['session_id'], 'mode': mode, 'fit_method': method,
              'requested_monitor': monitor, 'effective_monitor': app.config.monitor_enabled,
              'os_keys': ''.join(sequence), 'expected_decisions': 'IYN' * 15,
              'count': len(rows), 'pages': 2, 'metadata': str(app.writer.metadata_path.relative_to(OUT)),
              'audit': audit, 'rt_min': min(float(r['flip_to_key_rt_seconds']) for r in rows),
              'rt_max': max(float(r['flip_to_key_rt_seconds']) for r in rows)}
    report['sessions'].append(result)
    (OUT / 'report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2))
    print('SESSION OK', mode, method, status, len(rows), flush=True)

session('standalone', 'L2', 'aborted', True)
session('student', 'L2', 'completed', True)
session('student', 'L1', 'aborted', True)
receiver = TeacherReceiver(RELAY, RECEIVED)
receiver.monitor_enabled = True
receiver.poll()
for _ in range(3):
    receiver.poll()
assert not receiver.error and not receiver.errors, (receiver.error, receiver.errors)
for result in report['sessions']:
    if result['mode'] != 'student':
        continue
    sid = result['session_id']
    session_data = receiver.sessions[sid]
    metadata = json.loads((OUT / result['metadata']).read_text())
    with (DATA / metadata['files']['trials']).open(newline='', encoding='utf-8') as f:
        rows = list(csv.DictReader(f))
    assert sorted(session_data['trials']) == list(range(1, 46))
    for row in rows:
        trial = session_data['trials'][int(row['order'])]
        assert trial['rt'] == float(row['flip_to_key_rt_seconds'])
        assert trial['correct'] == (row['correctness'] == 'True')
    assert session_data['end']['status'] == result['audit']['status']
    expected = HurstState(result['fit_method'])
    for row in rows:
        expected.append(float(row['flip_to_key_rt_seconds']))
    actual = session_data['state']
    assert actual.count == 45
    assert actual.fit == expected.fit and actual.mse == expected.mse and actual.mae == expected.mae
    result['teacher_match'] = True
restored = TeacherReceiver(RELAY, RECEIVED)
restored.monitor_enabled = True
restored.poll()
assert sorted((s['session_id'], s['count']) for s in restored.get_snapshot()) == sorted((s['session_id'], s['count']) for s in receiver.get_snapshot())
report['teacher_restart_and_deduplication'] = 'passed'
report['teacher_snapshot'] = receiver.get_snapshot()
report['passed'] = True
(OUT / 'report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2))
faulthandler.cancel_dump_traceback_later()
print('ALL DESKTOP KEYBOARD / STORAGE / RELAY CHECKS PASSED', flush=True)
