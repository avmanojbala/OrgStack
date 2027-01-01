"""Left sidebar: icon activity bar + swappable section panel."""

from __future__ import annotations

from PySide6.QtCore import QSize, Qt, Signal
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
from app.themes import on_theme_change
from ui.icons import activity_icon, has_icon

_HINTS = {
    "settings": "Application settings such as API version and theme will appear here.",
}


# Tiny captions under the rail icons (full names stay in the tooltips).
_SHORT = {"environments": "Environ.", "connections": "Orgs", "tools": "Tools", "chat": "Chat"}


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
        self._badges: dict[str, QLabel] = {}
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
            button.setCheckable(True)
            button.setToolTip(label)
            button.setAccessibleName(label)
            if has_icon(key):
                button.setIcon(activity_icon(key))
                button.setIconSize(QSize(22, 22))
                button.setText(_SHORT.get(key, label))
                button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
            else:
                button.setText(label)
            rail_layout.addWidget(button)
            self._group.addButton(button)
            self._buttons[key] = button
            self._keys.append(key)
            self._stack.addWidget(SectionPanel(label, _HINTS.get(key, "Loading…")))
            button.clicked.connect(lambda _=False, k=key: self.select(k))
        rail_layout.addStretch(1)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(rail)
        layout.addWidget(self._stack, 1)

        self.select(self._keys[0])
        on_theme_change(self._refresh_icons)

    def _refresh_icons(self) -> None:
        """Re-draw the rail icons after a Light/Dark or theme change."""
        for key, button in self._buttons.items():
            if has_icon(key):
                button.setIcon(activity_icon(key))

    def set_badge(self, key: str, count: int) -> None:
        """Small count bubble on a rail button; 0 hides it."""
        badge = self._badges.get(key)
        if badge is None:
            badge = QLabel(self._buttons[key])
            badge.setObjectName("RailBadge")
            badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
            badge.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            badge.move(38, 4)
            self._badges[key] = badge
        badge.setText("99+" if count > 99 else str(count))
        badge.adjustSize()
        badge.setVisible(count > 0)
        self._buttons[key].setToolTip(f"{dict(SIDEBAR_SECTIONS)[key]} ({count})" if count else dict(SIDEBAR_SECTIONS)[key])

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
