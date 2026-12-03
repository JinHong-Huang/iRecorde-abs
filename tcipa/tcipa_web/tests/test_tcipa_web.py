from __future__ import annotations

import csv
import json
import re
import sys
from datetime import date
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
from backend.core.models import RowRule, SessionConfig, TriggerConfig  # noqa: E402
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

                with trials_file.open("r", encoding="utf-8") as f:
                    rows = list(csv.DictReader(f))
                assert len(rows) == 4
                assert rows[0]["flip_to_key_rt_seconds"] == "0.4567"
                assert rows[0]["stim_trigger_code"] in ("10", "11", "12")
                assert rows[0]["resp_trigger_code"] in ("21", "22", "23", "31", "32", "33")

                meta_json = json.loads(meta_file.read_text(encoding="utf-8"))
                assert meta_json["status"] == "completed"

                r_dl = client.get(f"/api/files/{trials_file.name}")
                assert r_dl.status_code == 200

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
