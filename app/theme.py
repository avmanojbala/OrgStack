"""Loads the QSS theme and applies the Fusion base style."""

from __future__ import annotations

import logging

from PySide6.QtGui import QFont
from PySide6.QtWidgets import QApplication

from app.config import STYLES_DIR, THEME_FILE

log = logging.getLogger(__name__)


def load_theme(app: QApplication) -> None:
    app.setStyle("Fusion")
    font = QFont(app.font())
    font.setPointSize(12)
    app.setFont(font)
    try:
        qss = THEME_FILE.read_text(encoding="utf-8")
        # QSS url() needs absolute paths; resolve them at load time.
        app.setStyleSheet(qss.replace("@STYLES@", STYLES_DIR.as_posix()))
    except OSError:
        log.exception("Could not load theme file %s", THEME_FILE)
