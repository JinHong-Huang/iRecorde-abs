"""Clearly synthetic multi-process local integration; never a human timing acceptance test.

Run: QT_QPA_PLATFORM=offscreen .venv-psychopy/bin/python tools/check_local_relay.py
Outputs are kept under data/relay-integration-* for inspection.
"""
import argparse
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
import subprocess
import sys
import time
import os
import secrets
import socket

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tcipa_psychopy.config import SessionConfig
from tcipa_psychopy.engine import ExperimentEngine
from tcipa_psychopy.local_relay import StudentPublisher, TeacherReceiver
from tcipa_psychopy.models import Participant
from tcipa_psychopy.paths import DATA_DIR
from tcipa_psychopy.storage import LocalSessionWriter


def student(root, student_id, transport=None):
    participant = Participant(student_id, 'SYNTHETIC ' + student_id)
    config = SessionConfig(monitor_enabled=False)
    writer = LocalSessionWriter(root / student_id, participant, {
        'config': asdict(config), 'local_relay': str((root / 'relay').resolve()),
        'relay_transport': transport.identity if transport else 'directory',
        'session_created_wall_time': datetime.now().astimezone().isoformat(), 'synthetic': True})
    engine = ExperimentEngine(config, participant, writer, lambda: 0)
    publisher = StudentPublisher(root / student_id, root / 'relay', transport).start()
    engine.prepare()
    engine.begin()
    for i in range(20):
        engine.presented()
        engine.record_response('I', [.12, .31, .52, .24][i % 4])
        time.sleep(.025)
    engine.abort() if student_id == 'SYNTHETIC-B' else engine.tick(config.duration_seconds)
    deadline = time.monotonic() + 15
    while (writer._metadata['session_id'], 'end', engine.order + 1) not in publisher.sent:
        if time.monotonic() > deadline:
            raise RuntimeError(publisher.error or 'publication timeout')
        time.sleep(.05)
    publisher.close()


def teacher_check(root, transport=None):
    receiver = TeacherReceiver(root / 'relay', root / 'received', delay=.4, transport=transport)
    receiver.paused = True
    receiver.poll()
    assert not receiver.sessions
    receiver.paused = False
    receiver.poll()
    assert not receiver.sessions
    time.sleep(.5)
    receiver.poll()
    assert len(receiver.sessions) == 2
    receiver.monitor_enabled = True
    receiver.poll()
    assert sorted(r['status'] for r in receiver.get_snapshot()) == ['已中止', '正常结束']
    assert all(r['count'] == r['calculated'] == 20 and r['fit'] for r in receiver.get_snapshot())
    # Persisted received events can be restored without downloading anything again.
    restarted = TeacherReceiver(root / 'empty-relay', root / 'received')
    restarted.poll()
    assert [r['count'] for r in restarted.get_snapshot()] == [20, 20]
    print('PASS: two independent synthetic students, delay, pause/resume, monitoring, restart; ' + str(root))
    if transport:
        transport.close()


def gui_check(root, transport=None):
    from PyQt6 import QtCore, QtWidgets
    from tcipa_psychopy.teacher_view import run_teacher
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    failures = []
    attempts = [0]
    def verify():
        try:
            window = next(w for w in app.topLevelWidgets() if w.windowTitle().startswith('TCIPA · 教师端'))
            attempts[0] += 1
            if window.table.rowCount() != 2 and attempts[0] < 15:
                QtCore.QTimer.singleShot(400, verify)
                return
            assert window.table.rowCount() == 2, (window.receiver.error, window.receiver.errors)
            window.table.selectRow(0)
            window.monitor.setChecked(True)
            window.pause.setChecked(True)
            window.pause.setChecked(False)
            def finish():
                try:
                    window.refresh()
                    assert all(r['calculated'] == 20 for r in window.receiver.get_snapshot())
                    window.grab().save(str(root / 'teacher.png'))
                    print('PASS: Qt teacher UI, two rows, selection, monitoring, pause/resume; screenshot saved')
                except Exception as exc:
                    failures.append(exc)
                finally:
                    window.close()
            QtCore.QTimer.singleShot(1500, finish)
        except Exception as exc:
            failures.append(exc)
            app.quit()
    QtCore.QTimer.singleShot(1800, verify)
    run_teacher(root / 'relay', root / 'received', transport=transport)
    if failures:
        raise failures[0]


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--student')
    parser.add_argument('--root', type=Path)
    parser.add_argument('--gui', action='store_true')
    parser.add_argument('--transport', choices=['directory', 'ftp'], default='directory')
    parser.add_argument('--ftp-port', type=int, default=2121)
    args = parser.parse_args()
    if args.student:
        if args.transport == 'ftp':
            from tcipa_psychopy.ftp_relay import FTPConfig, FTPRelay
            student(args.root, args.student, FTPRelay(FTPConfig.from_environment(args.ftp_port)))
        else:
            student(args.root, args.student)
    else:
        root = args.root or DATA_DIR / ('relay-integration-' + datetime.now().strftime('%Y%m%d-%H%M%S'))
        root = root.resolve()
        service = None
        env = dict(os.environ)
        extra = []
        def new_transport():
            return None
        if args.transport == 'ftp':
            from tcipa_psychopy.ftp_relay import FTPConfig, FTPRelay
            with socket.socket() as probe:
                probe.bind(('127.0.0.1', 0))
                port = probe.getsockname()[1]
            config = FTPConfig(port=port, password=secrets.token_urlsafe(24))
            env.update(TCIPA_FTP_USER=config.username, TCIPA_FTP_PASSWORD=config.password)
            service = subprocess.Popen([sys.executable, '-m', 'tcipa_psychopy', '--ftp-server',
                '--ftp-port', str(port), '--ftp-root', str(root / 'ftp-server')],
                env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            def new_transport():
                return FTPRelay(config)
            deadline = time.monotonic() + 8
            while True:
                assert service.poll() is None, 'FTP service failed to start'
                client = new_transport()
                try:
                    client.connect()
                    break
                except OSError:
                    if time.monotonic() > deadline:
                        service.terminate()
                        service.wait(timeout=5)
                        raise
                    time.sleep(.05)
                finally:
                    client.close()
            extra = ['--transport', 'ftp', '--ftp-port', str(port)]
        live = TeacherReceiver(root / 'relay', root / 'live-received', delay=.3, transport=new_transport())
        live.paused = True
        live.monitor_enabled = True
        live.start()
        children = [subprocess.Popen([sys.executable, __file__, '--student', s, '--root', str(root), *extra], env=env)
                    for s in ['SYNTHETIC-A', 'SYNTHETIC-B']]
        try:
            time.sleep(.4)
            assert not live.get_snapshot()
            live.paused = False
            assert all(p.wait(timeout=25) == 0 for p in children)
            deadline = time.monotonic() + 8
            while True:
                rows = live.get_snapshot()
                if len(rows) == 2 and all(r['count'] == r['calculated'] == 20 for r in rows):
                    break
                if time.monotonic() > deadline:
                    raise RuntimeError((live.error, live.errors, rows))
                time.sleep(.1)
            print('PASS: concurrent teacher receiving from two independent synthetic student processes')
            live.close()
            teacher_check(root, new_transport())
            if args.gui:
                gui_check(root, new_transport())
        finally:
            live.close()
            for child in children:
                if child.poll() is None:
                    child.terminate()
                    child.wait(timeout=5)
            if service:
                service.terminate()
                service.wait(timeout=5)
