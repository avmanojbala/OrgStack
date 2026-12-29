"""Read-only Apex / Flow source viewer backed by Tooling API queries."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QComboBox, QFileDialog, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMessageBox,
    QPlainTextEdit, QPushButton, QSplitter, QVBoxLayout, QWidget,
)

from services import devtools
from services import salesforce_api as sf
from services.request_service import ResponseData
from ui.tool_tabs import ToolTab, _mono
from app.themes import fg


class CodeTab(ToolTab):
    def __init__(self, controller, parent=None) -> None:
        super().__init__(controller, parent)
        self._rows: list[dict[str, str]] = []
        self._source: devtools.Source | None = None
        self.kind = QComboBox()
        self.kind.addItems(devtools.KINDS)
        self.name_filter = QLineEdit()
        self.name_filter.setPlaceholderText("Name contains…")
        self.list_button = QPushButton("List")
        self.list_button.setObjectName("SendButton")
        self.items = QListWidget()
        self.viewer = QPlainTextEdit()
        self.viewer.setReadOnly(True)
        self.viewer.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.viewer.setPlaceholderText("Select a component to view its source (read-only).")
        _mono(self.viewer)
        self.copy_button = QPushButton("Copy")
        self.save_button = QPushButton("Save…")
        self.copy_button.setEnabled(False)
        self.save_button.setEnabled(False)
        self.status = QLabel("Choose a type and press List.")
        self.status.setObjectName("PanelHint")
        self.status.setWordWrap(True)

        left = QWidget()
        ll = QVBoxLayout(left)
        ll.setContentsMargins(0, 0, 0, 0)
        ll.addWidget(self.kind)
        row = QHBoxLayout()
        row.addWidget(self.name_filter, 1)
        row.addWidget(self.list_button)
        ll.addLayout(row)
        ll.addWidget(self.items, 1)
        right = QWidget()
        rl = QVBoxLayout(right)
        rl.setContentsMargins(0, 0, 0, 0)
        brow = QHBoxLayout()
        brow.addStretch(1)
        brow.addWidget(self.copy_button)
        brow.addWidget(self.save_button)
        rl.addLayout(brow)
        rl.addWidget(self.viewer, 1)
        split = QSplitter(Qt.Orientation.Horizontal)
        split.addWidget(left)
        split.addWidget(right)
        split.setSizes([300, 800])
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 8)
        layout.addWidget(split, 1)
        layout.addWidget(self.status)

        self.list_button.clicked.connect(self.run)
        self.name_filter.returnPressed.connect(self.run)
        self.kind.currentIndexChanged.connect(self._clear)
        self.items.currentRowChanged.connect(self._pick)
        self.copy_button.clicked.connect(self._copy)
        self.save_button.clicked.connect(self._save)

    def tab_title(self) -> str:
        return "Apex & Flow Viewer"

    def _error(self, message: str) -> None:
        self.status.setStyleSheet(f"color: {fg('#ff6b6b')};")
        self.status.setText(message)

    def _clear(self) -> None:
        self._rows = []
        self.items.clear()

    def run(self) -> None:
        try:
            spec = devtools.list_spec(self.kind.currentText(), self.name_filter.text())
        except ValueError as exc:
            self._error(str(exc))
            return
        self.status.setStyleSheet("")
        self.status.setText("Listing…")
        self.cancel()
        self._start(spec, self._on_list, self._error)

    def _on_list(self, resp: ResponseData) -> None:
        try:
            if resp.status_code != 200:
                raise ValueError(sf.api_error_message(resp.text(), resp.status_code))
            res = sf.parse_query(resp.text())
        except ValueError as exc:
            self._error(str(exc))
            return
        self._rows = [dict(zip(res.columns, r)) for r in res.rows]
        self.items.blockSignals(True)
        self.items.clear()
        for r in self._rows:
            self.items.addItem(QListWidgetItem(r.get("Name") or r.get("DeveloperName") or r.get("Id", "")))
        self.items.blockSignals(False)
        self.status.setText(f"{len(self._rows)} {self.kind.currentText().lower()}(s)"
                            + ("" if res.done else " (first page only — narrow the filter)"))

    def _pick(self, row: int) -> None:
        if not 0 <= row < len(self._rows):
            return
        kind, r = self.kind.currentText(), self._rows[row]
        rid = devtools.flow_version_id(r) if kind == "Flow" else r.get("Id", "")
        try:
            spec = devtools.source_spec(kind, rid)
        except ValueError as exc:
            self._error("This flow has no version to display." if kind == "Flow" else str(exc))
            return
        self.status.setStyleSheet("")
        self.status.setText("Loading source…")
        self._start(spec, self._on_source, self._error)

    def _on_source(self, resp: ResponseData) -> None:
        try:
            if resp.status_code != 200:
                raise ValueError(sf.api_error_message(resp.text(), resp.status_code))
            self._source = devtools.parse_source(self.kind.currentText(), resp.text())
        except ValueError as exc:
            self._error(str(exc))
            return
        self.viewer.setPlainText(self._source.text)
        self.copy_button.setEnabled(True)
        self.save_button.setEnabled(True)
        self.status.setText(f"{self._source.name} · {len(self._source.text.splitlines())} lines · {resp.elapsed_ms:.0f} ms")

    def _copy(self) -> None:
        if self._source:
            QGuiApplication.clipboard().setText(self._source.text)

    def _save(self) -> None:
        if not self._source:
            return
        ext = "json" if self._source.language == "json" else "cls"
        path, _ = QFileDialog.getSaveFileName(self, "Save source", f"{self._source.name}.{ext}")
        if path:
            self.write_source(Path(path))

    def write_source(self, path: Path) -> None:
        try:
            path.write_text(self._source.text, encoding="utf-8")
        except OSError as exc:
            QMessageBox.warning(self, "Save failed", str(exc))
