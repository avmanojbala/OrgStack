"""Request history. Stores the *unresolved*, secret-scrubbed spec and basic result metadata; never responses."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone

from PySide6.QtCore import QObject, Signal

from database.db import Database
from services import spec_codec
from services.request_service import RequestSpec

MAX_ENTRIES = 500


@dataclass(frozen=True)
class HistoryEntry:
    id: int
    ts: str
    method: str
    url: str
    org_name: str
    status: int | None
    elapsed_ms: float | None
    size: int | None
    error: str


class HistoryService(QObject):
    changed = Signal()

    def __init__(self, db: Database, parent: QObject | None = None, max_entries: int = MAX_ENTRIES) -> None:
        super().__init__(parent)
        self._db, self._max = db, max_entries

    def add(
        self,
        spec: RequestSpec,
        org_name: str = "",
        status: int | None = None,
        elapsed_ms: float | None = None,
        size: int | None = None,
        error: str = "",
    ) -> None:
        safe = spec_codec.sanitize(spec)  # scrubbed once for the URL column, again inside dumps (idempotent)
        with self._db.conn:
            self._db.conn.execute(
                "INSERT INTO history (ts, method, url, org_name, status, elapsed_ms, size, error, spec) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    datetime.now(timezone.utc).isoformat(timespec="seconds"),
                    safe.method.upper(), safe.url, org_name, status, elapsed_ms, size, error[:300],
                    spec_codec.dumps(spec),
                ),
            )
            self._db.conn.execute(
                "DELETE FROM history WHERE id NOT IN (SELECT id FROM history ORDER BY id DESC LIMIT ?)", (self._max,)
            )
        self.changed.emit()

    def list(self, search: str = "", limit: int = 200) -> list[HistoryEntry]:
        like = f"%{search.strip().replace('%', '').replace('_', '')}%"
        rows = self._db.conn.execute(
            "SELECT id, ts, method, url, org_name, status, elapsed_ms, size, error FROM history "
            "WHERE url LIKE ? OR method LIKE ? ORDER BY id DESC LIMIT ?",
            (like, like, limit),
        ).fetchall()
        return [HistoryEntry(**dict(r)) for r in rows]

    def load_spec(self, entry_id: int) -> RequestSpec | None:
        r = self._db.conn.execute("SELECT spec FROM history WHERE id = ?", (entry_id,)).fetchone()
        return spec_codec.loads(r["spec"]) if r else None

    def delete(self, entry_id: int) -> None:
        with self._db.conn:
            self._db.conn.execute("DELETE FROM history WHERE id = ?", (entry_id,))
        self.changed.emit()

    def clear(self) -> None:
        with self._db.conn:
            self._db.conn.execute("DELETE FROM history")
        self.changed.emit()
