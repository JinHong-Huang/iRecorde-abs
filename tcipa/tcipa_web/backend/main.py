from __future__ import annotations

import asyncio
import sys
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Callable, Dict, Optional

from fastapi import Body, FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .core.models import (
    DEFAULT_TRIGGER_CODES,
    TriggerConfig,
    VALID_BUTTON_LAYOUTS,
    VALID_COLUMNS,
    VALID_DIFFICULTIES,
    VALID_DURATIONS,
    VALID_FIGURE_COUNTS,
    VALID_HURST_FIT_METHODS,
    VALID_INPUT_MODES,
    VALID_ROWS,
    VALID_SEQUENCE_SOURCES,
    VALID_TRIGGER_MODES,
    VALID_TRIGGER_STRATEGIES,
)
from .core.paths import FIGURE_DIR, RULE_IMAGE, SYMBOL_TYPES
from .core.session import TcipaSessionManager
from .core.tcipa_logic import GENDERS, IDENTITY_TYPES, INFECTION_OPTIONS


def resolve_static_dir() -> Path:
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return Path(sys._MEIPASS) / "static"
    return Path(__file__).resolve().parent / "static"


manager = TcipaSessionManager()
_shutdown_hook: Optional[Callable[[], None]] = None


def set_shutdown_hook(hook: Optional[Callable[[], None]]) -> None:
    global _shutdown_hook
    _shutdown_hook = hook


def _model_dump(model: BaseModel) -> Dict[str, Any]:
    """Return dict from a Pydantic v1 or v2 BaseModel (supports Rust-free v1 on LoongArch)."""
    if hasattr(model, "model_dump"):
        return model.model_dump()  # type: ignore[no-any-return]
    return model.dict()  # type: ignore[no-any-return]


class TriggerConnectRequest(BaseModel):
    mode: str = "wireless"
    port: str = ""
    relay_url: str = "http://127.0.0.1:18080"
    strategy: str = "stimulus"
    min_interval_ms: int = 55
    codes: Dict[str, int] = Field(default_factory=lambda: dict(DEFAULT_TRIGGER_CODES))


class TriggerTestRequest(BaseModel):
    code: int = Field(1, ge=1, le=255)
    label: str = "manual_test"


class StartSessionRequest(BaseModel):
    participant: Dict[str, Any]
    config: Optional[Dict[str, Any]] = None


class SessionActionRequest(BaseModel):
    session_id: Optional[str] = None


class PresentedRequest(BaseModel):
    page_number: int
    index: int
    session_id: Optional[str] = None


class RespondRequest(BaseModel):
    decision: str
    rt_seconds: float
    wall_time: Optional[str] = None
    session_id: Optional[str] = None


@asynccontextmanager
async def lifespan(_app: FastAPI):
    yield
    manager.trigger.disconnect()


app = FastAPI(title="TCIPA Web Experiment Console", version="1.0.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

if FIGURE_DIR.is_dir():
    app.mount("/assets/figures", StaticFiles(directory=str(FIGURE_DIR)), name="figures")


@app.get("/api/health")
def api_health() -> dict[str, Any]:
    static_dir = resolve_static_dir()
    return {
        "status": "ok",
        "static_ready": (static_dir / "index.html").is_file(),
        "figure_dir_ready": FIGURE_DIR.is_dir() and RULE_IMAGE.is_file(),
        "data_dir": str(manager._data_dir),
        "user_data_dir": str(manager._config_file.parent),
    }


@app.get("/api/meta")
def api_meta() -> dict[str, Any]:
    return {
        "options": {
            "rows": list(VALID_ROWS),
            "columns": list(VALID_COLUMNS),
            "symbol_types": list(SYMBOL_TYPES),
            "figure_counts": list(VALID_FIGURE_COUNTS),
            "difficulties": list(VALID_DIFFICULTIES),
            "sequence_sources": list(VALID_SEQUENCE_SOURCES),
            "durations": list(VALID_DURATIONS),
            "input_modes": list(VALID_INPUT_MODES),
            "button_layouts": list(VALID_BUTTON_LAYOUTS),
            "hurst_fit_methods": list(VALID_HURST_FIT_METHODS),
            "trigger_modes": list(VALID_TRIGGER_MODES),
            "trigger_strategies": list(VALID_TRIGGER_STRATEGIES),
            "identity_types": list(IDENTITY_TYPES),
            "genders": list(GENDERS),
            "infection_options": list(INFECTION_OPTIONS),
        },
        "default_trigger_codes": dict(DEFAULT_TRIGGER_CODES),
        "rule_image_url": "/assets/figures/rule.png",
    }


@app.get("/api/config")
def get_config() -> dict[str, Any]:
    return {"config": manager.get_config()}


@app.put("/api/config")
def put_config(payload: Dict[str, Any] = Body(...)) -> dict[str, Any]:
    try:
        updated = manager.update_config(payload)
        manager._broadcast(manager.monitor_snapshot())
        return {"config": updated}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/config/reset")
def reset_config() -> dict[str, Any]:
    updated = manager.reset_config()
    manager._broadcast(manager.monitor_snapshot())
    return {"config": updated}


@app.get("/api/trigger/ports")
def trigger_ports() -> dict[str, Any]:
    return {"ports": manager.trigger.list_ports()}


@app.get("/api/trigger/status")
def trigger_status() -> dict[str, Any]:
    return manager.trigger.status()


@app.post("/api/trigger/connect")
def trigger_connect(req: TriggerConnectRequest) -> dict[str, Any]:
    try:
        req_data = _model_dump(req)
        cfg = TriggerConfig.from_dict(req_data)
        status = manager.trigger.connect(cfg)
        current_cfg = manager.get_config()
        current_cfg["trigger"] = req_data
        manager.update_config(current_cfg)
        manager._broadcast(manager.monitor_snapshot())
        return status
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/trigger/disconnect")
def trigger_disconnect() -> dict[str, Any]:
    st = manager.trigger.disconnect()
    manager._broadcast(manager.monitor_snapshot())
    return st


@app.post("/api/trigger/test")
def trigger_test(req: TriggerTestRequest) -> dict[str, Any]:
    try:
        evt = manager.trigger.send(req.code, label=req.label, force=True)
        manager._broadcast(manager.monitor_snapshot())
        return {"event": evt, "status": manager.trigger.status()}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/session/state")
def session_state() -> dict[str, Any]:
    return manager.monitor_snapshot()


@app.get("/api/session/{session_id}")
def session_detail(session_id: str) -> dict[str, Any]:
    try:
        return manager.get_session_detail(session_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post("/api/session/start")
def session_start(req: StartSessionRequest, request: Request) -> dict[str, Any]:
    try:
        client_ip = request.client.host if request.client else ""
        return manager.start_session(req.participant, req.config, client_ip=client_ip)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/session/begin")
def session_begin(
    req: Optional[SessionActionRequest] = Body(default=None),
    session_id: Optional[str] = None,
) -> dict[str, Any]:
    try:
        sid = (req.session_id if req else None) or session_id
        return manager.begin_session(session_id=sid)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/session/presented")
def session_presented(req: PresentedRequest) -> dict[str, Any]:
    return manager.mark_presented(req.page_number, req.index, session_id=req.session_id)


@app.post("/api/session/respond")
def session_respond(req: RespondRequest) -> dict[str, Any]:
    try:
        return manager.record_response(
            req.decision, req.rt_seconds, req.wall_time, session_id=req.session_id
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/session/abort")
def session_abort(
    req: Optional[SessionActionRequest] = Body(default=None),
    session_id: Optional[str] = None,
) -> dict[str, Any]:
    try:
        sid = (req.session_id if req else None) or session_id
        return manager.finish_session(aborted=True, session_id=sid)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/session/complete")
def session_complete(
    req: Optional[SessionActionRequest] = Body(default=None),
    session_id: Optional[str] = None,
) -> dict[str, Any]:
    try:
        sid = (req.session_id if req else None) or session_id
        return manager.finish_session(aborted=False, session_id=sid)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/session/reset")
def session_reset(
    req: Optional[SessionActionRequest] = Body(default=None),
    session_id: Optional[str] = None,
) -> dict[str, Any]:
    sid = (req.session_id if req else None) or session_id
    return manager.reset_to_idle(session_id=sid)


@app.delete("/api/monitor/sessions/{session_id}")
def delete_monitor_session(session_id: str) -> dict[str, Any]:
    try:
        return manager.remove_session(session_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/monitor/sessions/clear")
def clear_finished_monitor_sessions() -> dict[str, Any]:
    return manager.clear_finished_sessions()


@app.get("/api/files")
def list_files() -> dict[str, Any]:
    return {"files": manager.list_files()}


@app.get("/api/files/{file_path:path}")
def download_file(file_path: str) -> FileResponse:
    try:
        path = manager.resolve_download_path(file_path)
        return FileResponse(path, filename=path.name)
    except (ValueError, FileNotFoundError) as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post("/api/system/shutdown")
async def system_shutdown() -> dict[str, Any]:
    manager.trigger.disconnect()
    if _shutdown_hook is not None:
        loop = asyncio.get_running_loop()
        loop.call_later(0.15, _shutdown_hook)
    return {"ok": True, "message": "TCIPA server shutting down."}


@app.websocket("/ws/monitor")
async def ws_monitor(websocket: WebSocket) -> None:
    await websocket.accept()
    loop = asyncio.get_running_loop()
    sub = manager.subscribe(loop)
    try:
        await websocket.send_json(manager.monitor_snapshot())
        while True:
            item = await sub.queue.get()
            await websocket.send_json(item)
    except WebSocketDisconnect:
        pass
    finally:
        manager.unsubscribe(sub)


@app.get("/{full_path:path}")
def serve_spa(full_path: str) -> Any:
    if full_path.startswith("api/") or full_path.startswith("assets/figures/"):
        raise HTTPException(status_code=404, detail="Not found")
    static_dir = resolve_static_dir()
    if static_dir.is_dir():
        target = (static_dir / full_path).resolve()
        if (
            full_path
            and str(target).startswith(str(static_dir.resolve()))
            and target.is_file()
        ):
            return FileResponse(target)
        index_html = static_dir / "index.html"
        if index_html.is_file():
            return FileResponse(index_html)
    return JSONResponse(
        {
            "message": "TCIPA Web frontend is not built yet. Run `make build-frontend` or `make dev`."
        },
        status_code=200,
    )
