# -*- mode: python ; coding: utf-8 -*-
from __future__ import annotations

import ctypes.util
import importlib.util
import os
import platform
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_all, collect_dynamic_libs

REPO_ROOT = Path(SPECPATH).resolve().parent.parent
SRC_DIR = REPO_ROOT / "src"
STATIC_DIR = REPO_ROOT / "web_app" / "backend" / "static"
LAUNCHER = REPO_ROOT / "web_app" / "backend" / "launcher.py"
CURR_OS = platform.system()
PY_TAG = f"cp{sys.version_info.major}{sys.version_info.minor}"

# Work around CPython <3.10.15 (gh-114257) bug on Linux where ctypes.util._findLib_gcc()
# can pass a non-existent path (e.g. b'liblibusb-1.0.a') to _is_elf(), causing
# pyinstaller-hooks-contrib's hook-usb.py to crash with FileNotFoundError.
if CURR_OS == "Linux":
    if hasattr(ctypes.util, "_is_elf"):
        _orig_is_elf = ctypes.util._is_elf

        def _safe_is_elf(filename):
            try:
                return _orig_is_elf(filename)
            except OSError:
                return False

        ctypes.util._is_elf = _safe_is_elf

    _orig_find_library = ctypes.util.find_library

    def _safe_find_library(name):
        try:
            return _orig_find_library(name)
        except OSError:
            return None

    ctypes.util.find_library = _safe_find_library

try:
    import pylsl  # noqa: F401

    _HAS_PYLSL = True
except Exception:
    _HAS_PYLSL = False

if not (STATIC_DIR / "index.html").is_file():
    raise FileNotFoundError(
        f"Vue frontend build not found at {STATIC_DIR}. "
        "Run `npm run build` in web_app/frontend/ before running PyInstaller."
    )


def _is_allowed_binary(src_path: str, target_os: str = CURR_OS, py_tag: str = PY_TAG) -> bool:
    name = Path(src_path).name.lower()
    if target_os == "Darwin":
        if name.endswith((".dll", ".pyd")) or name == "transform.so":
            return False
    elif target_os == "Linux":
        if name.endswith((".dll", ".dylib", ".pyd")):
            return False
    elif target_os == "Windows":
        if name.endswith((".so", ".dylib")):
            return False
        if name.endswith(".pyd") and "_msbt.cp" in name and f".{py_tag}-" not in name:
            return False
    return True


def _is_allowed_submodule(mod_name: str, target_os: str = CURR_OS) -> bool:
    if mod_name == "eConEXG.iSensysS.transform":
        return False
    if not _HAS_PYLSL and (
        mod_name.startswith("eConEXG.iSensysC")
        or mod_name == "eConEXG.utils.lslWrapper"
    ):
        return False
    if target_os != "Windows" and (
        mod_name.startswith("eConEXG.iRecorder.physical_interface.bluetooth")
        or mod_name in {
            "eConEXG.iRecorder.physical_interface.bt",
            "eConEXG.iRecorder.physical_interface.wifi_windows",
        }
    ):
        return False
    if target_os != "Linux" and mod_name in {
        "eConEXG.iRecorder.physical_interface.bt_linux",
        "eConEXG.iRecorder.physical_interface.wifi_linux",
    }:
        return False
    if target_os != "Darwin" and mod_name in {
        "eConEXG.iRecorder.physical_interface.bt_macos",
        "eConEXG.iRecorder.physical_interface.bt_macos_bridge",
        "eConEXG.iRecorder.physical_interface.wifi_macos",
    }:
        return False
    return True


datas = [(str(STATIC_DIR), "static")]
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
    "eConEXG.iRecorder.physical_interface.com",
    "eConEXG.iRecorder.physical_interface.device_socket",
    "eConEXG.utils.bdfWrapper",
    "pyedflib",
    "pyedflib.edfwriter",
    "pyedflib.edfreader",
    "pyedflib.highlevel",
    "pyedflib._extensions",
    "pyedflib._extensions._pyedflib",
]

if CURR_OS == "Windows":
    hiddenimports += [
        "eConEXG.iRecorder.physical_interface.bt",
        "eConEXG.iRecorder.physical_interface.wifi_windows",
    ]
elif CURR_OS == "Linux":
    hiddenimports += [
        "eConEXG.iRecorder.physical_interface.bt_linux",
        "eConEXG.iRecorder.physical_interface.wifi_linux",
    ]
elif CURR_OS == "Darwin":
    hiddenimports += [
        "eConEXG.iRecorder.physical_interface.bt_macos",
        "eConEXG.iRecorder.physical_interface.bt_macos_bridge",
        "eConEXG.iRecorder.physical_interface.wifi_macos",
    ]

_ALLOW_NO_BDF = os.environ.get("ECONEXG_ALLOW_NO_BDF", "0") == "1"
_collect_pkgs = ["eConEXG", "pylsl", "pyedflib"]
if CURR_OS == "Darwin":
    _collect_pkgs.extend(["objc", "Foundation"])

for pkg in _collect_pkgs:
    if pkg == "pylsl" and not _HAS_PYLSL:
        continue
    if importlib.util.find_spec(pkg) is None:
        if pkg == "pylsl" or (pkg == "pyedflib" and _ALLOW_NO_BDF):
            continue
        raise RuntimeError(f"Required package {pkg!r} is missing from packaging environment.")
    pkg_datas, pkg_binaries, pkg_hidden = collect_all(pkg)
    if pkg == "eConEXG":
        datas += [d for d in pkg_datas if _is_allowed_binary(d[0])]
        binaries += [b for b in pkg_binaries if _is_allowed_binary(b[0])]
        hiddenimports += [m for m in pkg_hidden if _is_allowed_submodule(m)]
    else:
        datas += pkg_datas
        binaries += pkg_binaries
        hiddenimports += pkg_hidden
        if pkg == "pyedflib":
            ext_bins = collect_dynamic_libs("pyedflib")
            seen_bins = {Path(b[0]).resolve() for b in binaries}
            for b_src, b_dst in ext_bins:
                if Path(b_src).resolve() not in seen_bins:
                    binaries.append((b_src, b_dst))
                    seen_bins.add(Path(b_src).resolve())
            import pyedflib._extensions._pyedflib as _pyedflib_ext

            ext_file = Path(_pyedflib_ext.__file__).resolve()
            if ext_file not in seen_bins:
                binaries.append((str(ext_file), "pyedflib/_extensions"))

# Explicitly guarantee iSensysS native libraries for the target OS are bundled
_isensyss_dir = SRC_DIR / "eConEXG" / "iSensysS"
_existing_bins = {Path(b[0]).name for b in binaries}
_os_libs = {
    "Linux": ["transform.so"],
    "Windows": ["transform.dll", "libusb-1.0.dll"],
    "Darwin": ["transform.dylib", "libusb-1.0.dylib"],
}.get(CURR_OS, [])
for lib_name in _os_libs:
    lib_file = _isensyss_dir / lib_name
    if lib_file.is_file() and lib_name not in _existing_bins:
        binaries.append((str(lib_file), "eConEXG/iSensysS"))

if CURR_OS == "Linux":
    arch = platform.machine().lower()
    if arch in ("aarch64", "arm64"):
        candidates = [
            "/usr/lib/aarch64-linux-gnu/libusb-1.0.so.0",
            "/lib/aarch64-linux-gnu/libusb-1.0.so.0",
            "/usr/lib64/libusb-1.0.so.0",
        ]
    elif arch in ("loongarch64", "loong64"):
        candidates = [
            "/usr/lib/loongarch64-linux-gnu/libusb-1.0.so.0",
            "/lib/loongarch64-linux-gnu/libusb-1.0.so.0",
            "/usr/lib64/libusb-1.0.so.0",
            "/lib64/libusb-1.0.so.0",
        ]
    else:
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

use_noconsole = (
    os.environ.get("ECONEXG_NOCONSOLE", "1" if CURR_OS == "Darwin" else "0") == "1"
)

a = Analysis(
    [str(LAUNCHER)],
    pathex=[str(REPO_ROOT), str(SRC_DIR)],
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
        "eConEXG.iSensysS.transform",
    ],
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

if CURR_OS == "Darwin":
    app = BUNDLE(
        coll,
        name="eConEXG-Web.app",
        icon=None,
        bundle_identifier="com.econexg.webconsole",
        info_plist={
            "CFBundleName": "eConEXG-Web",
            "CFBundleDisplayName": "eConEXG Web Console",
            "CFBundleShortVersionString": "1.0.0",
            "NSHighResolutionCapable": True,
            "NSBluetoothAlwaysUsageDescription": (
                "eConEXG Web Console requires Bluetooth access to connect to "
                "iRecorder W8/W16 wireless EEG amplifiers."
            ),
            "NSBluetoothPeripheralUsageDescription": (
                "eConEXG Web Console requires Bluetooth access to connect to "
                "iRecorder W8/W16 wireless EEG amplifiers."
            ),
        },
    )
