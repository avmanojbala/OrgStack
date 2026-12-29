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

    from PySide6.QtCore import QSettings

    from app.themes import THEME_KEY, normalise

    load_theme(app, normalise(QSettings("OrgStack", "OrgStack").value(THEME_KEY, "")))

    window = MainWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
