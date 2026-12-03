from __future__ import annotations

import os
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from .paths import PROJECT_ROOT


@dataclass(frozen=True)
class UIFont:
    family: str
    file: Path | None
    supports_chinese: bool
    system_installed: bool = False


FONT_CANDIDATES = (
    ("Noto Sans CJK SC", PROJECT_ROOT / "fonts" / "NotoSansCJKsc-Regular.otf"),
    ("Noto Sans CJK SC", Path("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc")),
    ("Noto Sans CJK SC", Path("/usr/share/fonts/opentype/noto/NotoSansCJKsc-Regular.otf")),
    ("WenQuanYi Micro Hei", Path("/usr/share/fonts/truetype/wqy/wqy-microhei.ttc")),
    ("AR PL UMing CN", Path("/usr/share/fonts/truetype/arphic/uming.ttc")),
    ("Droid Sans Fallback", Path("/usr/share/fonts/truetype/droid/DroidSansFallbackFull.ttf")),
)


def _supports_chinese_glyphs(path: Path) -> bool:
    try:
        from fontTools.ttLib import TTFont
    except ImportError:
        return True
    try:
        font = TTFont(path, fontNumber=0, lazy=True)
        codepoints = set()
        for table in font["cmap"].tables:
            codepoints.update(table.cmap)
        font.close()
        return all(ord(character) in codepoints for character in "实验开始中止剩余")
    except Exception:
        return False


def _fontconfig_match() -> tuple[str, Path] | None:
    try:
        result = subprocess.run(
            ["fc-match", "-f", "%{family[0]}|%{file}\n", ":lang=zh-cn"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=3,
            check=True,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    first_line = result.stdout.splitlines()[0] if result.stdout.splitlines() else ""
    if "|" not in first_line:
        return None
    family, filename = first_line.split("|", 1)
    path = Path(filename)
    if not family or not path.is_file():
        return None
    return family, path


def select_ui_font(candidates=FONT_CANDIDATES) -> UIFont:
    for family, path in candidates:
        if path.is_file() and _supports_chinese_glyphs(path):
            return UIFont(family, path, True)
    if sys.platform == "win32":
        directory = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
        for family, filename in (("Microsoft YaHei", "msyh.ttc"),
                                 ("SimHei", "simhei.ttf"), ("SimSun", "simsun.ttc")):
            path = directory / filename
            if path.is_file() and _supports_chinese_glyphs(path):
                return UIFont(family, path, True, system_installed=True)
        return UIFont("", None, False)
    if sys.platform == "darwin":
        for family, path in (
            ("Hiragino Sans GB", Path("/System/Library/Fonts/Hiragino Sans GB.ttc")),
            ("STHeiti", Path("/System/Library/Fonts/STHeiti Medium.ttc")),
            ("STHeiti", Path("/System/Library/Fonts/STHeiti Light.ttc")),
            ("Songti SC", Path("/System/Library/Fonts/Supplemental/Songti.ttc")),
        ):
            if path.is_file() and _supports_chinese_glyphs(path):
                return UIFont(family, path, True, system_installed=True)
    fontconfig_font = _fontconfig_match()
    if fontconfig_font is not None:
        family, path = fontconfig_font
        if _supports_chinese_glyphs(path):
            return UIFont(family, path, True)
    return UIFont("", None, False)
