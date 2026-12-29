from PySide6.QtCore import QSettings

from app.theme import load_theme
from app.themes import DEFAULT_THEME, PRESETS, THEME_KEY, normalise, recolour
from ui.settings_panel import SettingsPanel


def test_presets_are_complete_and_distinct():
    n = len(PRESETS[DEFAULT_THEME])
    assert len(PRESETS) >= 5
    assert all(len(v) == n for v in PRESETS.values())
    assert len({v[6] for v in PRESETS.values()}) == len(PRESETS)  # unique accents


def test_normalise_rejects_junk():
    assert normalise("nope") == DEFAULT_THEME and normalise(None) == DEFAULT_THEME


def test_recolour_swaps_accent():
    out = recolour("a{color:#ff6c37;background:#17181a}", "Midnight Blue")
    assert "#58a6ff" in out and "#ff6c37" not in out
    assert recolour("x:#ff6c37", DEFAULT_THEME) == "x:#ff6c37"


def test_settings_panel_applies_and_persists(qapp, tmp_path):
    settings = QSettings(str(tmp_path / "s.ini"), QSettings.Format.IniFormat)
    panel = SettingsPanel(settings, persist=True)
    panel.theme_combo.setCurrentText("Graphite Teal")
    assert "#2dd4bf" in qapp.styleSheet()
    assert settings.value(THEME_KEY) == "Graphite Teal"
    panel2 = SettingsPanel(settings, persist=True)
    assert panel2.theme_combo.currentText() == "Graphite Teal"
    load_theme(qapp)  # restore default for other tests
    assert "#ff6c37" in qapp.styleSheet()


def test_no_persist_when_disabled(qapp, tmp_path):
    settings = QSettings(str(tmp_path / "t.ini"), QSettings.Format.IniFormat)
    panel = SettingsPanel(settings, persist=False)
    panel.theme_combo.setCurrentText("Violet Dusk")
    assert settings.value(THEME_KEY) is None
    load_theme(qapp)


def test_palette_is_dark_regardless_of_os(qapp):
    from PySide6.QtGui import QPalette
    from app.theme import build_palette
    for name in PRESETS:
        pal = build_palette(name)
        for bg in (QPalette.ColorRole.Base, QPalette.ColorRole.AlternateBase, QPalette.ColorRole.Window):
            assert pal.color(bg).lightness() < 80, (name, bg)
        assert pal.color(QPalette.ColorRole.Text).lightness() > 150
    load_theme(qapp)
    assert qapp.palette().color(QPalette.ColorRole.AlternateBase).lightness() < 80


# -- custom theme editor ------------------------------------------------------------
def test_derive_is_complete_and_keeps_text_readable():
    from app.themes import contrast, derive

    spec = {"background": "#101010", "chrome": "#000000", "accent": "#ff00aa", "primary": "#0044ff", "text": "#151515"}
    theme = derive(spec)
    assert len(theme) == len(PRESETS[DEFAULT_THEME])
    assert contrast(theme[13], theme[1]) >= 4.5  # unreadable text colour is corrected


def test_code_round_trip_and_rejects_junk():
    from app.themes import export_code, get_custom, parse_code, set_custom

    set_custom({"accent": "#12ab34"})
    assert parse_code(export_code()) == get_custom()
    assert parse_code("nope") is None and parse_code("orgstack-theme:#123,#456") is None
    assert parse_code("orgstack-theme:#gggggg,#000000,#000000,#000000,#000000") is None


def test_editor_applies_custom_colour_live_and_persists(qapp, tmp_path):
    settings = QSettings(str(tmp_path / "c.ini"), QSettings.Format.IniFormat)
    panel = SettingsPanel(settings, persist=True)
    panel._hex_edits["accent"].setText("#34ab12")
    panel._hex_edits["accent"].editingFinished.emit()
    assert panel.theme_combo.currentText() == "Custom"
    assert "#34ab12" in qapp.styleSheet()
    assert settings.value("appearance/theme") == "Custom"
    assert "#34ab12" in str(settings.value("appearance/custom"))
    panel._hex_edits["accent"].setText("zzz")
    panel._hex_edits["accent"].editingFinished.emit()
    assert "hex" in panel.custom_status.text() and "#34ab12" in qapp.styleSheet()
    assert panel.import_code("bad") is False
    assert panel.import_code("orgstack-theme:#202020,#101010,#ff0000,#0000ff,#eeeeee") is True
    panel.surprise_btn.click()
    assert panel.theme_combo.currentText() == "Custom"
    panel.theme_combo.setCurrentText(DEFAULT_THEME)


def test_font_setting_applies(qapp, tmp_path):
    from app.themes import get_font, set_font

    settings = QSettings(str(tmp_path / "f.ini"), QSettings.Format.IniFormat)
    panel = SettingsPanel(settings, persist=True)
    panel.font_size.setValue(14)
    assert get_font()[1] == 14 and qapp.font().pointSize() == 14
    assert settings.value("appearance/font_size") in (14, "14")
    set_font("", 12)
    panel.font_size.setValue(12)


# ---- Light / Dark / System colour mode -------------------------------------

def _reset_mode(qapp):
    from app.themes import set_mode
    set_mode("Dark")
    load_theme(qapp)


def test_light_slots_complete_and_readable():
    from app.themes import contrast, light_slots
    for name, dark in PRESETS.items():
        s = light_slots(dark)
        assert len(s) == 16, name
        assert contrast(s[13], s[1]) >= 4.5, name        # text on background
        assert contrast(s[6], "#ffffff") >= 3.5, name     # accent
        assert contrast("#ffffff", s[8]) >= 3.5, name     # button label


def test_mode_validation():
    from app.themes import get_mode, set_mode
    set_mode("Light")
    assert get_mode() == "Light"
    set_mode("nonsense")
    assert get_mode() == "Dark"


def test_light_mode_applies_light_palette_and_qss(qapp):
    from PySide6.QtGui import QPalette
    from app.themes import is_light, set_mode
    set_mode("Light")
    load_theme(qapp)
    assert is_light()
    assert qapp.palette().color(QPalette.ColorRole.Window).lightness() > 200
    assert qapp.palette().color(QPalette.ColorRole.Text).lightness() < 80
    assert "#f6f7f9" in qapp.styleSheet()
    _reset_mode(qapp)
    assert not is_light()
    assert qapp.palette().color(QPalette.ColorRole.Window).lightness() < 80


def test_system_mode_follows_os(qapp, monkeypatch):
    from app import themes
    themes.set_mode("System")
    monkeypatch.setattr(themes, "system_is_light", lambda: True)
    themes.resolve(DEFAULT_THEME)
    assert themes.is_light()
    monkeypatch.setattr(themes, "system_is_light", lambda: False)
    themes.resolve(DEFAULT_THEME)
    assert not themes.is_light()
    _reset_mode(qapp)


def test_custom_theme_is_not_converted(qapp):
    from app.themes import get_custom, is_light, set_custom, set_mode
    set_mode("Light")
    set_custom({"background": "#101010"})
    load_theme(qapp, "Custom")
    assert not is_light()          # dark custom background stays dark
    assert "#101010" in qapp.styleSheet().lower()
    set_custom({})
    _reset_mode(qapp)


def test_fg_noop_in_dark_and_darkens_in_light(qapp):
    from app.themes import contrast, fg, LIGHT_BG, set_mode
    _reset_mode(qapp)
    assert fg("#ffe58f") == "#ffe58f"
    set_mode("Light")
    load_theme(qapp)
    assert contrast(fg("#ffe58f"), LIGHT_BG) >= 4.0
    _reset_mode(qapp)


def test_mode_combo_persists_and_applies(qapp, tmp_path):
    from app.themes import MODE_KEY
    settings = QSettings(str(tmp_path / "m.ini"), QSettings.Format.IniFormat)
    panel = SettingsPanel(settings, persist=True)
    panel.mode_combo.setCurrentText("Light")
    assert settings.value(MODE_KEY) == "Light"
    assert "#f6f7f9" in qapp.styleSheet()
    assert SettingsPanel(settings, persist=True).mode_combo.currentText() == "Light"
    _reset_mode(qapp)
