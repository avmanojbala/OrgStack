"""Collections: a tree of collections > folders > saved requests (SQLite-backed)."""

from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import QObject, Signal

from database.db import Database
from services import spec_codec
from services.request_service import RequestSpec

COLLECTION, FOLDER, REQUEST = "collection", "folder", "request"
MAX_NAME = 120


class CollectionError(ValueError):
    """User-facing validation problem."""


@dataclass(frozen=True)
class Item:
    id: int
    parent_id: int | None
    kind: str
    name: str
    method: str


class CollectionService(QObject):
    changed = Signal()

    def __init__(self, db: Database, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._db = db

    # -- reads ------------------------------------------------------------
    def items(self) -> list[Item]:
        rows = self._db.conn.execute(
            "SELECT id, parent_id, kind, name, method FROM items ORDER BY name COLLATE NOCASE, id"
        ).fetchall()
        return [Item(r["id"], r["parent_id"], r["kind"], r["name"], r["method"]) for r in rows]

    def get(self, item_id: int) -> Item | None:
        r = self._db.conn.execute(
            "SELECT id, parent_id, kind, name, method FROM items WHERE id = ?", (item_id,)
        ).fetchone()
        return Item(r["id"], r["parent_id"], r["kind"], r["name"], r["method"]) if r else None

    def load_spec(self, item_id: int) -> RequestSpec:
        r = self._db.conn.execute("SELECT spec FROM items WHERE id = ? AND kind = 'request'", (item_id,)).fetchone()
        if r is None:
            raise CollectionError("Saved request no longer exists.")
        return spec_codec.loads(r["spec"])

    def containers(self) -> list[tuple[int, str]]:
        """(id, 'Collection / Folder / …') for every collection and folder, for 'save to' pickers."""
        items = self.items()
        by_id = {i.id: i for i in items}

        def path(i: Item) -> str:
            parts = [i.name]
            while i.parent_id is not None and i.parent_id in by_id:
                i = by_id[i.parent_id]
                parts.append(i.name)
            return " / ".join(reversed(parts))

        out = [(i.id, path(i)) for i in items if i.kind in (COLLECTION, FOLDER)]
        return sorted(out, key=lambda t: t[1].lower())

    # -- writes -----------------------------------------------------------
    @staticmethod
    def _clean(name: str) -> str:
        name = name.strip()
        if not name:
            raise CollectionError("Name is required.")
        if len(name) > MAX_NAME:
            raise CollectionError(f"Name must be at most {MAX_NAME} characters.")
        return name

    def _check_parent(self, kind: str, parent_id: int | None) -> None:
        if kind == COLLECTION:
            if parent_id is not None:
                raise CollectionError("A collection cannot be nested.")
            return
        parent = self.get(parent_id) if parent_id is not None else None
        if parent is None or parent.kind not in (COLLECTION, FOLDER):
            raise CollectionError("Choose a collection or folder to save into.")

    def _insert(self, kind: str, name: str, parent_id: int | None, method: str = "", spec: str = "") -> int:
        name = self._clean(name)
        self._check_parent(kind, parent_id)
        with self._db.conn:
            cur = self._db.conn.execute(
                "INSERT INTO items (parent_id, kind, name, method, spec) VALUES (?, ?, ?, ?, ?)",
                (parent_id, kind, name, method, spec),
            )
        self.changed.emit()
        return int(cur.lastrowid)

    def create_collection(self, name: str) -> int:
        return self._insert(COLLECTION, name, None)

    def create_folder(self, name: str, parent_id: int) -> int:
        return self._insert(FOLDER, name, parent_id)

    def save_request(self, name: str, parent_id: int, spec: RequestSpec) -> int:
        return self._insert(REQUEST, name, parent_id, spec.method.upper(), spec_codec.dumps(spec))

    def update_request(self, item_id: int, spec: RequestSpec) -> None:
        item = self.get(item_id)
        if item is None or item.kind != REQUEST:
            raise CollectionError("Saved request no longer exists.")
        with self._db.conn:
            self._db.conn.execute(
                "UPDATE items SET spec = ?, method = ? WHERE id = ?",
                (spec_codec.dumps(spec), spec.method.upper(), item_id),
            )
        self.changed.emit()

    def rename(self, item_id: int, name: str) -> None:
        name = self._clean(name)
        with self._db.conn:
            self._db.conn.execute("UPDATE items SET name = ? WHERE id = ?", (name, item_id))
        self.changed.emit()

    def delete(self, item_id: int) -> None:
        with self._db.conn:  # children are removed by ON DELETE CASCADE
            self._db.conn.execute("DELETE FROM items WHERE id = ?", (item_id,))
        self.changed.emit()

    def duplicate(self, item_id: int) -> int:
        """Copy a request, or a folder/collection with everything under it, next to the original."""
        src = self.get(item_id)
        if src is None:
            raise CollectionError("Item no longer exists.")
        with self._db.conn:
            new_id = self._copy(src, src.parent_id, f"{src.name} (copy)"[:MAX_NAME])
        self.changed.emit()
        return new_id

    def _copy(self, src: Item, parent_id: int | None, name: str) -> int:
        row = self._db.conn.execute("SELECT spec FROM items WHERE id = ?", (src.id,)).fetchone()
        cur = self._db.conn.execute(
            "INSERT INTO items (parent_id, kind, name, method, spec) VALUES (?, ?, ?, ?, ?)",
            (parent_id, src.kind, name, src.method, row["spec"]),
        )
        new_id = int(cur.lastrowid)
        for child in [i for i in self.items() if i.parent_id == src.id]:
            self._copy(child, new_id, child.name)
        return new_id
