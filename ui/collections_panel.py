"""Collections sidebar panel (tree) and the 'Save request' dialog."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMenu,
    QMessageBox,
    QPushButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from services.collection_service import COLLECTION, FOLDER, REQUEST, CollectionError, CollectionService

_ID = Qt.ItemDataRole.UserRole
_KIND = Qt.ItemDataRole.UserRole + 1
_NEW = -1  # combo sentinel: create a new collection


class SaveRequestDialog(QDialog):
    """Pick a name and destination (existing collection/folder, or a new collection)."""

    def __init__(self, service: CollectionService, default_name: str = "", parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Save Request")
        self.setMinimumWidth(420)
        self.name_input = QLineEdit(default_name)
        self.dest_combo = QComboBox()
        for item_id, path in service.containers():
            self.dest_combo.addItem(path, item_id)
        self.dest_combo.addItem("＋ New collection…", _NEW)
        self.new_input = QLineEdit()
        self.new_input.setPlaceholderText("New collection name")
        self.dest_combo.currentIndexChanged.connect(self._sync)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form = QFormLayout(self)
        form.addRow("Request name", self.name_input)
        form.addRow("Save to", self.dest_combo)
        form.addRow("", self.new_input)
        form.addRow(buttons)
        self._sync()

    def _sync(self) -> None:
        self.new_input.setVisible(self.dest_combo.currentData() == _NEW)

    def result_values(self) -> tuple[str, int | None, str]:
        """(request name, destination id or None for new, new collection name)."""
        dest = self.dest_combo.currentData()
        return self.name_input.text(), (None if dest == _NEW else dest), self.new_input.text()


def save_request_flow(service: CollectionService, spec, default_name: str, parent: QWidget) -> tuple[int, str] | None:
    """Run the dialog and save. Returns (item_id, name) or None if cancelled/failed."""
    dlg = SaveRequestDialog(service, default_name, parent)
    if dlg.exec() != QDialog.DialogCode.Accepted:
        return None
    name, dest, new_collection = dlg.result_values()
    try:
        if dest is None:
            dest = service.create_collection(new_collection)
        return service.save_request(name, dest, spec), name.strip()
    except CollectionError as exc:
        QMessageBox.warning(parent, "Cannot save", str(exc))
        return None


class CollectionsPanel(QWidget):
    open_requested = Signal(int)  # saved request item id
    deleted = Signal(int)

    def __init__(self, service: CollectionService, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._service = service
        title = QLabel("Collections")
        title.setObjectName("PanelTitle")
        self.tree = QTreeWidget()
        self.tree.setObjectName("CollectionTree")
        self.tree.setHeaderHidden(True)
        self.tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tree.setEditTriggers(QTreeWidget.EditTrigger.NoEditTriggers)
        self.empty = QLabel("No collections yet. Create one, or save a request with Ctrl/Cmd+S.")
        self.empty.setObjectName("PanelHint")
        self.empty.setWordWrap(True)
        self.new_btn = QPushButton("New Collection")
        row = QHBoxLayout()
        row.addWidget(self.new_btn)
        row.addStretch(1)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(10)
        layout.addWidget(title)
        layout.addLayout(row)
        layout.addWidget(self.empty)
        layout.addWidget(self.tree, 1)

        self.new_btn.clicked.connect(self._new_collection)
        self.tree.itemDoubleClicked.connect(self._activated)
        self.tree.customContextMenuRequested.connect(self._menu)
        service.changed.connect(self.refresh)
        self.refresh()

    # -- view ---------------------------------------------------------------
    def refresh(self) -> None:
        expanded = {self.tree.topLevelItem(i).data(0, _ID) for i in range(self.tree.topLevelItemCount())
                    if self.tree.topLevelItem(i).isExpanded()}
        self.tree.clear()
        items = self._service.items()
        nodes: dict[int, QTreeWidgetItem] = {}
        for it in items:  # parents may sort after children, so build nodes first
            label = f"{it.method:<6} {it.name}" if it.kind == REQUEST else it.name
            node = QTreeWidgetItem([label])
            node.setData(0, _ID, it.id)
            node.setData(0, _KIND, it.kind)
            nodes[it.id] = node
        for it in items:
            parent = nodes.get(it.parent_id) if it.parent_id is not None else None
            (parent.addChild(nodes[it.id]) if parent else self.tree.addTopLevelItem(nodes[it.id]))
        for item_id in expanded | set(nodes) if not expanded else expanded:
            if item_id in nodes:
                nodes[item_id].setExpanded(True)
        self.empty.setVisible(not items)

    def _selected(self) -> tuple[int, str] | None:
        node = self.tree.currentItem()
        return (node.data(0, _ID), node.data(0, _KIND)) if node else None

    # -- actions ------------------------------------------------------------
    def _activated(self, node: QTreeWidgetItem) -> None:
        if node.data(0, _KIND) == REQUEST:
            self.open_requested.emit(node.data(0, _ID))

    def _ask(self, title: str, label: str, text: str = "") -> str | None:
        value, ok = QInputDialog.getText(self, title, label, text=text)
        return value if ok else None

    def _run(self, fn, *args) -> None:
        try:
            fn(*args)
        except CollectionError as exc:
            QMessageBox.warning(self, "Collections", str(exc))

    def _new_collection(self) -> None:
        name = self._ask("New Collection", "Collection name")
        if name is not None:
            self._run(self._service.create_collection, name)

    def _menu(self, pos) -> None:
        node = self.tree.itemAt(pos)
        menu = QMenu(self)
        if node is None:
            menu.addAction("New Collection", self._new_collection)
        else:
            self.tree.setCurrentItem(node)
            item_id, kind = node.data(0, _ID), node.data(0, _KIND)
            if kind == REQUEST:
                menu.addAction("Open", lambda: self.open_requested.emit(item_id))
            if kind in (COLLECTION, FOLDER):
                menu.addAction("New Folder…", lambda: self._new_folder(item_id))
            menu.addAction("Rename…", lambda: self._rename(item_id, node.text(0).split(None, 1)[-1] if kind == REQUEST else node.text(0)))
            menu.addAction("Duplicate", lambda: self._run(self._service.duplicate, item_id))
            menu.addSeparator()
            menu.addAction("Delete…", lambda: self._delete(item_id, kind, node.text(0)))
        menu.exec(self.tree.viewport().mapToGlobal(pos))

    def _new_folder(self, parent_id: int) -> None:
        name = self._ask("New Folder", "Folder name")
        if name is not None:
            self._run(self._service.create_folder, name, parent_id)

    def _rename(self, item_id: int, current: str) -> None:
        name = self._ask("Rename", "New name", current)
        if name is not None:
            self._run(self._service.rename, item_id, name)

    def _delete(self, item_id: int, kind: str, label: str) -> None:
        extra = " and everything inside it" if kind != REQUEST else ""
        answer = QMessageBox.question(self, "Delete", f"Delete '{label.strip()}'{extra}? This cannot be undone.")
        if answer == QMessageBox.StandardButton.Yes:
            self._service.delete(item_id)
            self.deleted.emit(item_id)
