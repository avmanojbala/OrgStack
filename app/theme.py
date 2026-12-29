"""Loads the QSS theme and applies the Fusion base style."""

from __future__ import annotations

import logging

from PySide6.QtGui import QColor, QFont, QPalette
from PySide6.QtWidgets import QApplication

from app.config import STYLES_DIR, THEME_FILE
from app.themes import (
    DEFAULT_THEME, get_font, get_mode, normalise, notify_theme_changed, recolour, resolve, slots,
)
from app.tokens import apply_tokens

log = logging.getLogger(__name__)
_current = [DEFAULT_THEME]
_watching = [False]


def _watch_system(app: QApplication) -> None:
    """In System mode, follow the OS when it switches between Light and Dark."""
    if _watching[0]:
        return
    try:
        app.styleHints().colorSchemeChanged.connect(lambda *_: get_mode() == "System" and load_theme(app, _current[0]))
        _watching[0] = True
    except AttributeError:  # Qt older than 6.5
        pass


def build_palette(name: str) -> QPalette:
    """Explicit palette (dark or light, never the OS one) so the OS light/dark setting can never leak in
    (e.g. light alternating table rows with light text)."""
    c = [QColor(h) for h in slots(name)]
    chrome, base, alt, _, raised, border, accent = c[0], c[1], c[3], c[3], c[4], c[5], c[6]
    text, muted = c[13], c[14]
    pal = QPalette()
    for role, col in (
        (QPalette.ColorRole.Window, base), (QPalette.ColorRole.WindowText, text),
        (QPalette.ColorRole.Base, base), (QPalette.ColorRole.AlternateBase, alt),
        (QPalette.ColorRole.Text, text), (QPalette.ColorRole.Button, raised),
        (QPalette.ColorRole.ButtonText, text), (QPalette.ColorRole.ToolTipBase, raised),
        (QPalette.ColorRole.ToolTipText, text), (QPalette.ColorRole.PlaceholderText, muted),
        (QPalette.ColorRole.Highlight, c[11]), (QPalette.ColorRole.HighlightedText, text),
        (QPalette.ColorRole.Link, accent), (QPalette.ColorRole.BrightText, text),
        (QPalette.ColorRole.Mid, border), (QPalette.ColorRole.Dark, chrome),
    ):
        pal.setColor(role, col)
    for role in (QPalette.ColorRole.Text, QPalette.ColorRole.WindowText, QPalette.ColorRole.ButtonText):
        pal.setColor(QPalette.ColorGroup.Disabled, role, muted)
    return pal


def load_theme(app: QApplication, name: str = DEFAULT_THEME) -> None:
    _current[0] = normalise(name)
    resolve(name)
    app.setStyle("Fusion")
    app.setPalette(build_palette(name))
    family, size = get_font()
    font = QFont(app.font())
    if family:
        font.setFamily(family)
    font.setPointSize(size)
    app.setFont(font)
    try:
        qss = THEME_FILE.read_text(encoding="utf-8")
        # QSS url() needs absolute paths; resolve them at load time.
        app.setStyleSheet(recolour(apply_tokens(qss.replace("@STYLES@", STYLES_DIR.as_posix())), normalise(name)))
    except OSError:
        log.exception("Could not load theme file %s", THEME_FILE)
    notify_theme_changed()
    _watch_system(app)


def apply_theme(app: QApplication, name: str) -> None:
    """Re-style the running app with a colour preset (no restart needed)."""
    load_theme(app, name)
