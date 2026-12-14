"""SQLite access and schema migrations."""

from __future__ import annotations

import logging
import sqlite3
from pathlib import Path

log = logging.getLogger(__name__)

_MIGRATIONS: list[str] = [
    # v1
    """
    CREATE TABLE orgs (
        id            INTEGER PRIMARY KEY AUTOINCREMENT,
        name          TEXT NOT NULL UNIQUE COLLATE NOCASE,
        org_type      TEXT NOT NULL,
        login_url     TEXT NOT NULL,
        auth_flow     TEXT NOT NULL,
        client_id     TEXT NOT NULL DEFAULT '',
        username      TEXT NOT NULL DEFAULT '',
        callback_url  TEXT NOT NULL DEFAULT '',
        scopes        TEXT NOT NULL DEFAULT '',
        audience      TEXT NOT NULL DEFAULT '',
        api_version   TEXT NOT NULL DEFAULT '',
        org_id        TEXT NOT NULL DEFAULT '',
        instance_url  TEXT NOT NULL DEFAULT '',
        auth_username TEXT NOT NULL DEFAULT '',
        status        TEXT NOT NULL DEFAULT 'not_authenticated'
    );
    CREATE TABLE app_state (
        key   TEXT PRIMARY KEY,
        value TEXT NOT NULL
    );
    """,
    # v2: collections (single tree table), environments, history
    """
    CREATE TABLE items (
        id        INTEGER PRIMARY KEY AUTOINCREMENT,
        parent_id INTEGER REFERENCES items(id) ON DELETE CASCADE,
        kind      TEXT NOT NULL CHECK (kind IN ('collection', 'folder', 'request')),
        name      TEXT NOT NULL,
        method    TEXT NOT NULL DEFAULT '',
        spec      TEXT NOT NULL DEFAULT ''
    );
    CREATE INDEX idx_items_parent ON items(parent_id);
    CREATE TABLE environments (
        id   INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL UNIQUE COLLATE NOCASE
    );
    CREATE TABLE env_vars (
        id        INTEGER PRIMARY KEY AUTOINCREMENT,
        env_id    INTEGER NOT NULL REFERENCES environments(id) ON DELETE CASCADE,
        name      TEXT NOT NULL,
        value     TEXT NOT NULL DEFAULT '',   -- always '' for secret variables (value lives in the keychain)
        is_secret INTEGER NOT NULL DEFAULT 0,
        UNIQUE (env_id, name)
    );
    CREATE TABLE history (
        id         INTEGER PRIMARY KEY AUTOINCREMENT,
        ts         TEXT NOT NULL,
        method     TEXT NOT NULL,
        url        TEXT NOT NULL,
        org_name   TEXT NOT NULL DEFAULT '',
        status     INTEGER,
        elapsed_ms REAL,
        size       INTEGER,
        error      TEXT NOT NULL DEFAULT '',
        spec       TEXT NOT NULL
    );
    """,
]


class Database:
    def __init__(self, path: str | Path) -> None:
        self.path = str(path)
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(self.path)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys = ON")
        self._migrate()

    def _migrate(self) -> None:
        version = self.conn.execute("PRAGMA user_version").fetchone()[0]
        for target, script in enumerate(_MIGRATIONS, start=1):
            if target > version:
                log.info("Applying DB migration v%d", target)
                with self.conn:
                    self.conn.executescript(script)
                    self.conn.execute(f"PRAGMA user_version = {target}")

    def close(self) -> None:
        self.conn.close()
