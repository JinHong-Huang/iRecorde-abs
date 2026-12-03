"""Passive FTP relay for loopback or a trusted LAN; credentials stay out of metadata."""
from __future__ import annotations

import ftplib
import hashlib
import io
import json
import os
import re
import uuid
from dataclasses import dataclass, field
from pathlib import Path

from .paths import DATA_DIR

DEFAULT_FTP_ROOT = DATA_DIR / 'ftp-relay'
SESSION_NAME = re.compile(r'[0-9a-f]{32}\Z')
EVENT_NAME = re.compile(r'(?:[0-9]{9,}-(?:start|trial|end)|duplicate-[a-zA-Z0-9_-]+)\.json\Z')


@dataclass(frozen=True)
class FTPConfig:
    port: int = 2121
    username: str = 'tcipa'
    password: str = field(default='', repr=False)
    timeout: float = 2.0
    host: str = '127.0.0.1'
    bind_host: str = '127.0.0.1'
    passive_ports: tuple[int, int] | None = None
    masquerade_address: str | None = None

    def __post_init__(self):
        if not 1024 <= self.port <= 65535:
            raise ValueError('FTP 端口必须为 1024–65535')
        if not self.username or not self.password:
            raise ValueError('请设置 TCIPA_FTP_PASSWORD；可用 TCIPA_FTP_USER 指定用户名')
        if any(c in self.username + self.password for c in '\r\n'):
            raise ValueError('FTP 用户名与密码不能包含换行')
        if not 0 < self.timeout <= 30:
            raise ValueError('FTP timeout must be in (0, 30]')
        for label, value in [('host', self.host), ('bind host', self.bind_host),
                             ('masquerade address', self.masquerade_address)]:
            if value is not None and (not value or any(c.isspace() or c in '/\\@?#' for c in value)):
                raise ValueError(f'Invalid FTP {label}: use an IP address or hostname, not a URL')
        if self.host in {'0.0.0.0', '::'}:
            raise ValueError('FTP client host must be a reachable server address, not a wildcard')
        if self.passive_ports is not None:
            low, high = self.passive_ports
            if not 1024 <= low <= high <= 65535 or low <= self.port <= high:
                raise ValueError('FTP passive range must be 1024–65535 and exclude the control port')

    @classmethod
    def from_environment(cls, port=2121, **options):
        return cls(port, os.environ.get('TCIPA_FTP_USER', 'tcipa'),
                   os.environ.get('TCIPA_FTP_PASSWORD', ''), **options)

    @property
    def identity(self):
        # Distinguishes server/account destinations without recording credentials.
        account = hashlib.sha256(self.username.encode()).hexdigest()[:12]
        host = self.host.lower().rstrip('.')
        host = f'[{host}]' if ':' in host else host
        return f'ftp://{host}:{self.port}/account-{account}'

    @property
    def label(self):
        return f'FTP · {self.host}:{self.port}'


class FTPRelay:
    def __init__(self, config: FTPConfig):
        self.config = config
        self.identity = config.identity
        self.label = config.label
        self.ftp = None
        self.downloaded = set()
        self.errors = {}

    def connect(self):
        if self.ftp is None:
            ftp = ftplib.FTP(timeout=self.config.timeout, encoding='utf-8')
            try:
                ftp.connect(self.config.host, self.config.port)
                ftp.login(self.config.username, self.config.password)
                ftp.set_pasv(True)
            except Exception:
                ftp.close()
                raise
            self.ftp = ftp
        return self.ftp

    def close(self):
        if self.ftp is not None:
            self.ftp.close()
            self.ftp = None

    def publish(self, event):
        sid = event['session_id']
        if not SESSION_NAME.fullmatch(sid):
            raise ValueError('invalid FTP session ID')
        name = f"{event['order']:09d}-{event['kind']}.json"
        if not EVENT_NAME.fullmatch(name):
            raise ValueError('invalid FTP event filename')
        temporary = f'/{sid}/{name}.{uuid.uuid4().hex}.tmp'
        try:
            ftp = self.connect()
            try:
                ftp.mkd('/' + sid)
            except ftplib.error_perm:
                # MKD can fail because another student publisher already made it.
                ftp.cwd('/' + sid)
                ftp.cwd('/')
            payload = json.dumps(event, ensure_ascii=False, allow_nan=False).encode('utf-8')
            ftp.storbinary('STOR ' + temporary, io.BytesIO(payload))
            # A complete STOR must succeed before RNFR/RNTO publishes the file.
            try:
                ftp.rename(temporary, f'/{sid}/{name}')
            except ftplib.error_perm:
                # Some servers (including Windows) cannot rename over an existing
                # event. A lost acknowledgement or restart may legitimately replay
                # it: accept only byte-identical published content.
                existing = io.BytesIO()
                ftp.retrbinary(f'RETR /{sid}/{name}', existing.write)
                if existing.getvalue() != payload:
                    raise ValueError(f'Conflicting FTP event: {sid}/{name}')
        except Exception:
            self.close()
            raise

    def sync(self, cache_dir: Path):
        """Download published files through FTP into a teacher-owned atomic cache."""
        from .local_relay import atomic_bytes
        try:
            ftp = self.connect()
            sessions = list(ftp.mlsd('/', facts=['type']))
            for sid, facts in sessions:
                if facts.get('type') != 'dir' or not SESSION_NAME.fullmatch(sid):
                    continue
                for name, info in list(ftp.mlsd('/' + sid, facts=['type', 'size', 'modify'])):
                    # Ignore temporary files and any untrusted directory/path names.
                    if info.get('type') != 'file' or not name.endswith('.json') or '/' in name or '\\' in name or name in {'.', '..'}:
                        continue
                    key = (sid, name, info.get('size'), info.get('modify'))
                    if key in self.downloaded:
                        continue
                    remote = f'/{sid}/{name}'
                    try:
                        data = io.BytesIO()
                        ftp.retrbinary('RETR ' + remote, data.write)
                        atomic_bytes(Path(cache_dir) / sid / name, data.getvalue())
                        self.downloaded.add(key)
                        self.errors.pop('FTP:' + remote, None)
                    except (ftplib.error_perm, OSError) as exc:
                        self.errors['FTP:' + remote] = f'{type(exc).__name__}: {exc}'
                        # A timeout/connection error invalidates the FTP control stream.
                        if isinstance(exc, OSError):
                            raise
        except Exception:
            self.close()
            raise


def make_server(root, config):
    try:
        from pyftpdlib.authorizers import DummyAuthorizer
        from pyftpdlib.handlers import FTPHandler
        from pyftpdlib.servers import FTPServer
    except ImportError as exc:
        raise RuntimeError('请先安装 requirements-ftp.txt 中的本地 FTP 服务依赖') from exc
    root = Path(root).resolve()
    root.mkdir(parents=True, exist_ok=True)
    authorizer = DummyAuthorizer()
    authorizer.add_user(config.username, config.password, str(root), perm='elrfmw')

    class LocalHandler(FTPHandler):
        pass

    LocalHandler.authorizer = authorizer
    LocalHandler.banner = 'TCIPA FTP relay'
    LocalHandler.auth_failed_timeout = .2
    if config.passive_ports is not None:
        low, high = config.passive_ports
        LocalHandler.passive_ports = range(low, high + 1)
    LocalHandler.masquerade_address = config.masquerade_address
    server = FTPServer((config.bind_host, config.port), LocalHandler)
    server.max_cons = 32
    server.max_cons_per_ip = 32
    return server


def run_server(root=DEFAULT_FTP_ROOT, config=None):
    config = config or FTPConfig.from_environment()
    server = make_server(root, config)
    print(f'FTP listen {config.bind_host}:{config.port} | 文件目录：{Path(root).resolve()} | Ctrl+C 停止', flush=True)
    if config.bind_host not in {'127.0.0.1', '::1', 'localhost'}:
        print('普通 FTP 不加密；仅在受信任局域网或 VPN 中使用，并限制防火墙来源。', flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.close_all()
    return 0
