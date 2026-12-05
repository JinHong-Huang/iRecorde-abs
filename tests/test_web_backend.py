from __future__ import annotations

import math
import struct
import sys
from pathlib import Path

import numpy as np
from fastapi.testclient import TestClient

REPO_ROOT = Path(__file__).resolve().parent.parent
SRC_DIR = REPO_ROOT / "src"
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from web_app.backend.core.settings_store import SettingsStore  # noqa: E402
from web_app.backend.core.signal_proc import FilterConfig, StreamFilter  # noqa: E402
from web_app.backend.main import (  # noqa: E402
    app,
    montage_store,
    session,
    settings_store,
    sync_session_filter_from_settings,
)


def test_stream_filter_dc_and_notch() -> None:
    fs = 500
    t = np.arange(fs * 2, dtype=np.float64)[:, None] / fs
    # 50Hz line noise + 10Hz signal + 1000uV DC offset
    raw = (1000.0 + 25.0 * np.sin(2.0 * math.pi * 10.0 * t) + 40.0 * np.sin(2.0 * math.pi * 50.0 * t)).astype(
        np.float32
    )
    filt = StreamFilter()
    filt.configure(FilterConfig(detrend=True, notch_hz=50.0, highpass_hz=1.0, lowpass_hz=45.0), fs=fs, n_channels=1)
    out = filt.process(raw)
    assert out.shape == raw.shape
    assert np.all(np.isfinite(out))
    # Tail half should have DC removed and 50Hz strongly attenuated
    tail = out[fs:]
    assert abs(float(np.mean(tail))) < 5.0
    fft_vals = np.abs(np.fft.rfft(tail[:, 0]))
    freqs = np.fft.rfftfreq(tail.shape[0], d=1.0 / fs)
    amp_10 = float(fft_vals[np.argmin(np.abs(freqs - 10.0))])
    amp_50 = float(fft_vals[np.argmin(np.abs(freqs - 50.0))])
    assert amp_50 < amp_10 * 0.25


def _tone_amplitudes(samples: np.ndarray, fs: int, targets: list[float]) -> list[float]:
    fft_vals = np.abs(np.fft.rfft(samples))
    freqs = np.fft.rfftfreq(samples.shape[0], d=1.0 / fs)
    return [float(fft_vals[np.argmin(np.abs(freqs - f))]) for f in targets]


def test_stream_filter_bandpass_and_bandstop_1_46hz() -> None:
    fs = 500
    t = np.arange(fs * 3, dtype=np.float64)[:, None] / fs
    raw = (
        25.0 * np.sin(2.0 * math.pi * 0.3 * t)
        + 30.0 * np.sin(2.0 * math.pi * 10.0 * t)
        + 30.0 * np.sin(2.0 * math.pi * 80.0 * t)
    ).astype(np.float32)

    raw_tail = raw[fs * 2 :, 0]
    raw_03, raw_10, raw_80 = _tone_amplitudes(raw_tail, fs, [0.3, 10.0, 80.0])

    bp = StreamFilter()
    bp.configure(
        FilterConfig(mode="bandpass", low_hz=1.0, high_hz=46.0, detrend=False, notch_hz=None, order=4),
        fs=fs,
        n_channels=1,
    )
    bp_out = bp.process(raw)
    bp_03, bp_10, bp_80 = _tone_amplitudes(bp_out[fs * 2 :, 0], fs, [0.3, 10.0, 80.0])
    assert bp_10 > raw_10 * 0.8
    assert bp_03 < bp_10 * 0.15
    assert bp_80 < bp_10 * 0.2

    bs = StreamFilter()
    bs.configure(
        FilterConfig(mode="bandstop", low_hz=1.0, high_hz=46.0, detrend=False, notch_hz=None, order=4),
        fs=fs,
        n_channels=1,
    )
    bs_out = bs.process(raw)
    _bs_03, bs_10, bs_80 = _tone_amplitudes(bs_out[fs * 2 :, 0], fs, [0.3, 10.0, 80.0])
    assert bs_80 > raw_80 * 0.8
    assert bs_10 < bs_80 * 0.05


def test_stream_filter_per_channel_overrides_and_state_preservation() -> None:
    fs = 500
    t = np.arange(fs * 4, dtype=np.float64) / fs
    sig = (25.0 * np.sin(2.0 * math.pi * 10.0 * t) + 25.0 * np.sin(2.0 * math.pi * 80.0 * t)).astype(
        np.float32
    )
    chunk_all = np.column_stack([sig, sig, sig])

    cfg1 = FilterConfig.from_dict(
        {
            "mode": "bandpass",
            "low_hz": 1.0,
            "high_hz": 46.0,
            "detrend": False,
            "notch_hz": None,
            "order": 4,
            "channel_overrides": {
                "5": {"mode": "bandstop", "low_hz": 1.0, "high_hz": 46.0, "detrend": False, "notch_hz": None},
                "7": {"mode": "off", "detrend": False, "notch_hz": None},
            },
        }
    )
    filt = StreamFilter()
    filt.configure(cfg1, fs=fs, n_channels=3, channel_ids=[2, 5, 7])
    out1 = filt.process(chunk_all[: fs * 3])
    tail = out1[fs * 2 :]

    ch2_10, ch2_80 = _tone_amplitudes(tail[:, 0], fs, [10.0, 80.0])
    ch5_10, ch5_80 = _tone_amplitudes(tail[:, 1], fs, [10.0, 80.0])
    ch7_10, ch7_80 = _tone_amplitudes(tail[:, 2], fs, [10.0, 80.0])

    # hw=2 follows global bandpass (keeps 10Hz, rejects 80Hz)
    assert ch2_80 < ch2_10 * 0.2
    # hw=5 uses bandstop override (rejects 10Hz, keeps 80Hz)
    assert ch5_10 < ch5_80 * 0.05
    # hw=7 uses off override (keeps both)
    assert ch7_10 > ch2_10 * 0.8 and ch7_80 > ch5_80 * 0.8

    # Update only hw=5 override -> hw=2 must continue smoothly without reset spike
    cfg2 = FilterConfig.from_dict(
        {
            "mode": "bandpass",
            "low_hz": 1.0,
            "high_hz": 46.0,
            "detrend": False,
            "notch_hz": None,
            "order": 4,
            "channel_overrides": {
                "5": {"mode": "off", "detrend": False, "notch_hz": None},
                "7": {"mode": "off", "detrend": False, "notch_hz": None},
            },
        }
    )
    filt.update_config(cfg2)
    out2 = filt.process(chunk_all[fs * 3 :])
    # Compare first 50 samples against steady-state tail amplitude (no huge initial spike)
    assert float(np.max(np.abs(out2[:50, 0]))) < 35.0
    next_10, next_80 = _tone_amplitudes(out2[:, 1], fs, [10.0, 80.0])
    assert next_10 > next_80 * 0.8


def test_filter_api_validation_and_override_persistence(tmp_path: Path) -> None:
    prev_file = settings_store.settings_file
    test_file = tmp_path / "settings.json"
    settings_store.set_settings_file(test_file)
    try:
        with TestClient(app) as client:
            r_bad = client.post(
                "/api/session/filter",
                json={"mode": "bandstop", "low_hz": 50.0, "high_hz": 10.0, "detrend": True},
            )
            assert r_bad.status_code == 400

            r_ok = client.post(
                "/api/session/filter",
                json={
                    "mode": "bandpass",
                    "low_hz": 1.0,
                    "high_hz": 46.0,
                    "detrend": True,
                    "notch_hz": 50.0,
                    "channel_overrides": {
                        "0": {
                            "mode": "bandstop",
                            "low_hz": 1.0,
                            "high_hz": 46.0,
                            "detrend": False,
                            "notch_hz": None,
                        }
                    },
                },
            )
            assert r_ok.status_code == 200
            filt_state = r_ok.json()["filter"]
            assert filt_state["mode"] == "bandpass"
            assert filt_state["low_hz"] == 1.0
            assert filt_state["high_hz"] == 46.0
            assert filt_state["channel_overrides"]["0"]["mode"] == "bandstop"

            r_put1 = client.put(
                "/api/settings",
                json={
                    "waveform": {
                        "filter": {
                            "mode": "bandpass",
                            "low_hz": 1.0,
                            "high_hz": 46.0,
                            "channel_overrides": {
                                "0": {
                                    "mode": "bandstop",
                                    "low_hz": 1.0,
                                    "high_hz": 46.0,
                                    "detrend": False,
                                    "notch_hz": None,
                                }
                            },
                        }
                    }
                },
            )
            assert r_put1.status_code == 200
            assert "0" in r_put1.json()["settings"]["waveform"]["filter"]["channel_overrides"]

            # Clearing channel_overrides must atomically delete previous keys on disk
            r_put2 = client.put(
                "/api/settings",
                json={"waveform": {"filter": {"channel_overrides": {}}}},
            )
            assert r_put2.status_code == 200
            assert r_put2.json()["settings"]["waveform"]["filter"]["channel_overrides"] == {}
            assert SettingsStore(test_file).load()["waveform"]["filter"]["channel_overrides"] == {}
    finally:
        settings_store.set_settings_file(prev_file)
        sync_session_filter_from_settings()


def test_health_and_catalog() -> None:
    with TestClient(app) as client:
        r_health = client.get("/api/health")
        assert r_health.status_code == 200
        health = r_health.json()
        assert health["status"] == "ok"

        r_cat = client.get("/api/devices/catalog")
        assert r_cat.status_code == 200
        keys = {d["device_key"] for d in r_cat.json()["devices"]}
        assert {
            "mock",
            "irecorder",
            "ifocus",
            "dfocus",
            "econalpha",
            "isensyss",
            "isensysc",
        } <= keys


def test_spa_served_when_built() -> None:
    static_index = REPO_ROOT / "web_app" / "backend" / "static" / "index.html"
    if not static_index.is_file():
        return
    with TestClient(app) as client:
        r = client.get("/")
        assert r.status_code == 200
        assert '<div id="app">' in r.text


def test_mock_session_and_ws_binary_stream(tmp_path: Path) -> None:
    prev_montages_dir = montage_store.montages_dir
    montage_store.set_montages_dir(tmp_path)
    try:
        with TestClient(app) as client:
            r_scan = client.post("/api/devices/scan", json={"device_key": "mock"})
            assert r_scan.status_code == 200
            assert len(r_scan.json()["devices"]) == 1

            r_conn = client.post(
                "/api/session/connect",
                json={"device_key": "mock", "target": "SIM-001", "fs": 500, "subtype": "Mock-8"},
            )
            assert r_conn.status_code == 200
            conn_data = r_conn.json()
            assert conn_data["state"] == "IDLE"
            assert len(conn_data["channels"]) == 8

            with client.websocket_connect("/ws/stream") as ws:
                initial = ws.receive_json()
                assert initial["type"] == "status"

                r_start = client.post("/api/session/acquisition/start")
                assert r_start.status_code == 200
                assert r_start.json()["state"] == "SIGNAL"

                r_filt = client.post(
                    "/api/session/filter",
                    json={"detrend": True, "notch_hz": 50.0, "highpass_hz": 1.0, "lowpass_hz": 45.0},
                )
                assert r_filt.status_code == 200

                binary_frame = None
                for _ in range(30):
                    msg = ws.receive()
                    if msg.get("bytes") is not None:
                        binary_frame = msg["bytes"]
                        break
                assert binary_frame is not None
                magic, ver, _flags, ch_count, sample_count, display_fs, _ts = struct.unpack(
                    "<2sBBIIfd", binary_frame[:24]
                )
                assert magic == b"EX"
                assert ver == 1
                assert ch_count == 8
                assert sample_count > 0
                assert display_fs == 500.0
                assert len(binary_frame) == 24 + ch_count * sample_count * 4

                r_imp = client.post("/api/session/impedance/start")
                assert r_imp.status_code == 200
                assert r_imp.json()["state"] == "IMPEDANCE"

                imp_msg = None
                for _ in range(20):
                    msg = ws.receive()
                    if msg.get("text") is not None:
                        import json

                        parsed = json.loads(msg["text"])
                        if parsed.get("type") == "impedance":
                            imp_msg = parsed
                            break
                assert imp_msg is not None
                assert len(imp_msg["values"]) == 8
                assert len(imp_msg["statuses"]) == 8
                assert imp_msg["has_frame"] is True
                assert imp_msg["is_fresh"] is True
                assert imp_msg["frame_seq"] >= 1
                assert imp_msg["poll_seq"] >= 1
                assert imp_msg["active"] is True
                assert imp_msg["detected_count"] == 7
                assert imp_msg["open_count"] == 1
                assert imp_msg["pending_count"] == 0
                assert imp_msg["total_count"] == 8
                assert imp_msg["expected_refresh_ms"] == 1000
                assert imp_msg["stale_threshold_ms"] >= 6000
                assert imp_msg["statuses"][-1] == "open"
                assert imp_msg["values"][-1] is None

                r_imp_stop = client.post("/api/session/impedance/stop")
                assert r_imp_stop.status_code == 200
                assert r_imp_stop.json()["state"] == "IDLE"
                snap = session.last_impedance_snapshot()
                assert snap is not None
                assert snap["active"] is False
                assert snap["has_frame"] is True

            # Verify a newly connected WS client receives the stopped impedance snapshot
            with client.websocket_connect("/ws/stream") as ws2:
                first_msg = ws2.receive_json()
                assert first_msg["type"] == "status"
                second_msg = ws2.receive_json()
                assert second_msg["type"] == "impedance"
                assert second_msg["active"] is False
                assert second_msg["has_frame"] is True

            r_disc = client.post("/api/session/disconnect")
            assert r_disc.status_code == 200
            assert r_disc.json()["state"] == "DISCONNECTED"
    finally:
        session.shutdown()
        montage_store.set_montages_dir(prev_montages_dir)


def test_montage_persistence_and_channel_limit(tmp_path: Path) -> None:
    prev_dir = montage_store.montages_dir
    montage_store.set_montages_dir(tmp_path)
    try:
        with TestClient(app) as client:
            r_list = client.get("/api/montages")
            assert r_list.status_code == 200
            presets = r_list.json()["presets"]
            assert any(p["id"] == "builtin_mi_8ch" and p["builtin"] for p in presets)

            # Save a custom 4-channel montage
            slots = [
                {"hw_index": 0, "label": "O1", "enabled": True},
                {"hw_index": 1, "label": "Oz", "enabled": True},
                {"hw_index": 2, "label": "O2", "enabled": True},
                {"hw_index": 3, "label": "Pz", "enabled": True},
            ]
            r_save = client.post(
                "/api/montages",
                json={
                    "name": "SSVEP 4导测试",
                    "description": "unit test",
                    "max_channels": 8,
                    "montage_system": "10-20",
                    "channels": slots,
                },
            )
            assert r_save.status_code == 200
            saved = r_save.json()["preset"]
            assert saved["id"].startswith("user_")
            assert saved["builtin"] is False

            # Reload list and confirm persistence
            r_list2 = client.get("/api/montages")
            assert r_list2.status_code == 200
            assert any(p["id"] == saved["id"] for p in r_list2.json()["presets"])

            # Connect Mock-8 and apply custom 4-channel layout
            r_conn = client.post(
                "/api/session/connect",
                json={"device_key": "mock", "target": "SIM-001", "fs": 500, "subtype": "Mock-8"},
            )
            assert r_conn.status_code == 200
            assert r_conn.json()["max_channels"] == 8

            # Exceeding 8-channel hardware limit must return 400
            too_many = [{"hw_index": i, "label": f"CH{i}", "enabled": True} for i in range(10)]
            r_over = client.post("/api/session/channels", json={"channels": too_many})
            assert r_over.status_code == 400

            # Apply 4-channel preset
            r_apply = client.post(
                "/api/session/channels",
                json={"channels": slots, "preset_id": saved["id"]},
            )
            assert r_apply.status_code == 200
            applied = r_apply.json()
            assert applied["channels"] == ["O1", "Oz", "O2", "Pz"]
            assert len(applied["channel_layout"]) == 8
            assert applied["active_preset_id"] == saved["id"]

            # Verify last_used recorded
            r_list3 = client.get("/api/montages")
            assert r_list3.json()["last_used"].get("mock:Mock-8") == saved["id"]

            # Start acquisition & verify WS binary frame reports ch_count == 4
            with client.websocket_connect("/ws/stream") as ws:
                ws.receive_json()
                assert client.post("/api/session/acquisition/start").status_code == 200

                # Changing channels during SIGNAL must be rejected
                r_busy = client.post("/api/session/channels", json={"channels": slots})
                assert r_busy.status_code == 400

                frame_bytes = None
                for _ in range(30):
                    msg = ws.receive()
                    if msg.get("bytes") is not None:
                        frame_bytes = msg["bytes"]
                        break
                assert frame_bytes is not None
                magic, _ver, _flags, ch_count, sample_count, _dfs, _ts = struct.unpack(
                    "<2sBBIIfd", frame_bytes[:24]
                )
                assert magic == b"EX"
                assert ch_count == 4
                assert sample_count > 0

            # Deleting builtin must fail; deleting user preset must succeed
            assert client.delete("/api/montages/builtin_mi_8ch").status_code == 400
            assert client.delete(f"/api/montages/{saved['id']}").status_code == 200
    finally:
        session.shutdown()
        montage_store.set_montages_dir(prev_dir)


def test_settings_persistence(tmp_path: Path) -> None:
    prev_file = settings_store.settings_file
    test_file = tmp_path / "settings.json"
    settings_store.set_settings_file(test_file)
    try:
        with TestClient(app) as client:
            r_get = client.get("/api/settings")
            assert r_get.status_code == 200
            defaults = r_get.json()["settings"]
            assert defaults["theme"] == "dark"
            assert defaults["locale"] == "zh"
            assert defaults["waveform"]["window_sec"] == 5

            r_put = client.put(
                "/api/settings",
                json={
                    "theme": "light",
                    "locale": "en",
                    "waveform": {
                        "window_sec": 20,
                        "scale_uv": 200,
                    },
                },
            )
            assert r_put.status_code == 200
            updated = r_put.json()["settings"]
            assert updated["theme"] == "light"
            assert updated["locale"] == "en"
            assert updated["waveform"]["window_sec"] == 20
            assert updated["waveform"]["scale_uv"] == 200
            assert updated["waveform"]["page_size"] == 16
            assert updated["waveform"]["filter"]["notch_hz"] == 50.0

            # Verify persisted on disk across fresh SettingsStore instance
            reloaded = SettingsStore(test_file).load()
            assert reloaded["theme"] == "light"
            assert reloaded["locale"] == "en"
            assert reloaded["waveform"]["window_sec"] == 20

            r_reset = client.post("/api/settings/reset")
            assert r_reset.status_code == 200
            assert r_reset.json()["settings"]["locale"] == "zh"
            assert r_reset.json()["settings"]["waveform"]["window_sec"] == 5
    finally:
        settings_store.set_settings_file(prev_file)
        sync_session_filter_from_settings()


def test_linux_deb_rpm_packaging_script_and_opt_fallback(
    tmp_path: Path, monkeypatch
) -> None:
    import importlib.util
    import sys

    script_path = Path(__file__).resolve().parent.parent / "scripts" / "build_linux_packages.py"
    spec = importlib.util.spec_from_file_location("build_linux_packages", script_path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules["build_linux_packages"] = mod
    spec.loader.exec_module(mod)

    assert mod.normalize_version("v0.1.145") == "0.1.145"
    assert mod.normalize_version("tcipa-v1.2.3") == "1.2.3"
    assert mod.normalize_version("refs/tags/v2.0") == "2.0"
    assert mod.normalize_version("main") == "1.0.0"

    for app_key in ("econexg", "tcipa"):
        meta = mod.APP_META[app_key]
        fake_dist = tmp_path / f"dist_{app_key}"
        fake_dist.mkdir()
        (fake_dist / meta.binary_name).write_bytes(b"#!/bin/sh\necho ok\n")
        stage = mod.stage_filesystem(meta, fake_dist, tmp_path / f"stage_{app_key}")
        assert (stage / "opt" / meta.pkg_name / meta.binary_name).is_file()
        assert (stage / "usr" / "bin" / meta.pkg_name).is_file()
        assert (stage / "usr" / "share" / "applications" / f"{meta.pkg_name}.desktop").is_file()
        assert (stage / "etc" / "udev" / "rules.d" / meta.udev_filename).is_file()

        for arch, expected_deb, expected_rpm in (
            ("amd64", "amd64", "x86_64"),
            ("arm64", "arm64", "aarch64"),
            ("loongarch64", "loongarch64", "loongarch64"),
            ("loong64", "loong64", "loongarch64"),
        ):
            assert mod.ARCH_MAP[arch]["deb"] == expected_deb
            assert mod.ARCH_MAP[arch]["rpm"] == expected_rpm
            ctrl = mod.render_deb_control(meta, "0.1.145", expected_deb, 1024)
            assert f"Package: {meta.pkg_name}" in ctrl
            assert f"Architecture: {expected_deb}" in ctrl
            rpm_spec = mod.render_rpm_spec(meta, "0.1.145", expected_rpm, stage)
            assert "AutoReqProv:    no" in rpm_spec
            assert "%global __os_install_post %{nil}" in rpm_spec
            assert f"ExclusiveArch:  {expected_rpm}" in rpm_spec

    # Verify _model_dump helper works for both Pydantic v2 (model_dump) and v1 (dict)
    from web_app.backend import main as econ_main

    class _FakeV1Model:
        def dict(self):
            return {"ok": "v1"}

    class _FakeV2Model:
        def model_dump(self):
            return {"ok": "v2"}

    assert econ_main._model_dump(_FakeV1Model()) == {"ok": "v1"}  # type: ignore[arg-type]
    assert econ_main._model_dump(_FakeV2Model()) == {"ok": "v2"}  # type: ignore[arg-type]

    # Verify frozen runtime directory rules across writable dir, /opt/, macOS .app, and env override

    monkeypatch.delenv("ECONEXG_DATA_DIR", raising=False)

    # 1. Read-only /opt/ install falls back to ~/eConEXG-Web/user_data
    monkeypatch.setattr(sys, "executable", "/opt/econexg-web/eConEXG-Web")
    assert econ_main.resolve_frozen_runtime_dir() == Path.home() / "eConEXG-Web" / "user_data"

    # 2. Writable portable folder stores dedicated user_data/ beside the executable
    portable_dir = tmp_path / "portable_econexg"
    portable_dir.mkdir()
    monkeypatch.setattr(sys, "executable", str(portable_dir / "eConEXG-Web"))
    assert econ_main.resolve_frozen_runtime_dir() == portable_dir.resolve() / "user_data"

    # 3. macOS .app inside a writable user folder stores sibling eConEXG-Web_data/ outside the .app
    app_exe = tmp_path / "EEG_Apps" / "eConEXG-Web.app" / "Contents" / "MacOS" / "eConEXG-Web"
    app_exe.parent.mkdir(parents=True)
    monkeypatch.setattr(sys, "executable", str(app_exe))
    assert econ_main.resolve_frozen_runtime_dir() == (tmp_path / "EEG_Apps").resolve() / "eConEXG-Web_data"

    # 4. macOS .app under /Applications falls back to ~/eConEXG-Web/user_data
    monkeypatch.setattr(sys, "executable", "/Applications/eConEXG-Web.app/Contents/MacOS/eConEXG-Web")
    assert econ_main.resolve_frozen_runtime_dir() == Path.home() / "eConEXG-Web" / "user_data"

    # 5. Explicit ECONEXG_DATA_DIR env var always wins
    custom_dir = tmp_path / "custom_data"
    monkeypatch.setenv("ECONEXG_DATA_DIR", str(custom_dir))
    assert econ_main.resolve_frozen_runtime_dir() == custom_dir.resolve()

    # 6. One-time legacy migration moves flat settings/montages/recordings into user_data/ safely
    legacy_root = tmp_path / "legacy_install"
    legacy_root.mkdir()
    (legacy_root / "settings.json").write_text('{"theme":"light"}', encoding="utf-8")
    (legacy_root / "montages").mkdir()
    (legacy_root / "montages" / "_last_used.json").write_text("{}", encoding="utf-8")
    (legacy_root / "recordings").mkdir()
    (legacy_root / "recordings" / "a.bdf").write_bytes(b"bdf")
    target_user_data = legacy_root / "user_data"

    migrated = econ_main.migrate_legacy_data_dir(target_user_data)
    assert set(migrated) == {"settings.json", "montages", "recordings"}
    assert (target_user_data / "settings.json").is_file()
    assert (target_user_data / "montages" / "_last_used.json").is_file()
    assert (target_user_data / "recordings" / "a.bdf").is_file()

    # Subsequent migration must not overwrite existing files in user_data/
    (legacy_root / "settings.json").write_text('{"theme":"dark"}', encoding="utf-8")
    assert econ_main.migrate_legacy_data_dir(target_user_data) == []
    assert (target_user_data / "settings.json").read_text(encoding="utf-8") == '{"theme":"light"}'


def test_impedance_classification_and_freshness_detection() -> None:
    import math
    from web_app.backend.adapters.base import classify_impedance_values
    from web_app.backend.adapters.irecorder import IRecorderAdapter

    cleaned, statuses = classify_impedance_values([5400.123, math.inf, math.nan, -10.0, None, 0.0])
    assert cleaned == [5400.12, None, None, None, None, 0.0]
    assert statuses == ["ok", "open", "open", "open", "open", "ok"]

    class _FakeIRecorderDev:
        def __init__(self) -> None:
            self.imp: list[float] | None = None

        def start_acquisition_impedance(self) -> None:
            pass

        def get_impedance(self) -> list[float] | None:
            return self.imp

    adapter = IRecorderAdapter()
    fake = _FakeIRecorderDev()
    adapter._dev = fake  # type: ignore[assignment]

    # Before first frame arrives: waiting (values=None, is_fresh=False)
    adapter.start_impedance()
    r0 = adapter.read_impedance_snapshot()
    assert r0.values is None
    assert r0.is_fresh is False
    assert r0.expected_refresh_ms == 2000

    # First hardware frame arrives -> is_fresh=True
    frame1 = [6200.0, math.inf]
    fake.imp = frame1
    r1 = adapter.read_impedance_snapshot()
    assert r1.values == [6200.0, None]
    assert r1.statuses == ["ok", "open"]
    assert r1.is_fresh is True

    # Polling again while hardware still returns cached list object -> is_fresh=False
    r2 = adapter.read_impedance_snapshot()
    assert r2.values == [6200.0, None]
    assert r2.is_fresh is False

    # Hardware computes next 2s window (brand new list object) -> is_fresh=True
    frame2 = [4800.0, 12300.0]
    fake.imp = frame2
    r3 = adapter.read_impedance_snapshot()
    assert r3.values == [4800.0, 12300.0]
    assert r3.statuses == ["ok", "ok"]
    assert r3.is_fresh is True

    # Restarting impedance while driver still holds frame2 ignores stale buffer until new frame arrives
    adapter.start_impedance()
    r_stale = adapter.read_impedance_snapshot()
    assert r_stale.values is None
    assert r_stale.is_fresh is False

    frame3 = [4100.0, 9900.0]
    fake.imp = frame3
    r4 = adapter.read_impedance_snapshot()
    assert r4.values == [4100.0, 9900.0]
    assert r4.is_fresh is True


def test_last_used_layout_auto_restored_on_reconnect(tmp_path: Path) -> None:
    import json

    prev_dir = montage_store.montages_dir
    montage_store.set_montages_dir(tmp_path)
    try:
        with TestClient(app) as client:
            # 1. Legacy _last_used.json only (no _last_layouts.json) should auto-restore on connect
            (tmp_path / "_last_used.json").write_text(
                json.dumps({"mock:Mock-8": "builtin_mi_8ch"}), encoding="utf-8"
            )
            r_conn1 = client.post(
                "/api/session/connect",
                json={"device_key": "mock", "target": "SIM-001", "fs": 500, "subtype": "Mock-8"},
            )
            assert r_conn1.status_code == 200
            st1 = r_conn1.json()
            assert st1["channels"] == ["FC3", "FC4", "C3", "Cz", "C4", "CP3", "CP4", "Pz"]
            assert st1["active_preset_id"] == "builtin_mi_8ch"
            assert st1["extra"].get("restored_layout") is True

            # 2. Apply an UNNAMED custom layout (preset_id=None) -> disconnect -> reconnect
            custom_slots = [
                {"hw_index": 0, "label": "Fp1", "enabled": True},
                {"hw_index": 1, "label": "Fp2", "enabled": True},
                {"hw_index": 2, "label": "C3", "enabled": True},
                {"hw_index": 3, "label": "C4", "enabled": True},
                {"hw_index": 4, "label": "O1", "enabled": True},
            ]
            r_apply = client.post(
                "/api/session/channels",
                json={"channels": custom_slots, "preset_id": None},
            )
            assert r_apply.status_code == 200
            assert r_apply.json()["channels"] == ["Fp1", "Fp2", "C3", "C4", "O1"]
            assert r_apply.json()["active_preset_id"] is None

            r_list = client.get("/api/montages")
            assert r_list.status_code == 200
            last_layouts = r_list.json().get("last_layouts", {})
            assert "mock:Mock-8" in last_layouts
            assert last_layouts["mock:Mock-8"]["preset_id"] is None

            assert client.post("/api/session/disconnect").status_code == 200

            r_conn2 = client.post(
                "/api/session/connect",
                json={"device_key": "mock", "target": "SIM-001", "fs": 500, "subtype": "Mock-8"},
            )
            assert r_conn2.status_code == 200
            st2 = r_conn2.json()
            assert st2["channels"] == ["Fp1", "Fp2", "C3", "C4", "O1"]
            assert st2["active_preset_id"] is None
            assert st2["extra"].get("restored_layout") is True

            # 3. Apply a named preset -> disconnect -> reconnect -> auto-restored with preset_id
            ssvep_slots = [
                {"hw_index": i, "label": lbl, "enabled": True}
                for i, lbl in enumerate(["PO7", "PO3", "POz", "PO4", "PO8", "O1", "Oz", "O2"])
            ]
            assert (
                client.post(
                    "/api/session/channels",
                    json={"channels": ssvep_slots, "preset_id": "builtin_ssvep_8ch"},
                ).status_code
                == 200
            )
            assert client.post("/api/session/disconnect").status_code == 200

            r_conn3 = client.post(
                "/api/session/connect",
                json={"device_key": "mock", "target": "SIM-001", "fs": 500, "subtype": "Mock-8"},
            )
            assert r_conn3.status_code == 200
            st3 = r_conn3.json()
            assert st3["channels"] == ["PO7", "PO3", "POz", "PO4", "PO8", "O1", "Oz", "O2"]
            assert st3["active_preset_id"] == "builtin_ssvep_8ch"
            assert st3["extra"].get("restored_layout") is True
    finally:
        session.shutdown()
        montage_store.set_montages_dir(prev_dir)


def test_phase_continuous_decimation_and_waveform_display_settings(tmp_path: Path) -> None:
    from web_app.backend.core.signal_proc import decimate_chunk_with_phase

    # Streaming irregular chunk sizes with decim=4 must equal exact full-array [::4]
    full = np.arange(100, dtype=np.float32).reshape(50, 2)
    chunks = [full[:7], full[7:9], full[9:22], full[22:23], full[23:50]]
    phase = 0
    outs = []
    for c in chunks:
        disp, phase = decimate_chunk_with_phase(c, decim=4, phase=phase)
        if disp.shape[0] > 0:
            outs.append(disp)
    merged = np.vstack(outs)
    np.testing.assert_array_equal(merged, full[::4])

    # Verify waveform sweep_mode / line_width defaults & persistence
    prev_file = settings_store.settings_file
    settings_store.set_settings_file(tmp_path / "settings.json")
    try:
        with TestClient(app) as client:
            r_get = client.get("/api/settings")
            assert r_get.status_code == 200
            wf = r_get.json()["settings"]["waveform"]
            assert wf["sweep_mode"] == "sweep"
            assert wf["line_width"] == "normal"

            r_put = client.put(
                "/api/settings",
                json={"waveform": {"sweep_mode": "scroll", "line_width": "thin"}},
            )
            assert r_put.status_code == 200
            wf2 = r_put.json()["settings"]["waveform"]
            assert wf2["sweep_mode"] == "scroll"
            assert wf2["line_width"] == "thin"
    finally:
        settings_store.set_settings_file(prev_file)


def test_bdf_filename_always_includes_timestamp() -> None:
    from datetime import datetime
    from web_app.backend.core.session import build_bdf_filename

    fixed_now = datetime(2026, 12, 4, 18, 25, 45)
    assert build_bdf_filename("wzh", "SIM-001", now=fixed_now) == "wzh_20261204_182545.bdf"
    assert build_bdf_filename("wzh.bdf", "SIM-001", now=fixed_now) == "wzh_20261204_182545.bdf"
    assert build_bdf_filename("wzh.BDF", "SIM-001", now=fixed_now) == "wzh_20261204_182545.bdf"
    assert (
        build_bdf_filename("wzh_20261204_180000.bdf", "SIM-001", now=fixed_now)
        == "wzh_20261204_180000.bdf"
    )
    assert build_bdf_filename("", "SIM-001", now=fixed_now) == "SIM-001_20261204_182545.bdf"
    assert build_bdf_filename(None, "iRecorder W16", now=fixed_now) == "iRecorder_W16_20261204_182545.bdf"
    assert build_bdf_filename("../sub/wzh test", "SIM-001", now=fixed_now) == "wzh_test_20261204_182545.bdf"
