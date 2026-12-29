"""OrgStack – application entry point."""

from __future__ import annotations

import logging
import sys

from PySide6.QtWidgets import QApplication

from app.config import APP_NAME, APP_VERSION
from app.main_window import MainWindow
from app.theme import load_theme
from security.redact import install_log_redaction


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    install_log_redaction()
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setApplicationVersion(APP_VERSION)
    app.setOrganizationName("OrgStack")
    from PySide6.QtGui import QIcon

    from app.config import BASE_DIR

    app.setWindowIcon(QIcon(str(BASE_DIR / "assets" / "icon.png")))

    from PySide6.QtCore import QSettings

    from app.themes import THEME_KEY, load_custom, load_font, load_mode, normalise

    settings = QSettings("OrgStack", "OrgStack")
    load_custom(settings)
    load_font(settings)
    load_mode(settings)
    load_theme(app, normalise(settings.value(THEME_KEY, "")))

    window = MainWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
