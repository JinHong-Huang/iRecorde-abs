# -*- mode: python ; coding: utf-8 -*-
from __future__ import annotations

import ctypes.util
import os
import platform
from pathlib import Path

from PyInstaller.utils.hooks import (
    collect_binaries,
    collect_data_files,
    collect_submodules,
)

REPO_ROOT = Path(SPECPATH).resolve().parent.parent
SRC_DIR = REPO_ROOT / "src"
STATIC_DIR = REPO_ROOT / "web_app" / "backend" / "static"
LAUNCHER = REPO_ROOT / "web_app" / "backend" / "launcher.py"

if not (STATIC_DIR / "index.html").is_file():
    raise FileNotFoundError(
        f"Vue frontend build not found at {STATIC_DIR}. "
        "Run `npm run build` in web_app/frontend/ before running PyInstaller."
    )

datas = [(str(STATIC_DIR), "static")]
binaries = []
hiddenimports = [
    "uvicorn",
    "uvicorn.logging",
    "uvicorn.loops",
    "uvicorn.loops.auto",
    "uvicorn.protocols",
    "uvicorn.protocols.http",
    "uvicorn.protocols.http.auto",
    "uvicorn.protocols.websockets",
    "uvicorn.protocols.websockets.auto",
    "uvicorn.lifespan",
    "uvicorn.lifespan.on",
    "websockets",
    "serial",
    "serial.tools",
    "serial.tools.list_ports",
    "web_app.backend.main",
    "web_app.backend.core.montage_store",
    "web_app.backend.core.settings_store",
    "web_app.backend.core.session",
    "web_app.backend.core.signal_proc",
    "web_app.backend.adapters.base",
    "web_app.backend.adapters.registry",
    "web_app.backend.adapters.mock_adapter",
    "web_app.backend.adapters.irecorder",
    "web_app.backend.adapters.exg_serial",
    "web_app.backend.adapters.isensys",
    "web_app.backend.adapters.triggerbox",
]

for pkg in ["eConEXG", "pylsl", "pyedflib"]:
    try:
        binaries += collect_binaries(pkg)
        datas += collect_data_files(pkg)
        hiddenimports += collect_submodules(pkg)
    except Exception:
        pass

if platform.system() == "Linux":
    candidates = [
        "/usr/lib/x86_64-linux-gnu/libusb-1.0.so.0",
        "/lib/x86_64-linux-gnu/libusb-1.0.so.0",
        "/usr/lib64/libusb-1.0.so.0",
    ]
    found = ctypes.util.find_library("usb-1.0")
    if found and os.path.isabs(found):
        candidates.insert(0, found)
    for lib_path in candidates:
        if os.path.isfile(lib_path):
            binaries.append((lib_path, "."))
            break

use_noconsole = os.environ.get("ECONEXG_NOCONSOLE", "0") == "1"

a = Analysis(
    [str(LAUNCHER)],
    pathex=[str(REPO_ROOT), str(SRC_DIR)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["tkinter", "PyQt5", "PyQt6", "PySide2", "PySide6", "matplotlib"],
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="eConEXG-Web",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=not use_noconsole,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="eConEXG-Web",
)
