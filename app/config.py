"""Static application configuration and constants."""

from __future__ import annotations

import sys
from pathlib import Path

APP_NAME = "OrgStack"
APP_VERSION = "0.1.0"

# When frozen by PyInstaller, bundled data lives under sys._MEIPASS.
BASE_DIR = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
STYLES_DIR = BASE_DIR / "app" / "styles"
THEME_FILE = STYLES_DIR / "theme.qss"

# Configurable rather than hardcoded across the app (dev rule #15).
DEFAULT_API_VERSION = "v62.0"

HTTP_METHODS = ("GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS")

# (key, label) – order is the order shown in the sidebar rail.
SIDEBAR_SECTIONS = (
    ("collections", "Collections"),
    ("history", "History"),
    ("connections", "Connections"),
    ("environments", "Environments"),
    ("tools", "SF Tools"),
    ("settings", "Settings"),
    ("chat", "Chat"),
)

BODY_TYPES = ("none", "JSON", "Raw", "XML", "Form URL Encoded", "Multipart Form")
AUTH_TYPES = ("No Auth", "Bearer Token", "Salesforce Org Session")


# Names used before the project was renamed to OrgStack (see app/migration.py).
LEGACY_ORG_DIR = "SalesforceApiWorkbench"
LEGACY_APP_DIR = "Salesforce API Workbench"
LEGACY_KEYRING_SERVICE = "salesforce-api-workbench"


def default_db_path() -> Path:
    """Per-user location for the SQLite file (override with ORGSTACK_DB_PATH)."""
    import os

    override = os.environ.get("ORGSTACK_DB_PATH") or os.environ.get("SFWB_DB_PATH")
    if override:
        return Path(override)
    from PySide6.QtCore import QStandardPaths

    base = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppDataLocation)
    return Path(base) / "orgstack.sqlite3"
