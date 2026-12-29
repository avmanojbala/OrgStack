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
