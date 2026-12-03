from __future__ import annotations

import json
import os
import socket
import threading
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen


@dataclass(frozen=True)
class NetworkConfig:
    amap_api_key: str = ""
    upload_url: str = ""
    upload_token: str = ""
    timeout_seconds: float = 2.0

    @classmethod
    def from_environment(cls) -> "NetworkConfig":
        try:
            timeout = float(os.environ.get("TCIPA_NETWORK_TIMEOUT_SECONDS", "2"))
        except ValueError:
            timeout = 2.0
        return cls(
            amap_api_key=os.environ.get("TCIPA_AMAP_API_KEY", "").strip(),
            upload_url=os.environ.get("TCIPA_UPLOAD_URL", "").strip(),
            upload_token=os.environ.get("TCIPA_UPLOAD_TOKEN", "").strip(),
            timeout_seconds=max(0.1, min(timeout, 30.0)),
        )

    def public_metadata(self) -> dict[str, Any]:
        return {
            "environment_lookup_enabled": bool(self.amap_api_key),
            "upload_enabled": bool(self.upload_url),
            "upload_scheme": self.upload_url.split(":", 1)[0].lower() if self.upload_url else None,
            "timeout_seconds": self.timeout_seconds,
        }


@dataclass(frozen=True)
class NetworkResult:
    status: str
    retryable: bool
    error_type: str | None = None
    message: str | None = None
    data: dict[str, Any] | None = None

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def _network_failure(exc: BaseException) -> NetworkResult:
    retryable = isinstance(exc, (TimeoutError, socket.timeout, URLError))
    if isinstance(exc, HTTPError):
        retryable = exc.code == 429 or 500 <= exc.code < 600
    return NetworkResult(
        status="failed",
        retryable=retryable,
        error_type=type(exc).__name__,
        message=str(exc),
    )


def fetch_environment(config: NetworkConfig) -> NetworkResult:
    if not config.amap_api_key:
        return NetworkResult(status="disabled", retryable=False)
    try:
        location_query = urlencode({"key": config.amap_api_key})
        with urlopen(f"https://restapi.amap.com/v3/ip?{location_query}", timeout=config.timeout_seconds) as response:
            location = json.load(response)
        adcode = location.get("adcode")
        if not adcode:
            raise ValueError("定位接口未返回 adcode")
        weather_query = urlencode({"key": config.amap_api_key, "city": adcode, "extensions": "base"})
        with urlopen(
            f"https://restapi.amap.com/v3/weather/weatherInfo?{weather_query}",
            timeout=config.timeout_seconds,
        ) as response:
            weather = json.load(response)
        lives = weather.get("lives") or []
        if not lives:
            raise ValueError("天气接口未返回 lives 数据")
        live = lives[0]
        return NetworkResult(status="completed", retryable=False, data={
            key: live.get(key) for key in (
                "province", "city", "weather", "temperature", "winddirection", "windpower", "humidity"
            )
        })
    except BaseException as exc:
        return _network_failure(exc)


class BackgroundEnvironmentTask:
    """Daemonized lookup that never blocks trial presentation or process shutdown."""

    def __init__(self, config: NetworkConfig):
        self.config = config
        self._result: NetworkResult | None = None
        self._thread = threading.Thread(target=self._run, name="tcipa-environment", daemon=True)

    def start(self) -> None:
        self._thread.start()

    def _run(self) -> None:
        self._result = fetch_environment(self.config)

    def collect(self, timeout: float | None = None) -> NetworkResult:
        self._thread.join(self.config.timeout_seconds * 2 + 0.5 if timeout is None else timeout)
        if self._thread.is_alive():
            return NetworkResult(
                status="timeout", retryable=True, error_type="TimeoutError", message="环境信息后台任务超时"
            )
        return self._result or NetworkResult(
            status="failed", retryable=True, error_type="UnknownError", message="环境信息任务未返回结果"
        )


def upload_files(config: NetworkConfig, files: list[Path]) -> NetworkResult:
    if not config.upload_url:
        return NetworkResult(status="disabled", retryable=False)
    if not config.upload_url.lower().startswith("https://"):
        return NetworkResult(
            status="failed",
            retryable=False,
            error_type="InsecureUploadURL",
            message="TCIPA_UPLOAD_URL 必须使用 HTTPS；不再接受明文 FTP/HTTP",
        )
    uploaded: list[str] = []
    try:
        for path in files:
            target = f"{config.upload_url.rstrip('/')}/{quote(path.name)}"
            headers = {"Content-Type": "application/octet-stream"}
            if config.upload_token:
                headers["Authorization"] = f"Bearer {config.upload_token}"
            request = Request(target, data=path.read_bytes(), headers=headers, method="PUT")
            with urlopen(request, timeout=config.timeout_seconds) as response:
                if response.status < 200 or response.status >= 300:
                    raise HTTPError(target, response.status, "upload failed", response.headers, None)
            uploaded.append(path.name)
        return NetworkResult(status="completed", retryable=False, data={"uploaded_files": uploaded})
    except BaseException as exc:
        result = _network_failure(exc)
        return NetworkResult(
            status=result.status,
            retryable=result.retryable,
            error_type=result.error_type,
            message=result.message,
            data={"uploaded_files": uploaded},
        )
