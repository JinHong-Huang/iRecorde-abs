"""Local, replaceable file transport. Canonical CSV is the student's durable outbox."""
from __future__ import annotations

import csv
import hashlib
import io
import json
import math
import os
import threading
import time
import uuid
from pathlib import Path

from .hurst_monitor import HurstState
from .paths import DATA_DIR

DEFAULT_RELAY = DATA_DIR / 'local-relay'
DEFAULT_RECEIVED = DATA_DIR / 'teacher-received'


def atomic_json(path, value):
    atomic_bytes(path, json.dumps(value, ensure_ascii=False, allow_nan=False).encode('utf-8'))


def atomic_bytes(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + '.' + uuid.uuid4().hex + '.tmp')
    try:
        with temporary.open('xb') as handle:
            handle.write(value)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def display_participant(participant):
    identifier = participant['participant_id']
    if participant.get('identity_type') == '身份证':
        identifier = 'ID-' + hashlib.sha256(identifier.encode()).hexdigest()[:12]
    return {'student_id': identifier, 'name': participant['name']}


class Worker:
    def start(self):
        self.stop_event = threading.Event()
        self.thread = threading.Thread(target=self._work, daemon=True)
        self.thread.start()
        return self

    def _work(self):
        try:
            while not self.stop_event.is_set():
                try:
                    self.poll()
                except Exception as exc:
                    self.error = f'{type(exc).__name__}: {exc}'
                self.stop_event.wait(.5 if getattr(self, 'transport', None) else .2)
        finally:
            if getattr(self, 'transport', None) is not None:
                self.transport.close()

    def close(self):
        self.stop_event.set()
        self.thread.join(timeout=1)


class StudentPublisher(Worker):
    def __init__(self, data_dir=DATA_DIR, relay_dir=DEFAULT_RELAY, transport=None):
        self.data_dir, self.relay_dir = Path(data_dir), Path(relay_dir).resolve()
        self.transport = transport
        self.sent = set()
        self.status = {}
        self.error = ''

    def poll(self):
        # Retry older student sessions too, including sessions interrupted before publishing.
        self.error = ''
        for path in self.data_dir.glob('session-*-metadata.json'):
            meta = {}
            try:
                meta = json.loads(path.read_text(encoding='utf-8'))
                if self.transport is not None:
                    matches = meta.get('relay_transport') == self.transport.identity
                else:
                    matches = meta.get('local_relay') == str(self.relay_dir) and meta.get('relay_transport', 'directory') == 'directory'
                if not matches:
                    continue
                sid = meta['session_id']
                common = {'version': 1, 'session_id': sid, **display_participant(meta['participant']),
                          'fit_method': meta.get('config', {}).get('hurst_fit_method', 'L2')}
                events = [{**common, 'kind': 'start', 'order': 0,
                           'produced_at': meta['session_created_wall_time']}]
                raw = (self.data_dir / meta['files']['trials']).read_text(encoding='utf-8')
                # Only newline-terminated CSV records are durable publication candidates.
                raw = raw[:raw.rfind('\n') + 1]
                with io.StringIO(raw, newline='') as handle:
                    for row in csv.DictReader(handle):
                        try:
                            events.append({**common, 'kind': 'trial', 'order': int(row['order']),
                                           'rt': float(row['flip_to_key_rt_seconds']),
                                           'correct': row['correctness'] == 'True',
                                           'produced_at': row['response_wall_time']})
                        except (ValueError, TypeError, KeyError):
                            # A trailing partial CSV row can be observed during append; retry next poll.
                            break
                if meta['status'] in {'completed', 'aborted', 'failed'}:
                    total = meta['summary']['response_count']
                    if len(events) - 1 == total:
                        events.append({**common, 'kind': 'end', 'order': total + 1,
                                       'total': total, 'status': meta['status'],
                                       'produced_at': meta.get('session_ended_wall_time', events[-1]['produced_at'])})
                submitted = 0
                for event in events:
                    validate_event(event)
                    key = (sid, event['kind'], event['order'])
                    if key not in self.sent:
                        if self.transport is not None:
                            self.transport.publish(event)
                        else:
                            atomic_json(self.relay_dir / sid / f"{event['order']:09d}-{event['kind']}.json", event)
                        self.sent.add(key)
                    if event['kind'] == 'trial':
                        submitted += 1
                destination = self.transport.label if self.transport is not None else '本地中转'
                self.status[sid] = f'已提交至{destination} / In relay: {submitted}（非教师接收确认）'
            except Exception as exc:
                self.error = f'{path.name}: {exc}'
                if 'meta' in locals() and meta.get('session_id'):
                    self.status[meta['session_id']] = '提交异常，等待重试 / Retry pending'


def validate_event(event):
    uuid.UUID(hex=event['session_id'])
    if event['version'] != 1 or event['fit_method'] not in {'L1', 'L2'}:
        raise ValueError('unsupported format or fit method')
    for field in ('student_id', 'name', 'produced_at'):
        if not isinstance(event[field], str):
            raise ValueError(field)
    from datetime import datetime
    if datetime.fromisoformat(event['produced_at']).tzinfo is None:
        raise ValueError('timestamp must include timezone')
    order = event['order']
    if type(order) is not int or order < 0:
        raise ValueError('invalid order')
    kind = event['kind']
    if kind == 'trial':
        if order < 1 or type(event['correct']) is not bool or not math.isfinite(event['rt']) or event['rt'] < 0:
            raise ValueError('invalid trial')
    elif kind == 'start':
        if order != 0:
            raise ValueError('invalid start')
    elif kind == 'end':
        if type(event['total']) is not int or event['total'] < 0 or order != event['total'] + 1 or event['status'] not in {'completed', 'aborted', 'failed'}:
            raise ValueError('invalid end')
    else:
        raise ValueError('invalid kind')


class TeacherReceiver(Worker):
    def __init__(self, relay_dir=DEFAULT_RELAY, state_dir=DEFAULT_RECEIVED, delay=0, transport=None):
        self.relay_dir, self.state_dir = Path(relay_dir), Path(state_dir)
        self.transport = transport
        if transport is not None:
            endpoint = hashlib.sha256(transport.identity.encode()).hexdigest()[:16]
            self.relay_dir = self.state_dir / '.ftp-cache' / endpoint
        self.delay = delay
        self.paused = False
        self.monitor_enabled = False
        self.sessions = {}
        self.seen = set()
        self.arrivals = {}
        self.errors = {}
        self.error = ''
        self.lock = threading.Lock()
        self.snapshot = []
        self._restored = False

    def _accept(self, event, received_at):
        sid = event['session_id']
        if sid not in self.sessions:
            self.sessions[sid] = {'info': event, 'trials': {}, 'end': None,
                                  'state': HurstState(event['fit_method']),
                                  'received_at': received_at, 'last_received': time.time()}
        session = self.sessions[sid]
        if any(session['info'][k] != event[k] for k in ('fit_method', 'student_id', 'name')):
            raise ValueError('conflicting session information')
        if event['kind'] == 'trial':
            previous = session['trials'].get(event['order'])
            if previous is not None and previous != event:
                raise ValueError('conflicting trial')
            session['trials'][event['order']] = event
        elif event['kind'] == 'end':
            if session['end'] is not None and session['end'] != event:
                raise ValueError('conflicting end')
            session['end'] = event
        session['received_at'] = max(session['received_at'], received_at)
        from datetime import datetime
        session['last_received'] = datetime.fromisoformat(session['received_at']).timestamp()

    def poll(self):
        from datetime import datetime
        if not self._restored:
            for path in self.state_dir.glob('*/*.json'):
                try:
                    saved = json.loads(path.read_text(encoding='utf-8'))
                    validate_event(saved['event'])
                    self._accept(saved['event'], saved['received_at'])
                except Exception as exc:
                    self.errors[str(path)] = str(exc)
            self._restored = True
        if not self.paused:
            if self.transport is not None:
                self.error = ''
                try:
                    self.transport.sync(self.relay_dir)
                except Exception as exc:
                    self.error = f'FTP 接收异常，后台重试：{type(exc).__name__}: {exc}'
                self.errors.update(self.transport.errors)
                for key in list(self.errors):
                    if key.startswith('FTP:') and key not in self.transport.errors:
                        self.errors.pop(key)
            for path in self.relay_dir.glob('*/*.json'):
                try:
                    fingerprint = (str(path), path.stat().st_mtime_ns, path.stat().st_size)
                    if fingerprint in self.seen:
                        continue
                    first = self.arrivals.setdefault(fingerprint, time.monotonic())
                    if time.monotonic() - first < self.delay:
                        continue
                    event = json.loads(path.read_text(encoding='utf-8'))
                    validate_event(event)
                    session = self.sessions.get(event['session_id'])
                    if session is not None and any(session['info'][k] != event[k]
                                                   for k in ('fit_method', 'student_id', 'name')):
                        raise ValueError('conflicting session information')
                    key = f"{event['order']:09d}-{event['kind']}.json"
                    target = self.state_dir / event['session_id'] / key
                    if target.exists():
                        saved = json.loads(target.read_text(encoding='utf-8'))
                        if saved['event'] != event:
                            raise ValueError('conflicting duplicate')
                    else:
                        saved = {'event': event, 'received_at': datetime.now().astimezone().isoformat(timespec='milliseconds')}
                        atomic_json(target, saved)
                    self._accept(saved['event'], saved['received_at'])
                    self.seen.add(fingerprint)
                    self.errors.pop(str(path), None)
                except Exception as exc:
                    self.errors[str(path)] = str(exc)
        rows = []
        for sid, session in self.sessions.items():
            trials, state = session['trials'], session['state']
            # Append only contiguous prefixes; late files never change already calculated order.
            if self.monitor_enabled:
                while state.count + 1 in trials:
                    state.append(trials[state.count + 1]['rt'])
            end = session['end']
            status = '正在采集'
            if end:
                complete = sorted(trials) == list(range(1, end['total'] + 1))
                status = ({'completed': '正常结束', 'aborted': '已中止', 'failed': '异常结束'}[end['status']]
                          if complete else '等待缺失试次')
            elif time.time() - session['last_received'] > 30:
                status = '长时间未收到新数据（未确认结束）'
            info = session['info']
            rows.append({'session_id': sid, 'student_id': info['student_id'], 'name': info['name'],
                         'count': len(trials), 'accuracy': sum(t['correct'] for t in trials.values()) / len(trials) if trials else None,
                         'produced_at': max([info['produced_at'], *[t['produced_at'] for t in trials.values()], *([end['produced_at']] if end else [])]),
                         'received_at': session['received_at'], 'status': status,
                         'fit_method': state.fit_method, 'calculated': state.count,
                         'mean': state.mean, 'std': state.std, 'range': state.range, 'rs': state.rs,
                         'fit': state.fit, 'mse': state.mse, 'mae': state.mae,
                         'xs': list(state.log_scales), 'ys': list(state.log_statistics)})
        with self.lock:
            self.snapshot = rows

    def get_snapshot(self):
        with self.lock:
            return list(self.snapshot)
