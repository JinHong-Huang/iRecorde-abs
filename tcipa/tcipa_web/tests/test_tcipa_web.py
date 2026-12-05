from __future__ import annotations

import csv
import json
import re
import sys
from datetime import date, datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
import pytest
from fastapi.testclient import TestClient

TCIPA_WEB_ROOT = Path(__file__).resolve().parent.parent
if str(TCIPA_WEB_ROOT) not in sys.path:
    sys.path.insert(0, str(TCIPA_WEB_ROOT))

from backend.core.hurst import HurstState, fit_l1  # noqa: E402
from backend.core.models import Participant, RowRule, SessionConfig, TriggerConfig  # noqa: E402
from backend.core.storage import LocalSessionWriter  # noqa: E402
from backend.core.tcipa_logic import (  # noqa: E402
    chinese_identity_attributes,
    generate_simulator_sequence,
    ideal_decision,
)
from backend.core.trigger import TriggerService  # noqa: E402
from backend.main import app, manager, set_shutdown_hook  # noqa: E402


def test_tcipa_logic_and_hurst_l1_l2() -> None:
    rule = RowRule(targets=(1, 2), special=9)
    assert ideal_decision(0, 9, rule) == "I"
    assert ideal_decision(1, 9, rule) == "Y"
    assert ideal_decision(2, 3, rule) == "N"
    assert ideal_decision(1, None, rule) == "N"

    import random

    seq = generate_simulator_sequence(8, 120, random.Random(42))
    assert len(seq) == 120
    assert set(seq) <= set(range(10))

    age, gender = chinese_identity_attributes("11010520000115123X", date(2026, 12, 3))
    assert age == 26 and gender == "男"

    for method in ("L2", "L1"):
        h = HurstState(method)
        for v in [0.42, 0.51, 0.47, 0.63, 0.39, 0.55, 0.48, 0.52]:
            assert h.append(v) is True
        snap = h.snapshot()
        assert snap["count"] == 8
        assert snap["fit"] is not None
        assert np.isfinite(snap["fit"]["slope"])

    slope, intercept = fit_l1([0.0, 1.0, 2.0], [1.0, 3.0, 5.0], [1.0, 1.0, 1.0])
    assert abs(slope - 2.0) < 1e-4
    assert abs(intercept - 1.0) < 1e-4


def test_trigger_service_protocols_and_guards(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_ports = [
        SimpleNamespace(
            device="/dev/cu.usbmodemiR1_031D1A0C1",
            vid=0x0483,
            pid=0x5740,
            serial_number="iR1_031D1A0C",
            description="STM32 Virtual ComPort",
        ),
        SimpleNamespace(
            device="/dev/cu.usbserial-A10RD8G3",
            vid=0x0403,
            pid=0x6001,
            serial_number="A10RD8G3",
            description="FT232R USB UART",
        ),
    ]
    monkeypatch.setattr("serial.tools.list_ports.comports", lambda: fake_ports)

    ports = TriggerService.list_ports()
    assert ports[0]["hint"] == "amplifier"
    assert ports[1]["hint"] == "wireless"

    written: list[bytes] = []

    class _FakeSerial:
        def __init__(self, port: str, baudrate: int = 115200, timeout: float = 1) -> None:
            self.port = port
            self.baudrate = baudrate
            self.closed = False

        def write(self, data: bytes) -> int:
            written.append(data)
            return len(data)

        def close(self) -> None:
            self.closed = True

    monkeypatch.setattr("serial.Serial", _FakeSerial)

    svc = TriggerService()
    with pytest.raises(RuntimeError, match="iRecorder"):
        svc.connect(TriggerConfig(mode="wired"))

    st = svc.connect(TriggerConfig(mode="wireless", min_interval_ms=200))
    assert st["connected"] is True
    assert st["port"] == "/dev/cu.usbserial-A10RD8G3"

    r1 = svc.send(10, label="stim_I")
    assert r1["status"] == "sent"
    assert written[-1] == b"\x0a\x55\x66\x0d"

    # Wireless code 13 rejected gracefully
    r13 = svc.send(13, label="reserved")
    assert r13["status"] == "error"

    # Subsequent send within min_interval_ms without force=True is throttled
    r2 = svc.send(11, label="stim_Y")
    assert r2["status"] == "throttled"

    # force=True bypasses throttle
    r3 = svc.send(250, label="complete", force=True)
    assert r3["status"] == "sent"
    assert written[-1] == b"\xfa\x55\x66\x0d"

    # Test wired protocol (1 byte)
    svc.connect(TriggerConfig(mode="wired", port="/dev/cu.fake_wired"))
    r4 = svc.send(13, label="wired_13")
    assert r4["status"] == "sent"
    assert written[-1] == b"\x0d"
    svc.disconnect()

    # Test http_relay protocol
    class _FakeResp:
        def __init__(self, status: int, body: bytes) -> None:
            self.status = status
            self._body = body

        def read(self) -> bytes:
            return self._body

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    seen_urls: list[str] = []

    def _fake_urlopen(req, timeout: float = 1.0):
        url = req if isinstance(req, str) else req.full_url
        seen_urls.append(url)
        if url.endswith("/api/trigger/status"):
            return _FakeResp(200, b'{"connected": true}')
        return _FakeResp(200, b'{"ok": true, "code": 21}')

    with patch("urllib.request.urlopen", side_effect=_fake_urlopen):
        svc.connect(TriggerConfig(mode="http_relay", relay_url="http://127.0.0.1:18080"))
        r5 = svc.send(21, label="resp_ok_I", force=True)
        assert r5["status"] == "sent"
        assert seen_urls[-1] == "http://127.0.0.1:18080/api/trigger/marker"
        svc.disconnect()


def test_tcipa_web_session_lifecycle_and_files(tmp_path: Path) -> None:
    prev_cfg = manager._config_file
    prev_data = manager._data_dir
    cfg_path = tmp_path / "config.ini"
    data_dir = tmp_path / "data"
    manager.set_paths(config_file=cfg_path, data_dir=data_dir)
    manager.reset_config()

    try:
        with TestClient(app) as client:
            r_health = client.get("/api/health")
            assert r_health.status_code == 200
            assert r_health.json()["figure_dir_ready"] is True

            if r_health.json()["static_ready"]:
                r_index = client.get("/")
                assert r_index.status_code == 200
                asset_urls = re.findall(r'(?:src|href)="(/assets/[^"]+)"', r_index.text)
                assert asset_urls
                for asset_url in asset_urls:
                    r_asset = client.get(asset_url)
                    assert r_asset.status_code == 200, asset_url

            r_missing_figure = client.get("/assets/figures/nonexistent.png")
            assert r_missing_figure.status_code == 404

            cfg = SessionConfig(
                rows=4,
                columns=10,
                symbol_type="cauc",
                figure_count=8,
                difficulty="EASY",
                sequence_source="SIMULATOR",
                duration_seconds=300,
                seed=123,
                input_mode="KEYBOARD",
                hurst_fit_method="L1",
                trigger=TriggerConfig(mode="off", strategy="both"),
            )
            r_put = client.put("/api/config", json=cfg.to_dict())
            assert r_put.status_code == 200
            assert cfg_path.is_file()

            with client.websocket_connect("/ws/monitor") as ws:
                init_snap = ws.receive_json()
                assert init_snap["type"] == "monitor"
                assert init_snap["state"] == "idle"

                r_start = client.post(
                    "/api/session/start",
                    json={
                        "participant": {
                            "identity_type": "学生证",
                            "participant_id": "P999",
                            "name": "测试员",
                            "age": 24,
                            "gender": "女",
                            "infection_history": "否",
                            "vision": "正常",
                        }
                    },
                )
                assert r_start.status_code == 200
                assert r_start.json()["state"] == "instructions"

                r_begin = client.post("/api/session/begin")
                assert r_begin.status_code == 200
                begin_data = r_begin.json()
                assert begin_data["state"] == "active"
                assert len(begin_data["page"]["symbols"]) == 40

                for idx, dec in enumerate(["I", "Y", "N", "I"]):
                    r_pres = client.post(
                        "/api/session/presented", json={"page_number": 1, "index": idx}
                    )
                    assert r_pres.status_code == 200
                    assert r_pres.json()["trigger_event"]["code"] in (10, 11, 12)

                    r_resp = client.post(
                        "/api/session/respond",
                        json={"decision": dec, "rt_seconds": 0.4567 + idx * 0.02},
                    )
                    assert r_resp.status_code == 200
                    assert r_resp.json()["finished"] is False
                    assert r_resp.json()["trigger_event"]["code"] in (21, 22, 23, 31, 32, 33)

                r_comp = client.post("/api/session/complete")
                assert r_comp.status_code == 200
                summary = r_comp.json()
                assert summary["total_trials"] == 4
                assert summary["hurst"]["fit_method"] == "L1"
                assert summary["hurst"]["fit"] is not None

                trials_file = data_dir / summary["files"]["trials"]
                compat_file = data_dir / summary["files"]["compatibility_csv"]
                meta_file = data_dir / summary["files"]["metadata"]
                assert trials_file.is_file()
                assert compat_file.is_file()
                assert meta_file.is_file()
                assert trials_file.parent.parent == data_dir / "P999_测试员"
                assert re.fullmatch(r"\d{4}-\d{2}-\d{2}_\d{2}h", trials_file.parent.name)
                assert compat_file.parent == trials_file.parent
                assert meta_file.parent == trials_file.parent

                with trials_file.open("r", encoding="utf-8") as f:
                    rows = list(csv.DictReader(f))
                assert len(rows) == 4
                assert rows[0]["flip_to_key_rt_seconds"] == "0.4567"
                assert rows[0]["stim_trigger_code"] in ("10", "11", "12")
                assert rows[0]["resp_trigger_code"] in ("21", "22", "23", "31", "32", "33")

                meta_json = json.loads(meta_file.read_text(encoding="utf-8"))
                assert meta_json["status"] == "completed"
                assert meta_json["participant_folder"] == "P999_测试员"
                assert meta_json["hour_folder"] == trials_file.parent.name

                expected_rel_folder = f"P999_测试员/{trials_file.parent.name}"
                r_files = client.get("/api/files")
                assert r_files.status_code == 200
                listed = r_files.json()["files"]
                assert any(
                    item["name"] == summary["files"]["trials"]
                    and item["folder"] == expected_rel_folder
                    for item in listed
                )

                r_dl = client.get(f"/api/files/{summary['files']['trials']}")
                assert r_dl.status_code == 200

                r_trav = client.get("/api/files/..%2Fconfig.ini")
                assert r_trav.status_code == 404

                import time as _time

                shutdown_called = False

                def _hook() -> None:
                    nonlocal shutdown_called
                    shutdown_called = True

                set_shutdown_hook(_hook)
                r_shut = client.post("/api/system/shutdown")
                assert r_shut.status_code == 200
                assert r_shut.json()["ok"] is True
                for _ in range(20):
                    if shutdown_called:
                        break
                    _time.sleep(0.05)
                assert shutdown_called is True
    finally:
        set_shutdown_hook(None)
        manager.reset_to_idle()
        manager.set_paths(config_file=prev_cfg, data_dir=prev_data)


def test_multi_participant_concurrent_sessions_and_monitor(tmp_path: Path) -> None:
    prev_cfg = manager._config_file
    prev_data = manager._data_dir
    cfg_path = tmp_path / "config.ini"
    data_dir = tmp_path / "data"
    manager.set_paths(config_file=cfg_path, data_dir=data_dir)
    manager.reset_config()
    manager.reset_to_idle()

    try:
        with TestClient(app) as client:
            r_a = client.post(
                "/api/session/start",
                json={
                    "participant": {
                        "identity_type": "学生证",
                        "participant_id": "MULTI-A",
                        "name": "张三",
                        "age": 21,
                        "gender": "男",
                        "infection_history": "否",
                        "vision": "正常",
                    }
                },
            )
            assert r_a.status_code == 200
            sid_a = r_a.json()["session_id"]

            r_b = client.post(
                "/api/session/start",
                json={
                    "participant": {
                        "identity_type": "学生证",
                        "participant_id": "MULTI-B",
                        "name": "李四",
                        "age": 23,
                        "gender": "女",
                        "infection_history": "否",
                        "vision": "正常",
                    }
                },
            )
            assert r_b.status_code == 200
            sid_b = r_b.json()["session_id"]
            assert sid_a != sid_b

            assert client.post("/api/session/begin", json={"session_id": sid_a}).status_code == 200
            assert client.post("/api/session/begin", json={"session_id": sid_b}).status_code == 200

            # Interleave responses: A does 3 trials, B does 1 trial
            for rt in (0.41, 0.45, 0.39):
                r_ra = client.post(
                    "/api/session/respond",
                    json={"session_id": sid_a, "decision": "I", "rt_seconds": rt},
                )
                assert r_ra.status_code == 200

            r_rb = client.post(
                "/api/session/respond",
                json={"session_id": sid_b, "decision": "N", "rt_seconds": 0.52},
            )
            assert r_rb.status_code == 200
            assert r_rb.json()["order"] == 1

            board = client.get("/api/session/state").json()
            assert board["active_count"] == 2
            assert board["total_sessions"] == 2
            by_id = {item["session_id"]: item for item in board["sessions"]}
            assert by_id[sid_a]["participant"]["name"] == "张三"
            assert by_id[sid_a]["stats"]["total_trials"] == 3
            assert by_id[sid_b]["participant"]["name"] == "李四"
            assert by_id[sid_b]["stats"]["total_trials"] == 1

            # Active session cannot be removed directly
            assert client.delete(f"/api/monitor/sessions/{sid_b}").status_code == 400

            # Complete A while B remains active
            r_comp_a = client.post("/api/session/complete", json={"session_id": sid_a})
            assert r_comp_a.status_code == 200
            assert r_comp_a.json()["total_trials"] == 3
            assert (data_dir / r_comp_a.json()["files"]["trials"]).is_file()

            board2 = client.get("/api/session/state").json()
            assert board2["active_count"] == 1
            assert board2["finished_count"] == 1
            # Active session B should be sorted ahead of finished session A
            assert board2["sessions"][0]["session_id"] == sid_b
            assert board2["sessions"][1]["session_id"] == sid_a
            assert board2["sessions"][1]["summary"]["files"]["trials"]

            # B continues and completes cleanly
            r_rb2 = client.post(
                "/api/session/respond",
                json={"session_id": sid_b, "decision": "Y", "rt_seconds": 0.48},
            )
            assert r_rb2.status_code == 200
            assert r_rb2.json()["order"] == 2

            r_comp_b = client.post("/api/session/complete", json={"session_id": sid_b})
            assert r_comp_b.status_code == 200
            assert r_comp_b.json()["total_trials"] == 2
            a_trials_path = data_dir / r_comp_a.json()["files"]["trials"]
            b_trials_path = data_dir / r_comp_b.json()["files"]["trials"]
            assert a_trials_path.parent.parent == data_dir / "MULTI-A_张三"
            assert b_trials_path.parent.parent == data_dir / "MULTI-B_李四"
            assert re.fullmatch(r"\d{4}-\d{2}-\d{2}_\d{2}h", a_trials_path.parent.name)

            # Same participant A runs a second session in the same hour -> coexists without overwrite
            r_a2 = client.post(
                "/api/session/start",
                json={
                    "participant": {
                        "identity_type": "学生证",
                        "participant_id": "MULTI-A",
                        "name": "张三",
                        "age": 21,
                        "gender": "男",
                        "infection_history": "否",
                        "vision": "正常",
                    }
                },
            )
            assert r_a2.status_code == 200
            sid_a2 = r_a2.json()["session_id"]
            assert client.post("/api/session/begin", json={"session_id": sid_a2}).status_code == 200
            r_comp_a2 = client.post("/api/session/complete", json={"session_id": sid_a2})
            assert r_comp_a2.status_code == 200
            a2_trials_path = data_dir / r_comp_a2.json()["files"]["trials"]
            assert a2_trials_path.parent.parent == data_dir / "MULTI-A_张三"
            assert a2_trials_path != a_trials_path
            assert len(list((data_dir / "MULTI-A_张三").rglob("*"))) >= 7  # hour dir + 6 files
            assert len([p for p in (data_dir / "MULTI-A_张三").rglob("*") if p.is_file()]) == 6
            assert len([p for p in (data_dir / "MULTI-B_李四").rglob("*") if p.is_file()]) == 3

            # Verify different hours create separate hourly buckets under the same participant
            p_same = Participant(participant_id="MULTI-A", name="张三", age=21, gender="男")
            w_09 = LocalSessionWriter(
                data_dir,
                p_same,
                {"config": SessionConfig().to_dict()},
                created_at=datetime(2026, 12, 4, 9, 15, 0, tzinfo=timezone.utc),
            )
            w_16 = LocalSessionWriter(
                data_dir,
                p_same,
                {"config": SessionConfig().to_dict()},
                created_at=datetime(2026, 12, 4, 16, 40, 0, tzinfo=timezone.utc),
            )
            w_09.close()
            w_16.close()
            assert w_09.trials_path.parent == data_dir / "MULTI-A_张三" / "2026-12-04_09h"
            assert w_16.trials_path.parent == data_dir / "MULTI-A_张三" / "2026-12-04_16h"
            assert (
                client.get(f"/api/files/{w_09._metadata['files']['trials']}").status_code
                == 200
            )

            # Delete A individually, then clear remaining finished sessions
            r_del_a = client.delete(f"/api/monitor/sessions/{sid_a}")
            assert r_del_a.status_code == 200
            assert r_del_a.json()["total_sessions"] == 2

            r_clear = client.post("/api/monitor/sessions/clear")
            assert r_clear.status_code == 200
            assert r_clear.json()["total_sessions"] == 0
            assert r_clear.json()["state"] == "idle"
    finally:
        manager.reset_to_idle()
        manager.set_paths(config_file=prev_cfg, data_dir=prev_data)


def test_tcipa_user_data_dir_resolution_and_legacy_migration(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from backend.core import paths as tcipa_paths

    monkeypatch.delenv("TCIPA_DATA_DIR", raising=False)

    # Writable portable folder -> sibling user_data/
    portable = tmp_path / "portable_tcipa"
    portable.mkdir()
    monkeypatch.setattr(sys, "executable", str(portable / "TCIPA-Web"))
    assert tcipa_paths.resolve_frozen_runtime_dir() == portable.resolve() / "user_data"

    # /opt/ read-only install -> ~/TCIPA-Web/user_data
    monkeypatch.setattr(sys, "executable", "/opt/tcipa-web/TCIPA-Web")
    assert tcipa_paths.resolve_frozen_runtime_dir() == Path.home() / "TCIPA-Web" / "user_data"

    # macOS .app inside writable folder -> external sibling TCIPA-Web_data/
    app_exe = tmp_path / "Lab" / "TCIPA-Web.app" / "Contents" / "MacOS" / "TCIPA-Web"
    app_exe.parent.mkdir(parents=True)
    monkeypatch.setattr(sys, "executable", str(app_exe))
    assert tcipa_paths.resolve_frozen_runtime_dir() == (tmp_path / "Lab").resolve() / "TCIPA-Web_data"

    # Safe one-time migration of legacy config.ini & data/ into user_data/
    legacy = tmp_path / "legacy_tcipa"
    legacy.mkdir()
    (legacy / "config.ini").write_text("[trigger]\nmode=off\n", encoding="utf-8")
    (legacy / "data" / "P001_张三").mkdir(parents=True)
    (legacy / "data" / "P001_张三" / "sample.csv").write_text("a,b\n1,2\n", encoding="utf-8")

    target = legacy / "user_data"
    migrated = tcipa_paths.migrate_legacy_data_dir(target)
    assert set(migrated) == {"config.ini", "data"}
    assert (target / "config.ini").is_file()
    assert (target / "data" / "P001_张三" / "sample.csv").is_file()
    assert tcipa_paths.migrate_legacy_data_dir(target) == []


def test_admin_config_broadcast_and_disable_trigger_disconnects(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    prev_cfg = manager._config_file
    prev_data = manager._data_dir
    manager.set_paths(config_file=tmp_path / "config.ini", data_dir=tmp_path / "data")
    manager.reset_config()

    class _FakeSerial:
        def __init__(self, port: str, baudrate: int = 115200, timeout: float = 1) -> None:
            self.port = port
            self.closed = False

        def write(self, data: bytes) -> int:
            return len(data)

        def close(self) -> None:
            self.closed = True

    monkeypatch.setattr("serial.Serial", _FakeSerial)

    try:
        with TestClient(app) as client:
            with client.websocket_connect("/ws/monitor") as ws:
                init_snap = ws.receive_json()
                assert init_snap["default_config"]["trigger"]["mode"] == "off"

                r_conn = client.post(
                    "/api/trigger/connect",
                    json={"mode": "wired", "port": "/dev/cu.fake_wired", "strategy": "stimulus"},
                )
                assert r_conn.status_code == 200
                assert r_conn.json()["connected"] is True
                conn_snap = ws.receive_json()
                assert conn_snap["default_config"]["trigger"]["mode"] == "wired"
                assert conn_snap["trigger"]["connected"] is True

                # Disabling trigger in admin settings must auto-disconnect and broadcast default_config
                cfg = client.get("/api/config").json()["config"]
                cfg["difficulty"] = "HARD"
                cfg["trigger"]["mode"] = "off"
                r_put = client.put("/api/config", json=cfg)
                assert r_put.status_code == 200

                upd_snap = ws.receive_json()
                assert upd_snap["default_config"]["difficulty"] == "HARD"
                assert upd_snap["default_config"]["trigger"]["mode"] == "off"
                assert upd_snap["trigger"]["connected"] is False
                assert upd_snap["trigger"]["mode"] == "off"
    finally:
        manager.trigger.disconnect()
        manager.reset_to_idle()
        manager.set_paths(config_file=prev_cfg, data_dir=prev_data)
        manager.reset_config()


def test_spa_routes_and_session_detail_recovery(tmp_path: Path) -> None:
    prev_cfg = manager._config_file
    prev_data = manager._data_dir
    manager.set_paths(config_file=tmp_path / "config.ini", data_dir=tmp_path / "data")
    manager.reset_config()

    try:
        with TestClient(app) as client:
            if client.get("/api/health").json()["static_ready"]:
                for route_path in (
                    "/",
                    "/start",
                    "/guard",
                    "/testing",
                    "/summary",
                    "/monitor",
                    "/monitor/settings",
                ):
                    resp = client.get(route_path)
                    assert resp.status_code == 200, route_path
                    assert "<div id=\"app\">" in resp.text, route_path

            assert client.get("/api/session/nonexistent-id").status_code == 404

            r_start = client.post(
                "/api/session/start",
                json={
                    "participant": {
                        "identity_type": "学生证",
                        "participant_id": "R001",
                        "name": "路由测试",
                        "age": 22,
                        "gender": "男",
                        "infection_history": "否",
                        "vision": "正常",
                    }
                },
            )
            assert r_start.status_code == 200
            sid = r_start.json()["session_id"]

            # Instructions stage (/guard)
            d_guard = client.get(f"/api/session/{sid}")
            assert d_guard.status_code == 200
            assert d_guard.json()["state"] == "instructions"
            assert d_guard.json()["page"] is None

            # Active experiment stage (/testing)
            assert client.post("/api/session/begin", json={"session_id": sid}).status_code == 200
            assert (
                client.post(
                    "/api/session/respond",
                    json={"decision": "I", "rt_seconds": 0.42, "session_id": sid},
                ).status_code
                == 200
            )
            d_testing = client.get(f"/api/session/{sid}")
            assert d_testing.status_code == 200
            assert d_testing.json()["state"] == "active"
            assert d_testing.json()["page"] is not None
            assert d_testing.json()["page"]["active_index"] == 1

            # Completed summary stage (/summary)
            assert client.post("/api/session/complete", json={"session_id": sid}).status_code == 200
            d_summary = client.get(f"/api/session/{sid}")
            assert d_summary.status_code == 200
            assert d_summary.json()["state"] == "completed"
            assert d_summary.json()["summary"] is not None
            assert d_summary.json()["summary"]["total_trials"] == 1
    finally:
        manager.reset_to_idle()
        manager.set_paths(config_file=prev_cfg, data_dir=prev_data)
        manager.reset_config()
