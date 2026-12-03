from types import SimpleNamespace

from tcipa_psychopy import fonts


def test_selects_first_existing_font_with_chinese_glyphs(tmp_path, monkeypatch):
    missing = tmp_path / "missing.ttf"
    available = tmp_path / "available.ttf"
    available.write_bytes(b"test font placeholder")
    monkeypatch.setattr(fonts, "_supports_chinese_glyphs", lambda path: path == available)
    monkeypatch.setattr(fonts, "_fontconfig_match", lambda: None)
    selected = fonts.select_ui_font((("Missing", missing), ("Chinese UI", available)))
    assert selected == fonts.UIFont("Chinese UI", available, True)


def test_falls_back_to_english_when_no_chinese_font_exists(tmp_path, monkeypatch):
    monkeypatch.setattr(fonts, "sys", SimpleNamespace(platform="linux"))
    monkeypatch.setattr(fonts, "_fontconfig_match", lambda: None)
    selected = fonts.select_ui_font((("Missing", tmp_path / "missing.ttf"),))
    assert selected == fonts.UIFont("", None, False)


def test_uses_valid_fontconfig_match_after_file_candidates(tmp_path, monkeypatch):
    monkeypatch.setattr(fonts, "sys", SimpleNamespace(platform="linux"))
    matched = tmp_path / "matched.ttf"
    matched.write_bytes(b"test font placeholder")
    monkeypatch.setattr(fonts, "_fontconfig_match", lambda: ("Ubuntu Chinese", matched))
    monkeypatch.setattr(fonts, "_supports_chinese_glyphs", lambda path: path == matched)
    selected = fonts.select_ui_font(())
    assert selected == fonts.UIFont("Ubuntu Chinese", matched, True)


def test_uses_installed_windows_font_by_family(tmp_path, monkeypatch):
    monkeypatch.setattr(fonts, "sys", SimpleNamespace(platform="win32"))
    monkeypatch.setenv("WINDIR", str(tmp_path))
    directory = tmp_path / "Fonts"
    directory.mkdir()
    yahei = directory / "msyh.ttc"
    yahei.touch()
    monkeypatch.setattr(fonts, "_supports_chinese_glyphs", lambda path: path == yahei)
    assert fonts.select_ui_font(()) == fonts.UIFont("Microsoft YaHei", yahei, True, system_installed=True)
