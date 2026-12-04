from __future__ import annotations

import argparse
import io
import socket
import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path

import uvicorn


def _ensure_src_on_path() -> None:
    if getattr(sys, "frozen", False):
        return
    repo_root = Path(__file__).resolve().parent.parent.parent
    src_dir = repo_root / "src"
    if str(repo_root) not in sys.path:
        sys.path.insert(0, str(repo_root))
    if str(src_dir) not in sys.path:
        sys.path.insert(0, str(src_dir))


def _ensure_stdio() -> None:
    if sys.stdout is None:
        sys.stdout = io.StringIO()
    if sys.stderr is None:
        sys.stderr = io.StringIO()


def _find_free_port(host: str, preferred: int = 18080) -> int:
    bind_host = "0.0.0.0" if host == "0.0.0.0" else "127.0.0.1"
    for port in range(preferred, preferred + 50):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                sock.bind((bind_host, port))
                return port
            except OSError:
                continue
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind((bind_host, 0))
        return int(sock.getsockname()[1])


def _open_browser_when_ready(url: str) -> None:
    health_url = f"{url}/api/health"
    for _ in range(40):
        try:
            with urllib.request.urlopen(health_url, timeout=0.5) as resp:
                if resp.status == 200:
                    webbrowser.open(url)
                    return
        except Exception:
            time.sleep(0.15)


def main() -> None:
    _ensure_src_on_path()
    _ensure_stdio()

    if len(sys.argv) >= 3 and sys.argv[1] == "--macos-bt-bridge":
        from eConEXG.iRecorder.physical_interface.bt_macos_bridge import (
            main as bt_bridge_main,
        )

        raise SystemExit(bt_bridge_main(sys.argv[2:]))

    parser = argparse.ArgumentParser(description="eConEXG Web Console Server")
    parser.add_argument("--host", default="127.0.0.1", help="Bind host (use 0.0.0.0 for LAN)")
    parser.add_argument("--port", type=int, default=0, help="Port (0 = auto-select free port)")
    parser.add_argument("--no-browser", action="store_true", help="Do not open browser automatically")
    parser.add_argument(
        "--data-dir",
        default=None,
        help="Unified user data directory (contains settings.json, montages/, recordings/)",
    )
    parser.add_argument("--recordings-dir", default=None, help="Directory for saved BDF files")
    parser.add_argument("--montages-dir", default=None, help="Directory for saved montage presets")
    parser.add_argument("--settings-file", default=None, help="Path to persisted settings.json")
    args = parser.parse_args()

    from web_app.backend.main import (
        app,
        get_data_dir,
        montage_store,
        session,
        set_data_dir,
        set_runtime_info,
        set_shutdown_hook,
        settings_store,
        sync_session_filter_from_settings,
    )

    if args.data_dir:
        set_data_dir(Path(args.data_dir))
    if args.recordings_dir:
        session.set_recordings_dir(Path(args.recordings_dir).resolve())
    if args.montages_dir:
        montage_store.set_montages_dir(Path(args.montages_dir).resolve())
    if args.settings_file:
        settings_store.set_settings_file(Path(args.settings_file).resolve())
        sync_session_filter_from_settings()

    print(f"eConEXG Web data directory: {get_data_dir()}", flush=True)

    port = args.port if args.port > 0 else _find_free_port(args.host, preferred=18080)
    set_runtime_info(args.host, port)

    browser_host = "127.0.0.1" if args.host == "0.0.0.0" else args.host
    url = f"http://{browser_host}:{port}"

    log_config = {
        "version": 1,
        "disable_existing_loggers": False,
        "formatters": {
            "default": {
                "format": "%(asctime)s [%(levelname)s] %(name)s: %(message)s",
            }
        },
        "handlers": {
            "console": {
                "class": "logging.StreamHandler",
                "formatter": "default",
                "stream": "ext://sys.stdout",
            }
        },
        "root": {"level": "INFO", "handlers": ["console"]},
        "loggers": {
            "uvicorn": {"level": "INFO", "handlers": ["console"], "propagate": False},
            "uvicorn.error": {"level": "INFO", "handlers": ["console"], "propagate": False},
            "uvicorn.access": {"level": "WARNING", "handlers": ["console"], "propagate": False},
        },
    }

    config = uvicorn.Config(
        app,
        host=args.host,
        port=port,
        log_config=log_config,
        access_log=False,
    )
    server = uvicorn.Server(config)

    def _request_exit() -> None:
        server.should_exit = True

    set_shutdown_hook(_request_exit)

    print(f"eConEXG Web Console running at: {url}", flush=True)
    if args.host == "0.0.0.0":
        print("LAN access enabled. Check /api/health or header bar for LAN URLs.", flush=True)

    if not args.no_browser:
        threading.Thread(
            target=_open_browser_when_ready,
            args=(url,),
            daemon=True,
        ).start()

    server.run()


if __name__ == "__main__":
    main()
