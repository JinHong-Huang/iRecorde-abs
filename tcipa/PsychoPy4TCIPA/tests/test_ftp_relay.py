"""Behavior tests against an actual loopback FTP server in a separate process."""
import csv
import ftplib
import io
import json
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
import time
from dataclasses import replace

import numpy as np
import pytest

pytest.importorskip('pyftpdlib', reason='install requirements-ftp.txt to run FTP integration tests')

from tcipa_psychopy.ftp_relay import FTPConfig, FTPRelay
from tcipa_psychopy.hurst_monitor import HurstState
from tcipa_psychopy.local_relay import StudentPublisher, TeacherReceiver
from test_local_relay import collect


class ServerProcess:
    def __init__(self, root, host='127.0.0.1', bind_host='127.0.0.1', passive_ports=None):
        self.root = root
        while True:
            with socket.socket() as probe:
                probe.bind(('127.0.0.1', 0))
                port = probe.getsockname()[1]
            if not passive_ports or not passive_ports[0] <= port <= passive_ports[1]:
                break
        self.config = FTPConfig(port=port, password=secrets.token_urlsafe(24), timeout=.5,
                                host=host, bind_host=bind_host, passive_ports=passive_ports)
        self.process = None
        self.clients = []

    def start(self):
        env = {**os.environ, 'TCIPA_FTP_PASSWORD': self.config.password, 'TCIPA_FTP_USER': self.config.username}
        passive = (['--ftp-passive-ports', '%s-%s' % self.config.passive_ports]
                   if self.config.passive_ports else [])
        self.process = subprocess.Popen([sys.executable, '-m', 'tcipa_psychopy', '--ftp-server',
            '--ftp-root', str(self.root), '--ftp-port', str(self.config.port),
            '--ftp-bind', self.config.bind_host, *passive],
            env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        deadline = time.monotonic() + 8
        while True:
            assert self.process.poll() is None, 'FTP service exited before readiness'
            try:
                client = FTPRelay(self.config)
                client.connect()
                client.close()
                break
            except OSError:
                if time.monotonic() > deadline:
                    raise
                time.sleep(.05)
        return self

    def client(self):
        client = FTPRelay(self.config)
        self.clients.append(client)
        return client

    def stop(self):
        if self.process and self.process.poll() is None:
            self.process.terminate()
            self.process.wait(timeout=5)

    def close(self):
        for client in self.clients:
            client.close()
        self.stop()


@pytest.fixture
def server(tmp_path):
    server = ServerProcess(tmp_path / 'server-root')
    try:
        server.start()
        yield server
    finally:
        server.close()


def ftp_session(raw, server, student='synthetic-FTP', status='completed', method='L2'):
    writer = collect(raw, Path('/unused-directory'), student=student, status=status, method=method, count=6)
    writer.update_metadata(relay_transport=server.config.identity)
    return writer


def eventually(action, predicate, timeout=5):
    deadline = time.monotonic() + timeout
    while True:
        action()
        if predicate():
            return
        assert time.monotonic() < deadline, getattr(action.__self__, 'error', 'FTP retry timed out')
        time.sleep(.05)


def test_real_ftp_multiple_sessions_duplicates_corrupt_restart_and_hurst(server, tmp_path, monkeypatch):
    raw = tmp_path / 'raw'
    writers = [ftp_session(raw, server, status=s, method=m) for s, m in
               [('completed', 'L1'), ('aborted', 'L2'), ('running', 'L2')]]
    publisher = StudentPublisher(raw, transport=server.client())
    publisher.poll()
    assert not publisher.error
    transport = server.client()
    # Add duplicate and bad files using FTP, not by touching the server directory.
    remote = transport.connect()
    first_sid = writers[0]._metadata['session_id']
    data = io.BytesIO()
    remote.retrbinary(f'RETR /{first_sid}/000000001-trial.json', data.write)
    remote.storbinary(f'STOR /{first_sid}/duplicate.json', io.BytesIO(data.getvalue()))
    remote.storbinary(f'STOR /{first_sid}/bad.json', io.BytesIO(b'{'))
    remote.storbinary(f'STOR /{first_sid}/not-published.json.tmp', io.BytesIO(b'{'))
    # Teacher must never directly read the FTP root, even on the same machine.
    original_read = Path.open
    def guarded_open(path, *args, **kwargs):
        assert not path.is_relative_to(server.root), 'teacher bypassed FTP'
        return original_read(path, *args, **kwargs)
    monkeypatch.setattr(Path, 'open', guarded_open)
    receiver = TeacherReceiver(state_dir=tmp_path / 'received', transport=transport)
    receiver.monitor_enabled = True
    receiver.poll()
    for _ in range(2):
        receiver.poll()
    rows = receiver.get_snapshot()
    assert len(rows) == 3 and all(r['count'] == r['calculated'] == 6 for r in rows)
    assert {r['status'] for r in rows} == {'正常结束', '已中止', '正在采集'}
    assert len(receiver.errors) == 1
    for session in receiver.sessions.values():
        reference = HurstState(session['state'].fit_method)
        for trial in sorted(session['trials'].values(), key=lambda t: t['order']):
            reference.append(trial['rt'])
        np.testing.assert_allclose(session['state'].fit, reference.fit)
    server.stop()
    restarted = TeacherReceiver(state_dir=tmp_path / 'received', transport=server.client())
    restarted.poll()
    assert len(restarted.get_snapshot()) == 3
    assert all(r['count'] == 6 for r in restarted.get_snapshot())
    assert restarted.error  # Cached/accepted data remain available while service is down.


@pytest.mark.parametrize('stage', ['storbinary', 'rename'])
def test_interrupted_upload_never_publishes_partial_and_retries(server, tmp_path, monkeypatch, stage):
    writer = ftp_session(tmp_path / 'raw', server)
    before = writer.trials_path.read_bytes()
    transport = server.client()
    ftp = transport.connect()
    real = getattr(ftp, stage)
    def interrupted(*args, **kwargs):
        if stage == 'storbinary':
            real(args[0], io.BytesIO(b'{'))
        raise OSError('synthetic interrupted FTP operation')
    monkeypatch.setattr(ftp, stage, interrupted)
    publisher = StudentPublisher(tmp_path / 'raw', transport=transport)
    publisher.poll()
    assert publisher.error and not publisher.sent
    assert writer.trials_path.read_bytes() == before
    receiver = TeacherReceiver(state_dir=tmp_path / 'received', transport=server.client())
    receiver.poll()
    assert not receiver.sessions and not receiver.errors
    # FTPRelay drops the failed connection; next poll uses a fresh control stream.
    publisher.poll()
    assert not publisher.error
    receiver.poll()
    assert receiver.get_snapshot()[0]['count'] == 6
    assert receiver.get_snapshot()[0]['status'] == '正常结束'


def test_service_outage_and_recovery_keeps_original_outbox(server, tmp_path):
    writer = ftp_session(tmp_path / 'raw', server)
    before = writer.trials_path.read_bytes()
    publisher = StudentPublisher(tmp_path / 'raw', transport=server.client())
    receiver = TeacherReceiver(state_dir=tmp_path / 'received', transport=server.client())
    server.stop()
    publisher.poll()
    receiver.poll()
    assert publisher.error and receiver.error and not publisher.sent
    assert writer.trials_path.read_bytes() == before
    server.start()
    eventually(publisher.poll, lambda: not publisher.error)
    eventually(receiver.poll, lambda: len(receiver.sessions) == 1)
    assert receiver.get_snapshot()[0]['count'] == 6
    assert not receiver.error
    # New publisher reconstructs all events from disk, and teacher deduplicates them.
    StudentPublisher(tmp_path / 'raw', transport=server.client()).poll()
    receiver.poll()
    assert receiver.get_snapshot()[0]['count'] == 6


def test_ftp_pause_delay_resume_and_monitor_toggle(server, tmp_path, monkeypatch):
    writer = ftp_session(tmp_path / 'raw', server)
    StudentPublisher(tmp_path / 'raw', transport=server.client()).poll()
    receiver = TeacherReceiver(state_dir=tmp_path / 'received', delay=5, transport=server.client())
    receiver.paused = True
    receiver.poll()
    assert not receiver.relay_dir.exists()  # Pausing stops FTP downloads too.
    now = [0.]
    monkeypatch.setattr('tcipa_psychopy.local_relay.time.monotonic', lambda: now[0])
    receiver.paused = False
    receiver.poll()
    assert not receiver.sessions
    now[0] = 6
    receiver.poll()
    assert receiver.get_snapshot()[0]['count'] == 6
    assert receiver.get_snapshot()[0]['calculated'] == 0
    receiver.monitor_enabled = True
    receiver.poll()
    state = next(iter(receiver.sessions.values()))['state']
    before = state.fit
    receiver.monitor_enabled = False
    receiver.poll()
    receiver.monitor_enabled = True
    receiver.poll()
    assert state.count == 6 and state.fit == before
    with writer.trials_path.open() as handle:
        assert sorted(next(iter(receiver.sessions.values()))['trials']) == [int(r['order']) for r in csv.DictReader(handle)]


def test_login_failure_reports_retry_without_losing_raw(server, tmp_path):
    writer = ftp_session(tmp_path / 'raw', server)
    invalid = FTPRelay(replace(server.config, password=secrets.token_urlsafe(24)))
    try:
        publisher = StudentPublisher(tmp_path / 'raw', transport=invalid)
        publisher.poll()
        assert publisher.error and not publisher.sent
        assert writer.trials_path.exists()
        receiver = TeacherReceiver(state_dir=tmp_path / 'received', transport=invalid)
        receiver.poll()
        assert receiver.error and not receiver.sessions
        assert server.config.password not in publisher.error + receiver.error
    finally:
        invalid.close()


def test_ftp_cli_routing_no_credentials_in_metadata(monkeypatch):
    from tcipa_psychopy import __main__ as cli
    import tcipa_psychopy.teacher_view as teacher
    monkeypatch.setenv('TCIPA_FTP_PASSWORD', secrets.token_urlsafe(24))
    calls = []
    monkeypatch.setattr(teacher, 'run_teacher', lambda *a, **kw: calls.append(kw) or 0)
    cli.main(['--mode', 'teacher', '--transport', 'ftp'])
    assert calls[0]['transport'].identity.startswith('ftp://127.0.0.1:2121/')
    calls.clear()
    monkeypatch.setattr(cli, 'run_session', lambda config, participant, **kw: calls.append((config, kw)) or (None, None, None))
    cli.main(['--mode', 'student', '--transport', 'ftp', '--participant-id', 'S001', '--name', '合成测试'])
    assert calls[0][0].monitor_enabled is False
    assert 'password' not in repr(calls[0][1]['transport'].config)
    monkeypatch.delenv('TCIPA_FTP_PASSWORD')
    with pytest.raises(SystemExit):
        cli.main(['--ftp-server'])


def test_interrupted_download_does_not_publish_partial_cache(server, tmp_path, monkeypatch):
    ftp_session(tmp_path / 'raw', server)
    publisher = StudentPublisher(tmp_path / 'raw', transport=server.client())
    publisher.poll()
    transport = server.client()
    ftp = transport.connect()
    def interrupted(command, callback, *args, **kwargs):
        callback(b'{')
        raise OSError('synthetic RETR interruption')
    monkeypatch.setattr(ftp, 'retrbinary', interrupted)
    receiver = TeacherReceiver(state_dir=tmp_path / 'received', transport=transport)
    receiver.poll()
    assert receiver.error and not receiver.sessions
    assert not list(receiver.relay_dir.glob('*/*.json'))
    receiver.poll()
    assert not receiver.error
    assert receiver.get_snapshot()[0]['count'] == 6


def test_directory_and_ftp_history_are_not_mixed(server, tmp_path):
    raw = tmp_path / 'raw'
    directory = tmp_path / 'directory'
    local = collect(raw, directory, count=3)
    ftp = ftp_session(raw, server)
    StudentPublisher(raw, directory).poll()
    StudentPublisher(raw, directory, transport=server.client()).poll()
    local_receiver = TeacherReceiver(directory, tmp_path / 'local-received')
    ftp_receiver = TeacherReceiver(state_dir=tmp_path / 'ftp-received', transport=server.client())
    local_receiver.poll()
    ftp_receiver.poll()
    assert set(local_receiver.sessions) == {local._metadata['session_id']}
    assert set(ftp_receiver.sessions) == {ftp._metadata['session_id']}


def test_remote_target_identity_and_old_loopback_compatibility():
    config = FTPConfig(password=secrets.token_urlsafe(24))
    account = config.identity.split('/account-')[1]
    assert config.identity == f'ftp://127.0.0.1:2121/account-{account}'
    remote = replace(config, host='Teacher.EXAMPLE.')
    assert remote.identity == f'ftp://teacher.example:2121/account-{account}'
    assert remote.identity != config.identity
    assert replace(remote, password=secrets.token_urlsafe(24)).identity == remote.identity
    assert replace(remote, bind_host='0.0.0.0', passive_ports=(30000, 30031)).identity == remote.identity


def test_rename_existing_event_requires_identical_content(server, tmp_path, monkeypatch):
    writer = ftp_session(tmp_path / 'raw', server)
    first = StudentPublisher(tmp_path / 'raw', transport=server.client())
    first.poll()
    assert not first.error
    transport = server.client()
    ftp = transport.connect()
    def no_overwrite(*args):
        raise ftplib.error_perm('550 File exists.')
    monkeypatch.setattr(ftp, 'rename', no_overwrite)
    replay = StudentPublisher(tmp_path / 'raw', transport=transport)
    replay.poll()
    assert not replay.error and len(replay.sent) == len(first.sent)
    sid = writer._metadata['session_id']
    ftp.storbinary(f'STOR /{sid}/000000000-start.json', io.BytesIO(b'{}'))
    replay.sent.clear()
    replay.poll()
    assert 'Conflicting FTP event' in replay.error and not replay.sent


@pytest.mark.parametrize('options', [
    {'host': ''}, {'host': 'ftp://server'}, {'host': 'server\n'},
    {'host': '0.0.0.0'}, {'host': '::'}, {'bind_host': ''},
    {'passive_ports': (30031, 30000)}, {'passive_ports': (100, 200)},
    {'passive_ports': (2000, 3000)}, {'timeout': float('nan')},
])
def test_invalid_remote_configuration(options):
    with pytest.raises(ValueError):
        FTPConfig(password=secrets.token_urlsafe(24), **options)


def test_remote_cli_routes_host_and_server_options(monkeypatch, tmp_path):
    from tcipa_psychopy import __main__ as cli
    import tcipa_psychopy.teacher_view as teacher
    import tcipa_psychopy.ftp_relay as module
    monkeypatch.setenv('TCIPA_FTP_PASSWORD', secrets.token_urlsafe(24))
    calls = []
    monkeypatch.setattr(teacher, 'run_teacher', lambda *a, **kw: calls.append(kw['transport'].config) or 0)
    cli.main(['--mode', 'teacher', '--transport', 'ftp', '--ftp-host', '192.168.10.10', '--ftp-timeout', '5'])
    assert calls.pop().host == '192.168.10.10'
    monkeypatch.setattr(module, 'run_server', lambda root, config: calls.append(config) or 0)
    cli.main(['--ftp-server', '--ftp-bind', '0.0.0.0', '--ftp-passive-ports', '30000-30031',
              '--ftp-masquerade-address', '192.168.10.10'])
    config = calls.pop()
    assert config.bind_host == '0.0.0.0' and config.passive_ports == (30000, 30031)
    assert config.masquerade_address == '192.168.10.10'
    for value in ['bad', '30000', '30000-30001-30002', '5-1']:
        with pytest.raises(SystemExit):
            cli.main(['--ftp-server', '--ftp-passive-ports', value])


def test_lan_address_passive_transfer_and_target_isolation(tmp_path):
    # Real non-loopback connection on this host; not a two-machine acceptance test.
    host = socket.gethostbyname(socket.gethostname())
    if host.startswith('127.'):
        pytest.skip('no non-loopback IPv4 address available')
    with socket.socket() as probe:
        probe.bind(('0.0.0.0', 0))
        passive_port = min(probe.getsockname()[1], 65504)
    service = ServerProcess(tmp_path / 'server', host=host, bind_host='0.0.0.0',
                            passive_ports=(passive_port, passive_port + 31))
    try:
        service.start()
        raw = tmp_path / 'raw'
        writer = ftp_session(raw, service)
        wrong = FTPRelay(replace(service.config, host='127.0.0.1'))
        try:
            publisher = StudentPublisher(raw, transport=wrong)
            publisher.poll()
            assert not publisher.sent and not publisher.error
        finally:
            wrong.close()
        transport = service.client()
        ftp = transport.connect()
        assert ftp.sock.getpeername()[0] == host
        assert passive_port <= ftp.makepasv()[1] <= passive_port + 31
        publisher = StudentPublisher(raw, transport=transport)
        publisher.poll()
        assert not publisher.error
        receiver = TeacherReceiver(state_dir=tmp_path / 'received', transport=service.client())
        receiver.poll()
        assert receiver.get_snapshot()[0]['count'] == 6
        service.stop()
        publisher = StudentPublisher(raw, transport=service.client())
        publisher.poll()
        assert publisher.error and writer.trials_path.exists()
        service.start()
        eventually(publisher.poll, lambda: not publisher.error)
        receiver.poll()
        assert receiver.get_snapshot()[0]['count'] == 6
    finally:
        service.close()
