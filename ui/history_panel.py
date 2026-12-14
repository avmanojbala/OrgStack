"""History sidebar panel."""

from __future__ import annotations

from datetime import datetime

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from services.history_service import HistoryEntry, HistoryService

_ID = Qt.ItemDataRole.UserRole


class HistoryPanel(QWidget):
    open_requested = Signal(int)  # history entry id

    def __init__(self, service: HistoryService, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._service = service
        title = QLabel("History")
        title.setObjectName("PanelTitle")
        self.search = QLineEdit()
        self.search.setPlaceholderText("Filter by URL or method…")
        self.search.setClearButtonEnabled(True)
        self.list = QListWidget()
        self.list.setObjectName("HistoryList")
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        self.hint = QLabel("Double-click an entry to reopen it. Responses and secrets are not stored.")
        self.hint.setObjectName("PanelHint")
        self.hint.setWordWrap(True)
        self.clear_btn = QPushButton("Clear History")
        row = QHBoxLayout()
        row.addWidget(self.clear_btn)
        row.addStretch(1)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(10)
        layout.addWidget(title)
        layout.addWidget(self.search)
        layout.addWidget(self.list, 1)
        layout.addWidget(self.hint)
        layout.addLayout(row)

        self.search.textChanged.connect(lambda _: self.refresh())
        self.list.itemDoubleClicked.connect(lambda it: self.open_requested.emit(it.data(_ID)))
        self.clear_btn.clicked.connect(self._clear)
        service.changed.connect(self.refresh)
        self.refresh()

    @staticmethod
    def _label(e: HistoryEntry) -> str:
        path = e.url.split("://", 1)[-1]
        result = str(e.status) if e.status is not None else "failed"
        extra = f" · {e.elapsed_ms:.0f} ms" if e.elapsed_ms is not None else ""
        try:
            when = datetime.fromisoformat(e.ts).astimezone().strftime("%b %d %H:%M")
        except ValueError:
            when = ""
        return f"{e.method} {path}\n{result}{extra} · {when}"

    def refresh(self) -> None:
        self.list.clear()
        for e in self._service.list(self.search.text()):
            item = QListWidgetItem(self._label(e))
            item.setData(_ID, e.id)
            item.setToolTip(f"{e.method} {e.url}\nOrg: {e.org_name or '—'}" + (f"\n{e.error}" if e.error else ""))
            self.list.addItem(item)

    def _clear(self) -> None:
        if self.list.count() == 0:
            return
        if QMessageBox.question(self, "Clear history", "Delete all history entries?") == QMessageBox.StandardButton.Yes:
            self._service.clear()
