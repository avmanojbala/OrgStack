"""Environments: named sets of ``{{variables}}``. Secret values live in the OS keychain, never in SQLite."""

from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass

from PySide6.QtCore import QObject, Signal

from database.db import Database
from security.credential_store import CredentialStore

# Built-ins always win over environment values and cannot be redefined.
RESERVED = frozenset({"instance_url", "api_version", "access_token", "login_url", "org_name"})
_NAME = re.compile(r"^[A-Za-z_][\w.\-]*$")
_ENV_SCOPE = 0  # pseudo org id for the credential store; real org ids start at 1
MAX_NAME = 80


class EnvironmentValidationError(ValueError):
    """User-facing validation problem."""


@dataclass
class EnvVar:
    name: str
    value: str
    secret: bool = False


@dataclass(frozen=True)
class Environment:
    id: int
    name: str


def _secret_key(env_id: int, var: str) -> str:
    return f"env:{env_id}:{var}"


class EnvironmentService(QObject):
    environments_changed = Signal()
    active_changed = Signal(object)  # int | None

    def __init__(self, db: Database, store: CredentialStore, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._db, self._store = db, store

    # -- environments -----------------------------------------------------
    def list(self) -> list[Environment]:
        rows = self._db.conn.execute("SELECT id, name FROM environments ORDER BY name COLLATE NOCASE").fetchall()
        return [Environment(r["id"], r["name"]) for r in rows]

    @staticmethod
    def _clean(name: str) -> str:
        name = name.strip()
        if not name:
            raise EnvironmentValidationError("Name is required.")
        if len(name) > MAX_NAME:
            raise EnvironmentValidationError(f"Name must be at most {MAX_NAME} characters.")
        return name

    def create(self, name: str) -> int:
        name = self._clean(name)
        try:
            with self._db.conn:
                cur = self._db.conn.execute("INSERT INTO environments (name) VALUES (?)", (name,))
        except sqlite3.IntegrityError as exc:
            raise EnvironmentValidationError(f"An environment named '{name}' already exists.") from exc
        self.environments_changed.emit()
        return int(cur.lastrowid)

    def rename(self, env_id: int, name: str) -> None:
        name = self._clean(name)
        try:
            with self._db.conn:
                self._db.conn.execute("UPDATE environments SET name = ? WHERE id = ?", (name, env_id))
        except sqlite3.IntegrityError as exc:
            raise EnvironmentValidationError(f"An environment named '{name}' already exists.") from exc
        self.environments_changed.emit()

    def delete(self, env_id: int) -> None:
        for var in self._secret_names(env_id):
            self._store.delete(_ENV_SCOPE, _secret_key(env_id, var))
        was_active = self.active_id() == env_id
        with self._db.conn:
            self._db.conn.execute("DELETE FROM environments WHERE id = ?", (env_id,))
            if was_active:
                self._db.conn.execute("DELETE FROM app_state WHERE key = 'active_environment_id'")
        self.environments_changed.emit()
        if was_active:
            self.active_changed.emit(None)

    # -- variables --------------------------------------------------------
    def _secret_names(self, env_id: int) -> list[str]:
        rows = self._db.conn.execute(
            "SELECT name FROM env_vars WHERE env_id = ? AND is_secret = 1", (env_id,)
        ).fetchall()
        return [r["name"] for r in rows]

    def variable_names(self, env_id: int) -> list[str]:
        """Variable names only; never touches the keychain (safe for autocomplete)."""
        rows = self._db.conn.execute(
            "SELECT name FROM env_vars WHERE env_id = ? ORDER BY name COLLATE NOCASE", (env_id,)
        ).fetchall()
        return [r["name"] for r in rows]

    def get_variables(self, env_id: int) -> list[EnvVar]:
        rows = self._db.conn.execute(
            "SELECT name, value, is_secret FROM env_vars WHERE env_id = ? ORDER BY name COLLATE NOCASE", (env_id,)
        ).fetchall()
        out = []
        for r in rows:
            secret = bool(r["is_secret"])
            value = (self._store.get(_ENV_SCOPE, _secret_key(env_id, r["name"])) or "") if secret else r["value"]
            out.append(EnvVar(r["name"], value, secret))
        return out

    def set_variables(self, env_id: int, variables: list[EnvVar]) -> None:
        """Replace the environment's variables. Validates first, so a bad row changes nothing."""
        seen: set[str] = set()
        for v in variables:
            v.name = v.name.strip()
            if not _NAME.match(v.name):
                raise EnvironmentValidationError(f"Invalid variable name '{v.name}'. Use letters, digits, _ . - and start with a letter or _.")
            if v.name in RESERVED:
                raise EnvironmentValidationError(f"'{v.name}' is a built-in variable and cannot be redefined.")
            if v.name.lower() in seen:
                raise EnvironmentValidationError(f"Duplicate variable '{v.name}'.")
            seen.add(v.name.lower())
        old_secrets = set(self._secret_names(env_id))
        for v in variables:
            if v.secret:
                self._store.set(_ENV_SCOPE, _secret_key(env_id, v.name), v.value)
        with self._db.conn:
            self._db.conn.execute("DELETE FROM env_vars WHERE env_id = ?", (env_id,))
            self._db.conn.executemany(
                "INSERT INTO env_vars (env_id, name, value, is_secret) VALUES (?, ?, ?, ?)",
                [(env_id, v.name, "" if v.secret else v.value, int(v.secret)) for v in variables],
            )
        for gone in old_secrets - {v.name for v in variables if v.secret}:
            self._store.delete(_ENV_SCOPE, _secret_key(env_id, gone))
        self.environments_changed.emit()

    # -- active environment -------------------------------------------------
    def active_id(self) -> int | None:
        row = self._db.conn.execute("SELECT value FROM app_state WHERE key = 'active_environment_id'").fetchone()
        if not row:
            return None
        env = self._db.conn.execute("SELECT id FROM environments WHERE id = ?", (int(row["value"]),)).fetchone()
        return env["id"] if env else None

    def set_active(self, env_id: int | None) -> None:
        with self._db.conn:
            if env_id is None:
                self._db.conn.execute("DELETE FROM app_state WHERE key = 'active_environment_id'")
            else:
                self._db.conn.execute(
                    "INSERT INTO app_state (key, value) VALUES ('active_environment_id', ?) "
                    "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                    (str(env_id),),
                )
        self.active_changed.emit(env_id)

    def active_variables(self) -> dict[str, str]:
        """name -> value for the active environment (reads secrets from the keychain)."""
        env_id = self.active_id()
        if env_id is None:
            return {}
        return {v.name: v.value for v in self.get_variables(env_id)}
