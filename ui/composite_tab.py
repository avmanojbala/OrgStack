"""Composite API tab: Composite, Batch, sObject Tree and sObject Collections."""

from __future__ import annotations

import json

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QComboBox, QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPlainTextEdit, QPushButton, QSplitter,
    QTableWidget, QTableWidgetItem, QTabWidget, QVBoxLayout,
)

from services import composite
from services.request_service import ResponseData
from ui.response_viewer import ResponseViewer
from ui.tool_tabs import ToolTab, _mono
from app.themes import fg


class CompositeTab(ToolTab):
    def __init__(self, controller, parent=None) -> None:
        super().__init__(controller, parent)
        self.mode_combo = QComboBox()
        self.mode_combo.addItems(list(composite.MODES))
        self.sobject_input = QLineEdit()
        self.sobject_input.setPlaceholderText("sObject for tree, e.g. Account")
        self.template_button = QPushButton("Insert Template")
        self.send_button = QPushButton("Send")
        self.send_button.setObjectName("SendButton")
        self.request_button = QPushButton("Open as Request")
        bar = QHBoxLayout()
        for w in (self.mode_combo, self.sobject_input, self.template_button):
            bar.addWidget(w)
        bar.addStretch(1)
        bar.addWidget(self.send_button)
        bar.addWidget(self.request_button)

        self.editor = QPlainTextEdit()
        _mono(self.editor)
        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["Reference / #", "Status", "Result"])
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.raw = ResponseViewer()
        self.results = QTabWidget()
        self.results.addTab(self.table, "Sub-responses")
        self.results.addTab(self.raw, "Raw")
        split = QSplitter(Qt.Orientation.Vertical)
        split.addWidget(self.editor)
        split.addWidget(self.results)
        split.setChildrenCollapsible(False)

        self.status = QLabel("Up to 25 sub-requests per call. Use @{referenceId.field} to chain results.")
        self.status.setObjectName("PanelHint")
        self.status.setWordWrap(True)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 12, 12, 8)
        lay.addLayout(bar)
        lay.addWidget(split, 1)
        lay.addWidget(self.status)

        self.template_button.clicked.connect(self._insert_template)
        self.send_button.clicked.connect(self._on_button)
        self.request_button.clicked.connect(self._open_request)
        self.mode_combo.currentTextChanged.connect(self._mode_changed)
        self._mode_changed(self.mode_combo.currentText())
        self._insert_template()

    def tab_title(self) -> str:
        return f"Composite: {self.mode_combo.currentText()}"

    def _mode_changed(self, mode: str) -> None:
        self.sobject_input.setVisible("{sobject}" in composite.MODES[mode][1])
        self.title_changed.emit(self.tab_title())

    def _insert_template(self) -> None:
        self.editor.setPlainText(composite.TEMPLATES[self.mode_combo.currentText()])

    def spec(self):
        return composite.composite_spec(self.mode_combo.currentText(), self.editor.toPlainText(),
                                        self.sobject_input.text().strip())

    def _confirm(self, text: str) -> bool:
        return QMessageBox.question(self, "Confirm", text) == QMessageBox.StandardButton.Yes

    def _has_delete(self) -> bool:
        try:
            data = json.loads(self.editor.toPlainText())
        except ValueError:
            return False
        subs = (data.get("compositeRequest") or data.get("batchRequests") or []) if isinstance(data, dict) else []
        return any(isinstance(s, dict) and str(s.get("method", "")).upper() == "DELETE" for s in subs)

    def _on_button(self) -> None:
        self.cancel() if self._controller.is_running(self) else self.run()

    def run(self) -> None:
        if self._controller.is_running(self):
            return
        try:
            spec = self.spec()
        except ValueError as exc:
            self._on_error(str(exc))
            return
        if self._has_delete() and not self._confirm("This request contains DELETE sub-requests. Send it?"):
            return
        self.status.setText("Sending…")
        if self._controller.run_spec(self, spec, self._on_response, self._on_error):
            self.send_button.setText("Cancel")

    def _on_response(self, resp: ResponseData) -> None:
        self.send_button.setText("Send")
        self.raw.show_response(resp)
        rows = composite.summarize(resp.text(), resp.status_code)
        self.table.setRowCount(len(rows))
        for i, r in enumerate(rows):
            for j, v in enumerate((r.ref, r.status, r.summary)):
                it = QTableWidgetItem(v)
                if j == 1:
                    it.setForeground(QColor(fg("#4caf50" if r.ok or r.status == "ok" else "#ef5350")))
                self.table.setItem(i, j, it)
        self.table.resizeColumnToContents(0)
        bad = sum(1 for r in rows if not (r.ok or r.status == "ok"))
        self.status.setText(f"HTTP {resp.status_code} · {len(rows)} sub-response(s), {bad} failed · {resp.elapsed_ms:.0f} ms")

    def _on_error(self, message: str) -> None:
        self.send_button.setText("Send")
        self.status.setText(message)

    def _open_request(self) -> None:
        try:
            self.open_as_request.emit(self.spec(), self.tab_title())
        except ValueError as exc:
            self.status.setText(str(exc))
