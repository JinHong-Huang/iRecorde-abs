#!/usr/bin/env python3
"""Build Linux .deb and .rpm installer packages from a PyInstaller onedir bundle.

Supports amd64 (x86_64), arm64 (aarch64), loongarch64 (Kylin V10 / UOS 20 /
Loongnix 20 Old World), and loong64 (Debian / Loongnix 25 New World) without
stripping or rewriting PyInstaller ELF payloads.
"""
from __future__ import annotations

import argparse
import os
import platform
import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Optional


@dataclass(frozen=True)
class AppPackageMeta:
    key: str
    pkg_name: str
    artifact_prefix: str
    binary_name: str
    display_name: str
    summary: str
    description: str
    udev_filename: str
    udev_rules: str


APP_META: dict[str, AppPackageMeta] = {
    "econexg": AppPackageMeta(
        key="econexg",
        pkg_name="econexg-web",
        artifact_prefix="eConEXG-Web",
        binary_name="eConEXG-Web",
        display_name="eConEXG Web Console",
        summary="eConEXG EEG/EMG acquisition and real-time monitoring web console",
        description=(
            "Cross-platform EEG/EMG acquisition and real-time monitoring web console.\n"
            " Bundles Vue 3 frontend, FastAPI backend, BDF+ export, and hardware adapters\n"
            " with udev serial/USB permissions configured automatically."
        ),
        udev_filename="99-econexg.rules",
        udev_rules=(
            "# Niantong eConEXG USB / Serial devices\n"
            'SUBSYSTEM=="usb", ATTR{idVendor}=="04b4", ATTR{idProduct}=="00f1", MODE="0666", GROUP="plugdev"\n'
            'SUBSYSTEM=="usb", ATTR{idVendor}=="8001", ATTR{idProduct}=="0001", MODE="0666", GROUP="plugdev"\n'
            'SUBSYSTEM=="usb", ATTR{idVendor}=="0403", ATTR{idProduct}=="6001", MODE="0666", GROUP="dialout"\n'
            'SUBSYSTEM=="usb", ATTR{idVendor}=="0483", ATTR{idProduct}=="5740", MODE="0666", GROUP="dialout"\n'
            'KERNEL=="ttyUSB*", MODE="0666", GROUP="dialout"\n'
            'KERNEL=="ttyACM*", MODE="0666", GROUP="dialout"\n'
        ),
    ),
    "tcipa": AppPackageMeta(
        key="tcipa",
        pkg_name="tcipa-web",
        artifact_prefix="TCIPA-Web",
        binary_name="TCIPA-Web",
        display_name="TCIPA Web",
        summary="TCIPA cognitive sustained attention web platform with TriggerBox support",
        description=(
            "Standalone TCIPA cognitive sustained attention web experiment platform.\n"
            " Bundles Vue 3 frontend, FastAPI backend, multi-participant real-time monitor,\n"
            " online Hurst R/S analysis, and wireless/wired/HTTP-relay TriggerBox integration."
        ),
        udev_filename="99-tcipa-triggerbox.rules",
        udev_rules=(
            "# TCIPA TriggerBox (FTDI / STM32 VCP) serial device permissions\n"
            'SUBSYSTEM=="usb", ATTR{idVendor}=="0403", ATTR{idProduct}=="6001", MODE="0666", GROUP="dialout"\n'
            'SUBSYSTEM=="usb", ATTR{idVendor}=="0483", ATTR{idProduct}=="5740", MODE="0666", GROUP="dialout"\n'
            'KERNEL=="ttyUSB*", MODE="0666", GROUP="dialout"\n'
            'KERNEL=="ttyACM*", MODE="0666", GROUP="dialout"\n'
        ),
    ),
}

ARCH_MAP: dict[str, dict[str, str]] = {
    "amd64": {"deb": "amd64", "rpm": "x86_64", "rpm_target": "x86_64-linux"},
    "arm64": {"deb": "arm64", "rpm": "aarch64", "rpm_target": "aarch64-linux"},
    # LoongArch Old World (Kylin V10 / UOS 20 / Loongnix 20): dpkg arch is `loongarch64`
    "loongarch64": {
        "deb": "loongarch64",
        "rpm": "loongarch64",
        "rpm_target": "loongarch64-linux",
    },
    # LoongArch New World (Debian trixie/sid / Loongnix 25): dpkg arch is `loong64`
    "loong64": {
        "deb": "loong64",
        "rpm": "loongarch64",
        "rpm_target": "loongarch64-linux",
    },
}


def detect_host_arch() -> str:
    """Detect native Linux packaging architecture key for ARCH_MAP."""
    if shutil.which("dpkg"):
        try:
            out = subprocess.check_output(
                ["dpkg", "--print-architecture"], text=True, timeout=5
            ).strip().lower()
            if out in ARCH_MAP:
                return out
        except Exception:
            pass
    machine = platform.machine().strip().lower()
    if machine in ("x86_64", "amd64"):
        return "amd64"
    if machine in ("aarch64", "arm64"):
        return "arm64"
    if machine in ("loongarch64", "loong64"):
        # Distinguish LoongArch New World vs Old World via dynamic linker path
        if Path("/lib64/ld-linux-loongarch-lp64d.so.1").exists():
            return "loong64"
        return "loongarch64"
    raise RuntimeError(f"Unsupported host architecture for packaging: {machine!r}")

POSTINST_SCRIPT = """#!/bin/sh
set -e
if [ -n "${SUDO_USER:-}" ] && id "${SUDO_USER}" >/dev/null 2>&1; then
  usermod -aG dialout "${SUDO_USER}" 2>/dev/null || true
fi
if command -v udevadm >/dev/null 2>&1; then
  udevadm control --reload-rules 2>/dev/null || true
  udevadm trigger 2>/dev/null || true
fi
exit 0
"""


def normalize_version(raw: Optional[str]) -> str:
    """Normalize a git tag or ref name into a clean numeric deb/rpm version string."""
    text = (raw or "").strip()
    if text.startswith("refs/tags/"):
        text = text[len("refs/tags/") :]
    for prefix in ("tcipa-v", "econexg-v", "v"):
        if text.lower().startswith(prefix):
            text = text[len(prefix) :]
            break
    match = re.match(r"^(\d+(?:\.\d+){0,3})", text)
    if match:
        ver = match.group(1)
        if "." not in ver:
            ver = f"{ver}.0"
        return ver
    return "1.0.0"


def render_desktop_entry(meta: AppPackageMeta) -> str:
    return (
        "[Desktop Entry]\n"
        "Type=Application\n"
        f"Name={meta.display_name}\n"
        f"Comment={meta.summary}\n"
        f"Exec=/usr/bin/{meta.pkg_name}\n"
        "Terminal=true\n"
        "Categories=Science;Education;Utility;\n"
    )


def render_wrapper_script(meta: AppPackageMeta) -> str:
    return (
        "#!/usr/bin/env bash\n"
        "set -euo pipefail\n"
        f'exec /opt/{meta.pkg_name}/{meta.binary_name} "$@"\n'
    )


def _dir_size_kib(root: Path) -> int:
    total = 0
    for path in root.rglob("*"):
        if path.is_file() and not path.is_symlink():
            total += path.stat().st_size
    return max(1, (total + 1023) // 1024)


def render_deb_control(
    meta: AppPackageMeta, version: str, deb_arch: str, installed_size_kib: int
) -> str:
    return (
        f"Package: {meta.pkg_name}\n"
        f"Version: {version}\n"
        "Section: science\n"
        "Priority: optional\n"
        f"Architecture: {deb_arch}\n"
        f"Installed-Size: {installed_size_kib}\n"
        "Maintainer: Niantong eConEXG Team <support@econexg.local>\n"
        f"Description: {meta.summary}\n"
        f" {meta.description}\n"
    )


def render_rpm_spec(
    meta: AppPackageMeta, version: str, rpm_arch: str, stage_root: Path
) -> str:
    stage_str = str(stage_root.resolve())
    return f"""%global debug_package %{{nil}}
%global _build_id_links none
%global __os_install_post %{{nil}}
%global __strip /bin/true
%global _binary_payload w6.gzdio
%global _binaries_in_noarch_packages_terminate_build 0

Name:           {meta.pkg_name}
Version:        {version}
Release:        1
Summary:        {meta.summary}
License:        MIT
AutoReqProv:    no
ExclusiveArch:  {rpm_arch}

%description
{meta.summary}

%install
rm -rf %{{buildroot}}
mkdir -p %{{buildroot}}
cp -a "{stage_str}/." "%{{buildroot}}/"

%post
if [ -n "${{SUDO_USER:-}}" ] && id "${{SUDO_USER}}" >/dev/null 2>&1; then
  usermod -aG dialout "${{SUDO_USER}}" 2>/dev/null || true
fi
if command -v udevadm >/dev/null 2>&1; then
  udevadm control --reload-rules 2>/dev/null || true
  udevadm trigger 2>/dev/null || true
fi
exit 0

%files
%defattr(-,root,root,-)
/opt/{meta.pkg_name}
/usr/bin/{meta.pkg_name}
/usr/share/applications/{meta.pkg_name}.desktop
%config(noreplace) /etc/udev/rules.d/{meta.udev_filename}
"""


def stage_filesystem(meta: AppPackageMeta, dist_dir: Path, stage_root: Path) -> Path:
    """Populate a Linux root filesystem layout ready for dpkg-deb and rpmbuild."""
    if not dist_dir.is_dir():
        raise FileNotFoundError(f"PyInstaller dist directory not found: {dist_dir}")
    bin_file = dist_dir / meta.binary_name
    if not bin_file.is_file():
        raise FileNotFoundError(f"Expected executable not found: {bin_file}")

    opt_dir = stage_root / "opt" / meta.pkg_name
    opt_dir.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(dist_dir, opt_dir, symlinks=True)
    os.chmod(opt_dir / meta.binary_name, 0o755)
    udev_helper = opt_dir / "install_udev_rules.sh"
    if udev_helper.is_file():
        os.chmod(udev_helper, 0o755)

    usr_bin = stage_root / "usr" / "bin" / meta.pkg_name
    usr_bin.parent.mkdir(parents=True, exist_ok=True)
    usr_bin.write_text(render_wrapper_script(meta), encoding="utf-8")
    os.chmod(usr_bin, 0o755)

    desktop_file = stage_root / "usr" / "share" / "applications" / f"{meta.pkg_name}.desktop"
    desktop_file.parent.mkdir(parents=True, exist_ok=True)
    desktop_file.write_text(render_desktop_entry(meta), encoding="utf-8")
    os.chmod(desktop_file, 0o644)

    udev_file = stage_root / "etc" / "udev" / "rules.d" / meta.udev_filename
    udev_file.parent.mkdir(parents=True, exist_ok=True)
    udev_file.write_text(meta.udev_rules, encoding="utf-8")
    os.chmod(udev_file, 0o644)

    return stage_root


def build_deb(
    meta: AppPackageMeta,
    arch: str,
    version: str,
    stage_root: Path,
    out_dir: Path,
) -> Path:
    deb_arch = ARCH_MAP[arch]["deb"]
    with tempfile.TemporaryDirectory(prefix="deb_build_") as tmp:
        deb_root = Path(tmp) / "pkg"
        shutil.copytree(stage_root, deb_root, symlinks=True)
        debian_dir = deb_root / "DEBIAN"
        debian_dir.mkdir(parents=True, exist_ok=True)
        os.chmod(debian_dir, 0o755)

        installed_kib = _dir_size_kib(stage_root)
        control_file = debian_dir / "control"
        control_file.write_text(
            render_deb_control(meta, version, deb_arch, installed_kib),
            encoding="utf-8",
        )
        os.chmod(control_file, 0o644)

        conffiles = debian_dir / "conffiles"
        conffiles.write_text(f"/etc/udev/rules.d/{meta.udev_filename}\n", encoding="utf-8")
        os.chmod(conffiles, 0o644)

        postinst = debian_dir / "postinst"
        postinst.write_text(POSTINST_SCRIPT, encoding="utf-8")
        os.chmod(postinst, 0o755)

        out_dir.mkdir(parents=True, exist_ok=True)
        out_path = out_dir / f"{meta.artifact_prefix}-linux-{arch}.deb"
        subprocess.run(
            ["dpkg-deb", "--root-owner-group", "--build", str(deb_root), str(out_path)],
            check=True,
        )
        return out_path


def build_rpm(
    meta: AppPackageMeta,
    arch: str,
    version: str,
    stage_root: Path,
    out_dir: Path,
) -> Path:
    rpm_arch = ARCH_MAP[arch]["rpm"]
    rpm_target = ARCH_MAP[arch]["rpm_target"]
    with tempfile.TemporaryDirectory(prefix="rpm_build_") as tmp:
        topdir = Path(tmp) / "rpmbuild"
        for sub in ("BUILD", "BUILDROOT", "RPMS", "SOURCES", "SPECS", "SRPMS"):
            (topdir / sub).mkdir(parents=True, exist_ok=True)

        spec_path = topdir / "SPECS" / f"{meta.pkg_name}.spec"
        spec_path.write_text(
            render_rpm_spec(meta, version, rpm_arch, stage_root),
            encoding="utf-8",
        )

        subprocess.run(
            [
                "rpmbuild",
                "-bb",
                "--target",
                rpm_target,
                "--define",
                f"_topdir {topdir}",
                str(spec_path),
            ],
            check=True,
        )

        rpms = list((topdir / "RPMS").rglob("*.rpm"))
        if not rpms:
            raise RuntimeError(f"rpmbuild produced no .rpm under {topdir / 'RPMS'}")
        out_dir.mkdir(parents=True, exist_ok=True)
        out_path = out_dir / f"{meta.artifact_prefix}-linux-{arch}.rpm"
        shutil.copy2(rpms[0], out_path)
        return out_path


def main() -> None:
    parser = argparse.ArgumentParser(description="Build Linux .deb and .rpm packages")
    parser.add_argument("--app", required=True, choices=sorted(APP_META.keys()))
    parser.add_argument(
        "--arch",
        required=True,
        choices=["auto"] + sorted(ARCH_MAP.keys()),
    )
    parser.add_argument("--dist-dir", required=True, help="PyInstaller output directory")
    parser.add_argument("--out-dir", required=True, help="Output directory for packages")
    parser.add_argument(
        "--version",
        default=os.environ.get("GITHUB_REF_NAME", "1.0.0"),
        help="Version or git tag (e.g. v0.1.145, tcipa-v1.0.0)",
    )
    parser.add_argument(
        "--formats",
        default="deb,rpm",
        help="Comma-separated formats to build (deb,rpm)",
    )
    args = parser.parse_args()

    meta = APP_META[args.app]
    arch = detect_host_arch() if args.arch == "auto" else args.arch
    version = normalize_version(args.version)
    formats = [f.strip().lower() for f in args.formats.split(",") if f.strip()]
    dist_dir = Path(args.dist_dir).resolve()
    out_dir = Path(args.out_dir).resolve()

    with tempfile.TemporaryDirectory(prefix=f"stage_{meta.pkg_name}_") as tmp:
        stage_root = stage_filesystem(meta, dist_dir, Path(tmp) / "root")
        if "deb" in formats:
            deb_path = build_deb(meta, arch, version, stage_root, out_dir)
            print(f"Built DEB: {deb_path}", flush=True)
        if "rpm" in formats:
            rpm_path = build_rpm(meta, arch, version, stage_root, out_dir)
            print(f"Built RPM: {rpm_path}", flush=True)


if __name__ == "__main__":
    main()
