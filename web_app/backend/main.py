from __future__ import annotations

import asyncio
import os
import shutil
import socket
import sys
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from fastapi import Body, FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .adapters.registry import get_catalog
from .adapters.triggerbox import TriggerController
from .core.montage_store import MontageStore
from .core.session import AcquisitionSession
from .core.settings_store import SettingsStore
from .core.signal_proc import FilterConfig


def resolve_static_dir() -> Path:
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return Path(sys._MEIPASS) / "static"
    return Path(__file__).resolve().parent / "static"


def _is_dir_writable(directory: Path) -> bool:
    try:
        if not directory.is_dir():
            return False
        probe = directory / f".econexg_write_probe_{os.getpid()}"
        probe.write_text("", encoding="utf-8")
        probe.unlink()
        return True
    except OSError:
        return False


def _find_macos_app_bundle(path: Path) -> Optional[Path]:
    for parent in path.parents:
        if parent.name.endswith(".app"):
            return parent
    return None


def resolve_frozen_runtime_dir() -> Path:
    env_dir = os.environ.get("ECONEXG_DATA_DIR", "").strip()
    if env_dir:
        return Path(env_dir).expanduser().resolve()

    exe_path = Path(sys.executable).resolve()
    exe_dir = exe_path.parent
    exe_posix = exe_dir.as_posix()
    exe_lower = exe_posix.lower()

    # macOS .app bundle: never write inside .app; prefer sibling folder if writable, else ~/eConEXG-Web/user_data
    if ".app/Contents/MacOS" in exe_posix:
        bundle = _find_macos_app_bundle(exe_path)
        if bundle is not None:
            sibling_parent = bundle.parent
            sp_posix = sibling_parent.as_posix()
            if (
                not sp_posix.startswith(("/Applications", "/System/"))
                and "AppTranslocation" not in sp_posix
                and _is_dir_writable(sibling_parent)
            ):
                return sibling_parent / "eConEXG-Web_data"
        return Path.home() / "eConEXG-Web" / "user_data"

    # System read-only install locations (/opt, /usr, Windows Program Files)
    if (
        exe_posix.startswith(("/opt/", "/usr/"))
        or "/program files/" in exe_lower
        or "/program files (x86)/" in exe_lower
        or not _is_dir_writable(exe_dir)
    ):
        return Path.home() / "eConEXG-Web" / "user_data"

    return exe_dir / "user_data"


def resolve_data_dir() -> Path:
    env_dir = os.environ.get("ECONEXG_DATA_DIR", "").strip()
    if env_dir:
        return Path(env_dir).expanduser().resolve()
    if getattr(sys, "frozen", False):
        return resolve_frozen_runtime_dir()
    return Path(__file__).resolve().parent.parent / "user_data"


def migrate_legacy_data_dir(data_dir: Path) -> list[str]:
    """One-time safe migration from flat legacy sibling files into dedicated user_data/."""
    if data_dir.name != "user_data":
        return []
    legacy_root = data_dir.parent
    if not legacy_root.is_dir():
        return []

    migrated: list[str] = []
    candidates = (("settings.json", False), ("montages", True), ("recordings", True))
    for name, is_dir in candidates:
        src = legacy_root / name
        dst = data_dir / name
        if dst.exists():
            continue
        if is_dir:
            if not src.is_dir():
                continue
            try:
                has_items = any(src.iterdir())
            except OSError:
                continue
            if not has_items:
                continue
        else:
            if not src.is_file():
                continue
        try:
            data_dir.mkdir(parents=True, exist_ok=True)
            shutil.move(str(src), str(dst))
            migrated.append(name)
        except OSError:
            continue
    return migrated


def resolve_recordings_dir() -> Path:
    return resolve_data_dir() / "recordings"


def resolve_montages_dir() -> Path:
    return resolve_data_dir() / "montages"


def resolve_settings_file() -> Path:
    return resolve_data_dir() / "settings.json"


def _get_lan_urls(port: Optional[int]) -> list[str]:
    ips: list[str] = []
    try:
        hostname = socket.gethostname()
        for info in socket.getaddrinfo(hostname, None, family=socket.AF_INET):
            ip = info[4][0]
            if not ip.startswith("127.") and ip not in ips:
                ips.append(ip)
    except OSError:
        pass
    suffix = f":{port}" if port else ""
    return [f"http://{ip}{suffix}" for ip in ips]


def _model_dump(model: BaseModel) -> Dict[str, Any]:
    """Return dict from a Pydantic v1 or v2 BaseModel (supports Rust-free v1 on LoongArch)."""
    if hasattr(model, "model_dump"):
        return model.model_dump()  # type: ignore[no-any-return]
    return model.dict()  # type: ignore[no-any-return]


class ScanRequest(BaseModel):
    device_key: str
    subtype: Optional[str] = None


class ConnectRequest(BaseModel):
    device_key: str
    target: Optional[str] = None
    fs: int = 500
    subtype: Optional[str] = None


class ChannelFilterOverrideModel(BaseModel):
    mode: str = "bandpass"
    low_hz: Optional[float] = None
    high_hz: Optional[float] = None
    detrend: bool = True
    notch_hz: Optional[float] = None
    order: int = 4


class FilterRequest(BaseModel):
    detrend: bool = True
    notch_hz: Optional[float] = None
    mode: Optional[str] = None
    low_hz: Optional[float] = None
    high_hz: Optional[float] = None
    order: int = 4
    highpass_hz: Optional[float] = None
    lowpass_hz: Optional[float] = None
    channel_overrides: Dict[str, ChannelFilterOverrideModel] = Field(
        default_factory=dict
    )


class BdfStartRequest(BaseModel):
    filename: Optional[str] = None


class MarkerLabelRequest(BaseModel):
    label: str = Field(..., min_length=1, max_length=64)


class LslToggleRequest(BaseModel):
    enabled: bool


class ExtraActionRequest(BaseModel):
    action: str
    params: Dict[str, Any] = Field(default_factory=dict)


class TriggerConnectRequest(BaseModel):
    kind: str  # wired | wireless | light_stimulator
    port: Optional[str] = None


class TriggerMarkerRequest(BaseModel):
    code: int = Field(..., ge=1, le=255)


class LightModeRequest(BaseModel):
    mode: str  # vep | erp
    freqs: List[float] = Field(default_factory=lambda: [10.0, 12.0, 15.0, 0.0, 0.0, 0.0])
    erp_freq: float = 10.0


class ChannelSlotModel(BaseModel):
    hw_index: int = Field(..., ge=0)
    label: str = ""
    enabled: bool = True


class SaveMontageRequest(BaseModel):
    id: Optional[str] = None
    name: str = Field(..., min_length=1, max_length=80)
    description: str = Field("", max_length=200)
    max_channels: int = Field(..., ge=1, le=256)
    montage_system: str = "10-10"
    channels: List[ChannelSlotModel]


class ApplyChannelsRequest(BaseModel):
    channels: List[ChannelSlotModel]
    preset_id: Optional[str] = None


_active_data_dir = resolve_data_dir()
_migrated_items = migrate_legacy_data_dir(_active_data_dir)
if _migrated_items:
    print(
        f"[eConEXG-Web] Migrated legacy data ({', '.join(_migrated_items)}) into {_active_data_dir}",
        flush=True,
    )

session = AcquisitionSession(recordings_dir=_active_data_dir / "recordings")
montage_store = MontageStore(montages_dir=_active_data_dir / "montages")
settings_store = SettingsStore(settings_file=_active_data_dir / "settings.json")
trigger_ctrl = TriggerController()


def set_data_dir(path: Path) -> None:
    global _active_data_dir
    resolved = path.expanduser().resolve()
    _active_data_dir = resolved
    session.set_recordings_dir(resolved / "recordings")
    montage_store.set_montages_dir(resolved / "montages")
    settings_store.set_settings_file(resolved / "settings.json")
    sync_session_filter_from_settings()


def get_data_dir() -> Path:
    return _active_data_dir


def sync_session_filter_from_settings() -> None:
    loaded = settings_store.load()
    filt = loaded.get("waveform", {}).get("filter", {})
    cfg = FilterConfig.from_dict(filt if isinstance(filt, dict) else {})
    try:
        cfg.validate(session._fs)
        session.update_filter(cfg)
    except ValueError:
        session.update_filter(FilterConfig())


sync_session_filter_from_settings()
_shutdown_hook: Optional[Callable[[], None]] = None
_runtime_info: dict[str, Any] = {"host": "127.0.0.1", "port": None}


def set_shutdown_hook(hook: Callable[[], None]) -> None:
    global _shutdown_hook
    _shutdown_hook = hook


def set_runtime_info(host: str, port: int) -> None:
    _runtime_info["host"] = host
    _runtime_info["port"] = port


@asynccontextmanager
async def lifespan(_app: FastAPI):
    yield
    session.shutdown()
    try:
        trigger_ctrl.disconnect()
    except Exception:
        pass


app = FastAPI(title="eConEXG Web Console", version="0.1.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/api/health")
def health() -> dict[str, Any]:
    port = _runtime_info.get("port")
    return {
        "status": "ok",
        "host": _runtime_info.get("host"),
        "port": port,
        "lan_urls": _get_lan_urls(port),
        "static_ready": (resolve_static_dir() / "index.html").exists(),
        "data_dir": str(_active_data_dir),
    }


@app.get("/api/devices/catalog")
def devices_catalog() -> dict[str, Any]:
    return get_catalog()


@app.post("/api/devices/scan")
def devices_scan(req: ScanRequest) -> dict[str, Any]:
    try:
        devices = session.scan(req.device_key, req.subtype)
        return {"devices": devices}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/session/status")
def session_status() -> dict[str, Any]:
    return session.status()


@app.post("/api/session/connect")
def session_connect(req: ConnectRequest) -> dict[str, Any]:
    try:
        status = session.connect(
            device_key=req.device_key,
            target=req.target,
            fs=req.fs,
            subtype=req.subtype,
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    # Auto-restore the last applied electrode layout for this device/subtype
    dev_key = status.get("device_key")
    if dev_key:
        saved_layout = montage_store.get_last_layout(str(dev_key), status.get("subtype"))
        max_ch = int(status.get("max_channels", 0) or 0)
        if saved_layout and isinstance(saved_layout.get("channels"), list) and max_ch > 0:
            saved_channels = saved_layout["channels"]
            valid_for_dev = (
                len(saved_channels) <= max_ch
                and all(0 <= int(s.get("hw_index", -1)) < max_ch for s in saved_channels)
                and any(bool(s.get("enabled", True)) for s in saved_channels)
            )
            if valid_for_dev:
                try:
                    preset_id = saved_layout.get("preset_id")
                    # Ensure referenced preset still exists; otherwise still restore slots as custom
                    if preset_id and montage_store.get_preset(str(preset_id)) is None:
                        preset_id = None
                    status = session.apply_channel_layout(
                        layout=saved_channels,
                        preset_id=preset_id,
                        restored_name=str(saved_layout.get("preset_name") or "上次自定义布置"),
                    )
                except Exception:
                    # Never block device connection if a saved layout cannot be applied
                    pass
    return status


@app.post("/api/session/disconnect")
def session_disconnect() -> dict[str, Any]:
    return session.disconnect()


@app.post("/api/session/acquisition/start")
def session_acquisition_start() -> dict[str, Any]:
    try:
        return session.start_acquisition()
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/session/acquisition/stop")
def session_acquisition_stop() -> dict[str, Any]:
    try:
        return session.stop_acquisition()
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/session/impedance/start")
def session_impedance_start() -> dict[str, Any]:
    try:
        return session.start_impedance()
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/session/impedance/stop")
def session_impedance_stop() -> dict[str, Any]:
    try:
        return session.stop_impedance()
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/session/filter")
def session_filter(req: FilterRequest) -> dict[str, Any]:
    try:
        cfg = FilterConfig.from_dict(_model_dump(req))
        return session.update_filter(cfg)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/settings")
def get_settings() -> dict[str, Any]:
    return {
        "settings": settings_store.load(),
        "settings_file": str(settings_store.settings_file),
    }


@app.put("/api/settings")
def update_settings(patch: Dict[str, Any] = Body(...)) -> dict[str, Any]:
    try:
        return {"settings": settings_store.update(patch)}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/settings/reset")
def reset_settings() -> dict[str, Any]:
    fresh = settings_store.reset()
    sync_session_filter_from_settings()
    return {"settings": fresh}


@app.get("/api/montages")
def list_montages() -> dict[str, Any]:
    return {
        "presets": montage_store.list_presets(),
        "last_used": montage_store.get_last_used_map(),
        "last_layouts": montage_store.get_last_layouts_map(),
        "montages_dir": str(montage_store.montages_dir),
    }


@app.post("/api/montages")
def save_montage(req: SaveMontageRequest) -> dict[str, Any]:
    try:
        preset = montage_store.save_preset(
            name=req.name,
            channels=[_model_dump(slot) for slot in req.channels],
            max_channels=req.max_channels,
            montage_system=req.montage_system,
            description=req.description,
            preset_id=req.id,
        )
        return {"preset": preset}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.delete("/api/montages/{preset_id}")
def delete_montage(preset_id: str) -> dict[str, Any]:
    try:
        montage_store.delete_preset(preset_id)
        return {"ok": True}
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/session/channels")
def session_channels(req: ApplyChannelsRequest) -> dict[str, Any]:
    try:
        status = session.apply_channel_layout(
            layout=[_model_dump(slot) for slot in req.channels],
            preset_id=req.preset_id,
        )
        if status.get("device_key") and status.get("channel_layout"):
            preset_name: Optional[str] = None
            montage_system: Optional[str] = None
            if req.preset_id:
                preset_obj = montage_store.get_preset(req.preset_id)
                if preset_obj is not None:
                    preset_name = str(preset_obj.get("name", "")) or None
                    montage_system = str(preset_obj.get("montage_system", "")) or None
            if montage_system is None:
                cur_settings = settings_store.load()
                montage_system = str(cur_settings.get("montage", {}).get("system", "10-10"))
            montage_store.set_last_layout(
                device_key=str(status["device_key"]),
                subtype=status.get("subtype"),
                channels=status["channel_layout"],
                max_channels=int(status.get("max_channels", len(status["channel_layout"]))),
                preset_id=req.preset_id,
                preset_name=preset_name,
                montage_system=montage_system,
            )
        return status
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/session/bdf/start")
def session_bdf_start(req: BdfStartRequest) -> dict[str, Any]:
    try:
        return session.start_bdf(req.filename)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/session/bdf/stop")
def session_bdf_stop() -> dict[str, Any]:
    try:
        return session.stop_bdf()
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/session/bdf/marker")
def session_bdf_marker(req: MarkerLabelRequest) -> dict[str, Any]:
    try:
        session.send_bdf_marker(req.label)
        return {"ok": True}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/session/lsl")
def session_lsl(req: LslToggleRequest) -> dict[str, Any]:
    try:
        return session.set_lsl(req.enabled)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/session/action")
def session_action(req: ExtraActionRequest) -> dict[str, Any]:
    try:
        return session.extra_action(req.action, req.params)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/trigger/ports")
def trigger_ports() -> dict[str, Any]:
    return {"ports": trigger_ctrl.list_ports()}


@app.get("/api/trigger/status")
def trigger_status() -> dict[str, Any]:
    return trigger_ctrl.status()


@app.post("/api/trigger/connect")
def trigger_connect(req: TriggerConnectRequest) -> dict[str, Any]:
    try:
        return trigger_ctrl.connect(req.kind, req.port)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/trigger/disconnect")
def trigger_disconnect() -> dict[str, Any]:
    return trigger_ctrl.disconnect()


@app.post("/api/trigger/marker")
def trigger_marker(req: TriggerMarkerRequest) -> dict[str, Any]:
    try:
        trigger_ctrl.send_marker(req.code)
        return {"ok": True, "code": req.code}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/trigger/light")
def trigger_light(req: LightModeRequest) -> dict[str, Any]:
    try:
        if req.mode == "vep":
            trigger_ctrl.set_light_vep(req.freqs)
        elif req.mode == "erp":
            trigger_ctrl.set_light_erp(req.erp_freq)
        else:
            raise ValueError(f"Unsupported light mode: {req.mode}")
        return {"ok": True}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/system/shutdown")
async def system_shutdown() -> dict[str, Any]:
    async def _delayed_exit() -> None:
        await asyncio.sleep(0.15)
        session.shutdown()
        try:
            trigger_ctrl.disconnect()
        except Exception:
            pass
        if _shutdown_hook is not None:
            _shutdown_hook()

    asyncio.create_task(_delayed_exit())
    return {"ok": True, "message": "Shutting down server."}


@app.websocket("/ws/stream")
async def ws_stream(websocket: WebSocket) -> None:
    await websocket.accept()
    loop = asyncio.get_running_loop()
    sub = session.subscribe(loop)
    try:
        await websocket.send_json({"type": "status", "status": session.status()})
        imp_snapshot = session.last_impedance_snapshot()
        if imp_snapshot is not None:
            await websocket.send_json(imp_snapshot)
        while True:
            item = await sub.queue.get()
            if isinstance(item, (bytes, bytearray)):
                await websocket.send_bytes(bytes(item))
            else:
                await websocket.send_json(item)
    except WebSocketDisconnect:
        pass
    finally:
        session.unsubscribe(sub)


_STATIC_DIR = resolve_static_dir()
_ASSETS_DIR = _STATIC_DIR / "assets"
if _ASSETS_DIR.is_dir():
    app.mount("/assets", StaticFiles(directory=str(_ASSETS_DIR)), name="assets")


@app.get("/{full_path:path}")
def serve_spa(full_path: str):
    if full_path.startswith("api/") or full_path.startswith("ws/"):
        raise HTTPException(status_code=404, detail="Not found")

    if _STATIC_DIR.is_dir():
        candidate = (_STATIC_DIR / full_path).resolve()
        if (
            full_path
            and candidate.is_file()
            and str(candidate).startswith(str(_STATIC_DIR.resolve()))
        ):
            return FileResponse(str(candidate))
        index_file = _STATIC_DIR / "index.html"
        if index_file.is_file():
            return FileResponse(str(index_file))

    return JSONResponse(
        status_code=503,
        content={
            "detail": "Frontend build not found in web_app/backend/static/. Run `npm run build` inside web_app/frontend/.",
        },
    )
