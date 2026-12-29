"""Object & field metadata explorer (describe-global + sObject describe)."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QFileDialog, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem,
    QMessageBox, QPlainTextEdit, QPushButton, QSplitter, QTableWidget, QTableWidgetItem, QTabWidget, QVBoxLayout, QWidget,
)

from services import metadata
from services import salesforce_api as sf
from services.request_service import ResponseData
from ui.tool_tabs import ToolTab
from app.themes import fg

FIELD_COLUMNS = ["API name", "Label", "Type", "Length", "Required", "Custom", "Updateable", "References"]


def _table(headers: list[str]) -> QTableWidget:
    t = QTableWidget(0, len(headers))
    t.setHorizontalHeaderLabels(headers)
    t.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    t.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    t.setAlternatingRowColors(True)
    t.horizontalHeader().setStretchLastSection(True)
    return t


class MetadataTab(ToolTab):
    def __init__(self, controller, parent=None) -> None:
        super().__init__(controller, parent)
        self._objects: list[metadata.SObjectInfo] = []
        self._desc: metadata.ObjectDescribe | None = None

        self.load_button = QPushButton("Load objects")
        self.load_button.setObjectName("SendButton")
        self.custom_only = QCheckBox("Custom only")
        self.object_filter = QLineEdit()
        self.object_filter.setPlaceholderText("Filter objects…")
        self.object_filter.setClearButtonEnabled(True)
        self.object_list = QListWidget()
        left = QWidget()
        ll = QVBoxLayout(left)
        ll.setContentsMargins(0, 0, 0, 0)
        row = QHBoxLayout()
        row.addWidget(self.load_button)
        row.addWidget(self.custom_only)
        ll.addLayout(row)
        ll.addWidget(self.object_filter)
        ll.addWidget(self.object_list, 1)

        self.title = QLabel("Select an object")
        self.title.setObjectName("PanelTitle")
        self.field_filter = QLineEdit()
        self.field_filter.setPlaceholderText("Filter fields…")
        self.field_filter.setClearButtonEnabled(True)
        self.copy_select = QPushButton("Copy SELECT")
        self.export_button = QPushButton("Export CSV…")
        self.copy_select.setEnabled(False)
        self.export_button.setEnabled(False)
        self.fields = _table(FIELD_COLUMNS)
        self.children = _table(["Relationship", "Child object", "Field"])
        self.picklist = QPlainTextEdit()
        self.picklist.setReadOnly(True)
        self.picklist.setPlaceholderText("Select a picklist field to see its active values.")
        tabs = QTabWidget()
        fields_page = QWidget()
        fl = QVBoxLayout(fields_page)
        fl.setContentsMargins(0, 6, 0, 0)
        frow = QHBoxLayout()
        frow.addWidget(self.field_filter, 1)
        frow.addWidget(self.copy_select)
        frow.addWidget(self.export_button)
        fl.addLayout(frow)
        split = QSplitter(Qt.Orientation.Vertical)
        split.addWidget(self.fields)
        split.addWidget(self.picklist)
        split.setStretchFactor(0, 4)
        fl.addWidget(split, 1)
        tabs.addTab(fields_page, "Fields")
        tabs.addTab(self.children, "Child relationships")
        right = QWidget()
        rl = QVBoxLayout(right)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.addWidget(self.title)
        rl.addWidget(tabs, 1)

        self.status = QLabel("Press 'Load objects' to list the active org's sObjects.")
        self.status.setObjectName("PanelHint")
        self.status.setWordWrap(True)
        outer = QSplitter(Qt.Orientation.Horizontal)
        outer.addWidget(left)
        outer.addWidget(right)
        outer.setSizes([280, 800])
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 8)
        layout.addWidget(outer, 1)
        layout.addWidget(self.status)

        self.load_button.clicked.connect(self.run)
        self.object_filter.textChanged.connect(self._fill_objects)
        self.custom_only.toggled.connect(self._fill_objects)
        self.object_list.currentItemChanged.connect(self._on_pick)
        self.field_filter.textChanged.connect(self._fill_fields)
        self.fields.itemSelectionChanged.connect(self._show_picklist)
        self.copy_select.clicked.connect(self.copy_select_statement)
        self.export_button.clicked.connect(self.export_csv)

    def tab_title(self) -> str:
        return "Metadata Explorer"

    def _error(self, message: str) -> None:
        self.status.setStyleSheet(f"color: {fg('#ff6b6b')};")
        self.status.setText(message)

    # -- objects ---------------------------------------------------------------------
    def run(self) -> None:
        if self._controller.is_running(self):
            return
        self.status.setStyleSheet("")
        self.status.setText("Loading objects…")
        self._start(metadata.objects_spec(), self._on_objects, self._error)

    def _on_objects(self, resp: ResponseData) -> None:
        try:
            if resp.status_code != 200:
                raise ValueError(sf.api_error_message(resp.text(), resp.status_code))
            self._objects = metadata.parse_objects(resp.text())
        except ValueError as exc:
            self._error(str(exc))
            return
        self._fill_objects()
        self.status.setText(f"{len(self._objects)} objects. Select one to describe it.")

    def _fill_objects(self) -> None:
        needle = self.object_filter.text().strip().lower()
        self.object_list.blockSignals(True)
        self.object_list.clear()
        for o in self._objects:
            if self.custom_only.isChecked() and not o.custom:
                continue
            if needle and needle not in o.name.lower() and needle not in o.label.lower():
                continue
            item = QListWidgetItem(o.name if o.name == o.label else f"{o.name}  ·  {o.label}")
            item.setData(Qt.ItemDataRole.UserRole, o.name)
            self.object_list.addItem(item)
        self.object_list.blockSignals(False)

    # -- describe --------------------------------------------------------------------
    def _on_pick(self, item: QListWidgetItem | None) -> None:
        if item is not None:
            self.describe(item.data(Qt.ItemDataRole.UserRole))

    def describe(self, sobject: str) -> None:
        try:
            spec = sf.describe_spec(sobject)
        except ValueError as exc:
            self._error(str(exc))
            return
        self.status.setStyleSheet("")
        self.status.setText(f"Describing {sobject}…")
        self.cancel()
        self._start(spec, self._on_describe, self._error)

    def _on_describe(self, resp: ResponseData) -> None:
        try:
            if resp.status_code != 200:
                raise ValueError(sf.api_error_message(resp.text(), resp.status_code))
            self._desc = metadata.parse_describe(resp.text())
        except ValueError as exc:
            self._error(str(exc))
            return
        d = self._desc
        self.title.setText(f"{d.label} ({d.name})" + (f" · prefix {d.key_prefix}" if d.key_prefix else ""))
        self.copy_select.setEnabled(bool(d.fields))
        self.export_button.setEnabled(bool(d.fields))
        self._fill_fields()
        self.children.setRowCount(len(d.children))
        for i, row in enumerate(d.children):
            for j, v in enumerate(row):
                self.children.setItem(i, j, QTableWidgetItem(v))
        self.children.resizeColumnsToContents()
        self.status.setText(f"{len(d.fields)} fields · {len(d.children)} child relationships · {resp.elapsed_ms:.0f} ms")

    def _visible_fields(self) -> list[metadata.FieldInfo]:
        if self._desc is None:
            return []
        needle = self.field_filter.text().strip().lower()
        return [f for f in self._desc.fields if not needle or needle in f.name.lower() or needle in f.label.lower()]

    def _fill_fields(self) -> None:
        rows = self._visible_fields()
        self.fields.setRowCount(len(rows))
        for i, f in enumerate(rows):
            vals = (f.name, f.label, f.type + (" (formula)" if f.formula else ""), str(f.length or ""),
                    "yes" if f.required else "", "yes" if f.custom else "", "yes" if f.updateable else "",
                    ", ".join(f.references))
            for j, v in enumerate(vals):
                self.fields.setItem(i, j, QTableWidgetItem(v))
        self.fields.resizeColumnsToContents()
        self.picklist.clear()

    def _show_picklist(self) -> None:
        rows = self.fields.selectionModel().selectedRows() if self.fields.selectionModel() else []
        if not rows:
            return
        name = self.fields.item(rows[0].row(), 0).text()
        f = next((x for x in self._visible_fields() if x.name == name), None)
        self.picklist.setPlainText("\n".join(f.picklist) if f and f.picklist else "")

    # -- output ----------------------------------------------------------------------
    def copy_select_statement(self) -> None:
        if self._desc:
            QGuiApplication.clipboard().setText(metadata.select_all(self._desc))
            self.status.setText("SELECT statement copied to the clipboard.")

    def export_csv(self) -> None:
        if not self._desc:
            return
        path, _ = QFileDialog.getSaveFileName(self, "Export fields", f"{self._desc.name}-fields.csv", "CSV (*.csv)")
        if path:
            self.write_csv(Path(path))

    def write_csv(self, path: Path) -> None:
        rows = [[f.name, f.label, f.type, str(f.length), str(f.required).lower(), str(f.custom).lower(),
                 str(f.updateable).lower(), ";".join(f.references), ";".join(f.picklist)] for f in self._visible_fields()]
        try:
            path.write_text(sf.to_csv(FIELD_COLUMNS + ["Picklist values"], rows), encoding="utf-8", newline="")
        except OSError as exc:
            QMessageBox.warning(self, "Export failed", str(exc))
