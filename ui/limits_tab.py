"""Org Limits explorer (GET /limits) with optional auto-refresh."""

from __future__ import annotations

from PySide6.QtCore import QTimer
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QHBoxLayout, QLabel, QLineEdit, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout,
)

from services import limits
from services.request_service import ResponseData
from ui.tool_tabs import ToolTab
from app.themes import fg

REFRESH_MS = 30_000
COLORS = {"warning": "#e5a50a", "critical": "#ff6b6b"}


class LimitsTab(ToolTab):
    def __init__(self, controller, parent=None) -> None:
        super().__init__(controller, parent)
        self._limits: list[limits.Limit] = []
        self.refresh_button = QPushButton("Refresh")
        self.refresh_button.setObjectName("SendButton")
        self.auto = QCheckBox(f"Auto-refresh ({REFRESH_MS // 1000}s)")
        self.filter = QLineEdit()
        self.filter.setPlaceholderText("Filter limits…")
        self.filter.setClearButtonEnabled(True)
        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["Limit", "Used", "Remaining", "Max", "Used %"])
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.status = QLabel("Press Refresh to load the active org's limits.")
        self.status.setObjectName("PanelHint")
        self.status.setWordWrap(True)
        bar = QHBoxLayout()
        bar.addWidget(self.refresh_button)
        bar.addWidget(self.auto)
        bar.addWidget(self.filter, 1)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 8)
        layout.addLayout(bar)
        layout.addWidget(self.table, 1)
        layout.addWidget(self.status)
        self._timer = QTimer(self)
        self._timer.setInterval(REFRESH_MS)
        self._timer.timeout.connect(self.run)
        self.refresh_button.clicked.connect(self.run)
        self.auto.toggled.connect(lambda on: self._timer.start() if on else self._timer.stop())
        self.filter.textChanged.connect(self._fill)

    def tab_title(self) -> str:
        return "Org Limits"

    def run(self) -> None:
        if self._controller.is_running(self):
            return
        self.status.setStyleSheet("")
        self._start(limits.limits_spec(), self._on_response, self._error)

    def _error(self, message: str) -> None:
        self.status.setStyleSheet(f"color: {fg('#ff6b6b')};")
        self.status.setText(message)

    def _on_response(self, resp: ResponseData) -> None:
        if resp.status_code != 200:
            from services import salesforce_api as sf
            self._error(sf.api_error_message(resp.text(), resp.status_code))
            return
        try:
            self._limits = limits.parse_limits(resp.text())
        except ValueError as exc:
            self._error(str(exc))
            return
        self._fill()
        hot = sum(1 for x in self._limits if x.level != "ok")
        self.status.setText(f"{len(self._limits)} limits · {hot} at or above 80% · {resp.elapsed_ms:.0f} ms")

    def _fill(self) -> None:
        needle = self.filter.text().strip().lower()
        rows = [x for x in self._limits if needle in x.name.lower()]
        self.table.setRowCount(len(rows))
        for i, x in enumerate(rows):
            for j, v in enumerate((x.name, f"{x.used:,}", f"{x.remaining:,}", f"{x.maximum:,}", f"{x.percent:.1f}%")):
                item = QTableWidgetItem(v)
                if x.level in COLORS:
                    item.setForeground(QColor(fg(COLORS[x.level])))
                self.table.setItem(i, j, item)
        self.table.resizeColumnsToContents()
