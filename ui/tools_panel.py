"""Sidebar 'SF Tools' panel: launch the SOQL Editor, REST Explorer and Apex REST Explorer tabs."""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QLabel, QLineEdit, QPushButton, QScrollArea, QVBoxLayout, QWidget


TOOLS = (
    ("soql", "SOQL Editor"),
    ("rest", "REST API Explorer"),
    ("apex", "Apex REST Explorer"),
    ("composite", "Composite / Batch / Tree"),
    ("bulk", "Bulk API 2.0"),
    ("tooling", "Tooling API"),
    ("anonymous", "Anonymous Apex"),
    ("events", "Platform Events"),
    ("compare", "Org Comparison"),
    ("limits", "Org Limits"),
    ("metadata", "Metadata Explorer"),
    ("mdapi", "Metadata API"),
    ("jobs", "Async Jobs"),
    ("code", "Apex & Flow Viewer"),
)


# Display grouping; every key in TOOLS appears exactly once.
GROUPS = (
    ("Query & Data", ("soql", "bulk", "composite")),
    ("APIs", ("rest", "apex", "tooling", "mdapi")),
    ("Code & Debug", ("anonymous", "code", "jobs")),
    ("Org", ("limits", "metadata", "compare", "events")),
)


class ToolsPanel(QWidget):
    tool_requested = Signal(str)  # one of the keys in TOOLS

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        title = QLabel("Salesforce Tools")
        title.setObjectName("PanelTitle")
        self.search = QLineEdit()
        self.search.setPlaceholderText("Filter tools…")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._filter)
        self.search.returnPressed.connect(self._open_first_visible)

        labels = dict(TOOLS)
        body = QWidget()
        body_layout = QVBoxLayout(body)
        body_layout.setContentsMargins(0, 0, 0, 0)
        body_layout.setSpacing(2)
        self.buttons: dict[str, QPushButton] = {}
        self._group_headers: list[tuple[QLabel, list[str]]] = []
        for group, keys in GROUPS:
            header = QLabel(group.upper())
            header.setObjectName("GroupHeader")
            body_layout.addWidget(header)
            for key in keys:
                b = QPushButton(labels[key])
                b.setObjectName("ToolItem")
                b.setFlat(True)
                b.clicked.connect(lambda _=False, k=key: self.tool_requested.emit(k))
                body_layout.addWidget(b)
                self.buttons[key] = b
            self._group_headers.append((header, list(keys)))
        body_layout.addStretch(1)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.setWidget(body)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 14, 8, 8)
        layout.setSpacing(8)
        layout.addWidget(title)
        layout.addWidget(self.search)
        layout.addWidget(scroll, 1)

    def _filter(self, text: str) -> None:
        needle = text.strip().lower()
        for header, keys in self._group_headers:
            shown = 0
            for key in keys:
                match = not needle or needle in self.buttons[key].text().lower() or needle in key
                self.buttons[key].setVisible(match)
                shown += match
            header.setVisible(bool(shown))

    def _open_first_visible(self) -> None:
        for _, keys in self._group_headers:
            for key in keys:
                if not self.buttons[key].isHidden():
                    self.tool_requested.emit(key)
                    return
