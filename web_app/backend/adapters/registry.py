from __future__ import annotations

import platform
from typing import Any, Type

from .base import BaseDeviceAdapter
from .exg_serial import DFocusAdapter, EConAlphaAdapter, IFocusAdapter
from .irecorder import IRecorderAdapter
from .isensys import ISensysCAdapter, ISensysSAdapter
from .mock_adapter import MockAdapter

ADAPTER_CLASSES: list[Type[BaseDeviceAdapter]] = [
    MockAdapter,
    IRecorderAdapter,
    IFocusAdapter,
    DFocusAdapter,
    EConAlphaAdapter,
    ISensysSAdapter,
    ISensysCAdapter,
]

ADAPTER_MAP: dict[str, Type[BaseDeviceAdapter]] = {
    cls.capabilities().device_key: cls for cls in ADAPTER_CLASSES
}


def get_adapter_cls(device_key: str) -> Type[BaseDeviceAdapter]:
    if device_key not in ADAPTER_MAP:
        raise ValueError(f"Unknown device key: {device_key}")
    return ADAPTER_MAP[device_key]


def get_catalog() -> dict[str, Any]:
    return {
        "host_os": platform.system(),
        "host_arch": platform.machine(),
        "devices": [cls.capabilities().to_dict() for cls in ADAPTER_CLASSES],
    }
