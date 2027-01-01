"""Org management: CRUD, validation and the active-org selection."""

from __future__ import annotations

import dataclasses
import sqlite3
from urllib.parse import urlparse

from PySide6.QtCore import QObject, Signal

from database.db import Database
from database.models import SESSION_ID_FLOW, Org

_FIELDS = [f.name for f in dataclasses.fields(Org) if f.name != "id"]


class OrgValidationError(ValueError):
    """Raised with a user-readable message when org input is invalid."""


def validate_org(org: Org) -> None:
    if not org.name.strip():
        raise OrgValidationError("Name is required.")
    parsed = urlparse(org.login_url.strip())
    if parsed.scheme != "https" or not parsed.hostname:
        raise OrgValidationError("Login URL must be a valid https:// URL.")
    if org.auth_flow == SESSION_ID_FLOW:
        # For this flow the "login URL" is the org's own instance / My Domain URL.
        if (parsed.hostname or "") in ("login.salesforce.com", "test.salesforce.com"):
            raise OrgValidationError(
                "For Session ID, enter your org's own URL (e.g. https://mydomain.my.salesforce.com), "
                "not login/test.salesforce.com."
            )
    elif org.auth_flow == "JWT Bearer" and not org.username.strip():
        raise OrgValidationError("JWT Bearer requires a username.")
    if org.auth_flow not in ("Authorization Code + PKCE", SESSION_ID_FLOW) and not org.client_id.strip():
        # PKCE can also be completed with a client id later; others cannot.
        raise OrgValidationError("Consumer Key (Client ID) is required for this flow.")
    if org.auth_flow == "Authorization Code + PKCE":
        cb = urlparse(org.callback_url.strip())
        if cb.scheme != "http" or cb.hostname not in ("localhost", "127.0.0.1") or not cb.port:
            raise OrgValidationError(
                "Callback URL must be a loopback URL with a port, e.g. http://localhost:8080/callback."
            )
    if not org.api_version.strip().startswith("v"):
        raise OrgValidationError("API version should look like v62.0.")


class OrgService(QObject):
    orgs_changed = Signal()
    active_changed = Signal(object)  # Org | None

    def __init__(self, db: Database, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._db = db

    # -- reads ------------------------------------------------------------
    def list_orgs(self) -> list[Org]:
        rows = self._db.conn.execute("SELECT * FROM orgs ORDER BY name COLLATE NOCASE").fetchall()
        return [self._to_org(r) for r in rows]

    def get(self, org_id: int) -> Org | None:
        row = self._db.conn.execute("SELECT * FROM orgs WHERE id = ?", (org_id,)).fetchone()
        return self._to_org(row) if row else None

    def active_org(self) -> Org | None:
        row = self._db.conn.execute("SELECT value FROM app_state WHERE key = 'active_org_id'").fetchone()
        return self.get(int(row["value"])) if row else None

    # -- writes -----------------------------------------------------------
    def add(self, org: Org) -> Org:
        validate_org(org)
        cols = ", ".join(_FIELDS)
        marks = ", ".join("?" for _ in _FIELDS)
        try:
            with self._db.conn:
                cur = self._db.conn.execute(
                    f"INSERT INTO orgs ({cols}) VALUES ({marks})", self._values(org)
                )
        except sqlite3.IntegrityError as exc:
            raise OrgValidationError(f"An org named '{org.name}' already exists.") from exc
        org.id = cur.lastrowid
        first = len(self.list_orgs()) == 1
        self.orgs_changed.emit()
        if first:
            self.set_active(org.id)
        return org

    def update(self, org: Org) -> None:
        if org.id is None:
            raise ValueError("Cannot update an org without an id.")
        validate_org(org)
        sets = ", ".join(f"{f} = ?" for f in _FIELDS)
        try:
            with self._db.conn:
                self._db.conn.execute(
                    f"UPDATE orgs SET {sets} WHERE id = ?", (*self._values(org), org.id)
                )
        except sqlite3.IntegrityError as exc:
            raise OrgValidationError(f"An org named '{org.name}' already exists.") from exc
        self.orgs_changed.emit()
        active = self.active_org()
        if active and active.id == org.id:
            self.active_changed.emit(active)

    def delete(self, org_id: int) -> None:
        was_active = (a := self.active_org()) is not None and a.id == org_id
        with self._db.conn:
            self._db.conn.execute("DELETE FROM orgs WHERE id = ?", (org_id,))
            if was_active:
                self._db.conn.execute("DELETE FROM app_state WHERE key = 'active_org_id'")
        self.orgs_changed.emit()
        if was_active:
            self.active_changed.emit(None)

    def set_connection(
        self, org_id: int, status: str, sf_org_id: str = "", instance_url: str = "", auth_username: str = ""
    ) -> None:
        """Record runtime connection state (no secrets) and notify listeners."""
        with self._db.conn:
            self._db.conn.execute(
                "UPDATE orgs SET status = ?, org_id = ?, instance_url = ?, auth_username = ? WHERE id = ?",
                (status, sf_org_id, instance_url, auth_username, org_id),
            )
        self.orgs_changed.emit()
        active = self.active_org()
        if active and active.id == org_id:
            self.active_changed.emit(active)

    def reset_statuses(self) -> None:
        """Sessions live in memory only, so nothing is 'connected' after a restart."""
        with self._db.conn:
            self._db.conn.execute("UPDATE orgs SET status = 'not_authenticated'")

    def set_active(self, org_id: int | None) -> None:
        with self._db.conn:
            if org_id is None:
                self._db.conn.execute("DELETE FROM app_state WHERE key = 'active_org_id'")
            else:
                self._db.conn.execute(
                    "INSERT INTO app_state (key, value) VALUES ('active_org_id', ?) "
                    "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                    (str(org_id),),
                )
        self.active_changed.emit(self.active_org())

    # -- helpers ----------------------------------------------------------
    @staticmethod
    def _values(org: Org) -> list:
        return [getattr(org, f).strip() if isinstance(getattr(org, f), str) else getattr(org, f)
                for f in _FIELDS]

    @staticmethod
    def _to_org(row: sqlite3.Row) -> Org:
        return Org(**{k: row[k] for k in row.keys()})
