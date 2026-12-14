"""Left sidebar: icon-less nav rail + swappable section panel."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QButtonGroup,
    QHBoxLayout,
    QLabel,
    QStackedWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from app.config import SIDEBAR_SECTIONS

_HINTS = {
    "collections": "Saved requests and folders will appear here.\n(Phase 6)",
    "history": "Executed requests will be listed here.\n(Phase 6)",
    "connections": "Salesforce orgs and their connection status.\n(Phases 2–3)",
    "environments": "Variable sets such as Development, UAT and Production.\n(Phase 6)",
    "tools": "REST API Explorer, SOQL Editor and Apex REST Explorer.\n(Phase 7)",
    "settings": "Application settings such as API version and theme.",
}


class SectionPanel(QWidget):
    """Placeholder panel for one sidebar section. Replaced per phase."""

    def __init__(self, title: str, hint: str, parent=None) -> None:
        super().__init__(parent)
        heading = QLabel(title)
        heading.setObjectName("PanelTitle")
        body = QLabel(hint)
        body.setObjectName("PanelHint")
        body.setWordWrap(True)
        body.setAlignment(Qt.AlignmentFlag.AlignTop)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(10)
        layout.addWidget(heading)
        layout.addWidget(body, 1)


class Sidebar(QWidget):
    """Emits ``section_changed(key)``. Panels can be swapped via ``set_panel``."""

    section_changed = Signal(str)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._keys: list[str] = []
        self._buttons: dict[str, QToolButton] = {}
        self._group = QButtonGroup(self)
        self._group.setExclusive(True)

        rail = QWidget()
        rail.setObjectName("SidebarRail")
        rail_layout = QVBoxLayout(rail)
        rail_layout.setContentsMargins(0, 6, 0, 6)
        rail_layout.setSpacing(0)

        self._stack = QStackedWidget()
        self._stack.setObjectName("SidebarPanel")

        for key, label in SIDEBAR_SECTIONS:
            button = QToolButton()
            button.setText(label)
            button.setCheckable(True)
            button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
            rail_layout.addWidget(button)
            self._group.addButton(button)
            self._buttons[key] = button
            self._keys.append(key)
            self._stack.addWidget(SectionPanel(label, _HINTS.get(key, "")))
            button.clicked.connect(lambda _=False, k=key: self.select(k))
        rail_layout.addStretch(1)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(rail)
        layout.addWidget(self._stack, 1)

        self.select(self._keys[0])

    def select(self, key: str) -> None:
        index = self._keys.index(key)
        self._buttons[key].setChecked(True)
        self._stack.setCurrentIndex(index)
        self.section_changed.emit(key)

    def set_panel(self, key: str, widget: QWidget) -> None:
        """Replace a placeholder with the real panel for ``key``."""
        index = self._keys.index(key)
        old = self._stack.widget(index)
        self._stack.removeWidget(old)
        old.deleteLater()
        self._stack.insertWidget(index, widget)
        if self._stack.currentIndex() != index and self._buttons[key].isChecked():
            self._stack.setCurrentIndex(index)
