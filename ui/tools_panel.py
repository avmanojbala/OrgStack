"""Sidebar 'SF Tools' panel: launch the SOQL Editor, REST Explorer and Apex REST Explorer tabs."""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QLabel, QPushButton, QVBoxLayout, QWidget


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
    ("jobs", "Async Jobs"),
    ("code", "Apex & Flow Viewer"),
)


class ToolsPanel(QWidget):
    tool_requested = Signal(str)  # one of the keys in TOOLS

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        title = QLabel("Salesforce Tools")
        title.setObjectName("PanelTitle")
        hint = QLabel("Each tool opens in a tab and uses the active org. Ctrl/Cmd+Enter runs the current tab.")
        hint.setObjectName("PanelHint")
        hint.setWordWrap(True)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(10)
        layout.addWidget(title)
        layout.addWidget(hint)
        self.buttons: dict[str, QPushButton] = {}
        for key, label in TOOLS:
            b = QPushButton(label)
            b.clicked.connect(lambda _=False, k=key: self.tool_requested.emit(k))
            layout.addWidget(b)
            self.buttons[key] = b
        layout.addStretch(1)
