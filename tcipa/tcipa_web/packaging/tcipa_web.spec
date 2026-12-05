# -*- mode: python ; coding: utf-8 -*-
from __future__ import annotations

import os
import platform
from pathlib import Path

TCIPA_WEB_ROOT = Path(SPECPATH).resolve().parent
STATIC_DIR = TCIPA_WEB_ROOT / "backend" / "static"
LAUNCHER = TCIPA_WEB_ROOT / "backend" / "launcher.py"

_LOCAL_FIGURE_DIR = TCIPA_WEB_ROOT / "assets" / "figure"
_LEGACY_FIGURE_DIR = TCIPA_WEB_ROOT.parent / "PsychoPy4TCIPA" / "figure"
FIGURE_DIR = _LOCAL_FIGURE_DIR if _LOCAL_FIGURE_DIR.is_dir() else _LEGACY_FIGURE_DIR

_LOCAL_SYMBOL_TABLE = TCIPA_WEB_ROOT / "assets" / "SZU-SymbolTable-3G808.txt"
_LEGACY_SYMBOL_TABLE = TCIPA_WEB_ROOT.parent / "PsychoPy4TCIPA" / "SZU-SymbolTable-3G808.txt"
SYMBOL_TABLE = _LOCAL_SYMBOL_TABLE if _LOCAL_SYMBOL_TABLE.is_file() else _LEGACY_SYMBOL_TABLE

CURR_OS = platform.system()

if not (STATIC_DIR / "index.html").is_file():
    raise FileNotFoundError(
        f"TCIPA Web frontend build not found at {STATIC_DIR}. "
        "Run `npm run build` in tcipa/tcipa_web/frontend/ before running PyInstaller."
    )

if not (FIGURE_DIR / "rule.png").is_file():
    raise FileNotFoundError(f"TCIPA figure assets not found at {FIGURE_DIR}.")

if not SYMBOL_TABLE.is_file():
    raise FileNotFoundError(f"TCIPA symbol table not found at {SYMBOL_TABLE}.")

datas = [
    (str(STATIC_DIR), "static"),
    (str(FIGURE_DIR), "assets/figure"),
    (str(SYMBOL_TABLE), "assets"),
]
binaries = []
hiddenimports = [
    "uvicorn",
    "uvicorn.logging",
    "uvicorn.loops",
    "uvicorn.loops.auto",
    "uvicorn.loops.asyncio",
    "uvicorn.protocols",
    "uvicorn.protocols.http",
    "uvicorn.protocols.http.auto",
    "uvicorn.protocols.http.h11_impl",
    "uvicorn.protocols.websockets",
    "uvicorn.protocols.websockets.auto",
    "uvicorn.protocols.websockets.websockets_impl",
    "uvicorn.lifespan",
    "uvicorn.lifespan.on",
    "websockets",
    "serial",
    "serial.tools",
    "serial.tools.list_ports",
    "backend",
    "backend.main",
    "backend.core",
    "backend.core.paths",
    "backend.core.models",
    "backend.core.tcipa_logic",
    "backend.core.hurst",
    "backend.core.storage",
    "backend.core.trigger",
    "backend.core.session",
]

use_noconsole = (
    os.environ.get("TCIPA_NOCONSOLE", "1" if CURR_OS == "Darwin" else "0") == "1"
)

a = Analysis(
    [str(LAUNCHER)],
    pathex=[str(TCIPA_WEB_ROOT)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        "tkinter",
        "PyQt5",
        "PyQt6",
        "PySide2",
        "PySide6",
        "matplotlib",
        "psychopy",
        "scipy",
        "pandas",
    ],
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="TCIPA-Web",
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
    name="TCIPA-Web",
)

if CURR_OS == "Darwin":
    app = BUNDLE(
        coll,
        name="TCIPA-Web.app",
        icon=None,
        bundle_identifier="com.econexg.tcipaweb",
        info_plist={
            "CFBundleName": "TCIPA-Web",
            "CFBundleDisplayName": "TCIPA Web",
            "CFBundleShortVersionString": "1.0.0",
            "NSHighResolutionCapable": True,
        },
    )
