"""Async job monitor: Apex jobs (AsyncApexJob) and Bulk API 2.0 ingest jobs, with optional polling."""

from __future__ import annotations

from PySide6.QtCore import QTimer
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QHBoxLayout, QLabel, QLineEdit, QPushButton, QTabWidget, QTableWidget,
    QTableWidgetItem, QVBoxLayout,
)

from services import devtools
from services import salesforce_api as sf
from services.request_service import ResponseData
from ui.tool_tabs import ToolTab
from app.themes import fg

POLL_MS = 15_000


def _table(cols: list[str]) -> QTableWidget:
    t = QTableWidget(0, len(cols))
    t.setHorizontalHeaderLabels(cols)
    t.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    t.setAlternatingRowColors(True)
    t.horizontalHeader().setStretchLastSection(True)
    return t


class JobsTab(ToolTab):
    def __init__(self, controller, parent=None) -> None:
        super().__init__(controller, parent)
        self.refresh_button = QPushButton("Refresh")
        self.refresh_button.setObjectName("SendButton")
        self.auto = QCheckBox(f"Auto-refresh ({POLL_MS // 1000}s)")
        self.filter = QLineEdit()
        self.filter.setPlaceholderText("Filter by status, class, object…")
        self.filter.setClearButtonEnabled(True)
        self.apex = _table(devtools.ASYNC_COLUMNS)
        self.bulk = _table(devtools.BULK_COLUMNS)
        self._apex_rows: list[list[str]] = []
        self._bulk_rows: list[list[str]] = []
        self.tabs = QTabWidget()
        self.tabs.addTab(self.apex, "Apex jobs")
        self.tabs.addTab(self.bulk, "Bulk API 2.0 jobs")
        self.status = QLabel("Press Refresh to load async jobs for the active org.")
        self.status.setObjectName("PanelHint")
        self.status.setWordWrap(True)
        bar = QHBoxLayout()
        bar.addWidget(self.refresh_button)
        bar.addWidget(self.auto)
        bar.addWidget(self.filter, 1)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 8)
        layout.addLayout(bar)
        layout.addWidget(self.tabs, 1)
        layout.addWidget(self.status)
        self._timer = QTimer(self)
        self._timer.setInterval(POLL_MS)
        self._timer.timeout.connect(self.run)
        self.refresh_button.clicked.connect(self.run)
        self.auto.toggled.connect(lambda on: self._timer.start() if on else self._timer.stop())
        self.filter.textChanged.connect(self._fill)
        self._errors: dict[str, str] = {}
        self._pending = 0

    def tab_title(self) -> str:
        return "Async Jobs"

    def cancel(self) -> None:
        for key in ("apex", "bulk"):
            self._controller.cancel_owner((self, key))

    def run(self) -> None:
        if self._pending:
            return
        self._errors.clear()
        self.status.setStyleSheet("")
        for key, spec, ok in (("apex", devtools.async_apex_spec(), self._on_apex),
                              ("bulk", devtools.bulk_jobs_spec(), self._on_bulk)):
            self._pending += 1
            self._controller.run_spec((self, key), spec, lambda r, ok=ok: self._finish(ok, r),
                                      lambda m, key=key: self._fail(key, m))

    def _finish(self, handler, resp: ResponseData) -> None:
        handler(resp)
        self._settled()

    def _fail(self, key: str, message: str) -> None:
        self._errors[key] = message
        self._settled()

    def _settled(self) -> None:
        self._pending -= 1
        if self._pending > 0:
            return
        active = sum(1 for r in self._apex_rows if r[2] in devtools.ACTIVE_STATES)
        active += sum(1 for r in self._bulk_rows if devtools.is_active(r[3]))
        text = f"{len(self._apex_rows)} Apex jobs · {len(self._bulk_rows)} bulk jobs · {active} active"
        if self._errors:
            text += " · " + " | ".join(f"{k}: {v}" for k, v in self._errors.items())
            self.status.setStyleSheet(f"color: {fg('#ff6b6b')};")
        self.status.setText(text)

    def _on_apex(self, resp: ResponseData) -> None:
        try:
            if resp.status_code != 200:
                raise ValueError(sf.api_error_message(resp.text(), resp.status_code))
            res = sf.parse_query(resp.text())
        except ValueError as exc:
            self._errors["apex"] = str(exc)
            return
        idx = {c: i for i, c in enumerate(res.columns)}
        self._apex_rows = [[r[idx[c]] if c in idx else "" for c in devtools.ASYNC_COLUMNS] for r in res.rows]
        self._fill()

    def _on_bulk(self, resp: ResponseData) -> None:
        try:
            if resp.status_code != 200:
                raise ValueError(sf.api_error_message(resp.text(), resp.status_code))
            self._bulk_rows = devtools.parse_bulk_jobs(resp.text())
        except ValueError as exc:
            self._errors["bulk"] = str(exc)
            return
        self._fill()

    def _fill(self) -> None:
        needle = self.filter.text().strip().lower()
        for table, rows, state_col in ((self.apex, self._apex_rows, 2), (self.bulk, self._bulk_rows, 3)):
            shown = [r for r in rows if not needle or needle in " ".join(r).lower()]
            table.setRowCount(len(shown))
            for i, r in enumerate(shown):
                state = r[state_col]
                color = ("#ff6b6b" if state in ("Failed", "Aborted") else
                         "#e5a50a" if devtools.is_active(state) else None)
                for j, v in enumerate(r):
                    item = QTableWidgetItem(v)
                    if color:
                        item.setForeground(QColor(fg(color)))
                    table.setItem(i, j, item)
            table.resizeColumnsToContents()
