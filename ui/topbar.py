"""Top navigation bar: app name, active org, active environment, status."""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QComboBox, QHBoxLayout, QLabel, QWidget

from app.config import APP_NAME


class TopBar(QWidget):
    org_selected = Signal(int)
    environment_selected = Signal(object)  # int | None

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("TopBar")
        self.setFixedHeight(46)

        title = QLabel(APP_NAME)
        title.setObjectName("AppTitle")

        self.org_combo = QComboBox()
        self.org_combo.addItem("No org connected")
        self.org_combo.setMinimumWidth(200)
        self.env_combo = QComboBox()
        self.env_combo.addItem("No environment", None)
        self.env_combo.setMinimumWidth(170)

        self.status_dot = QLabel("●")
        self.status_dot.setObjectName("StatusDot")
        self.status_text = QLabel("Disconnected")

        self.org_combo.activated.connect(self._on_org_activated)
        self.env_combo.activated.connect(lambda i: self.environment_selected.emit(self.env_combo.itemData(i)))

        layout = QHBoxLayout(self)
        layout.setContentsMargins(14, 0, 14, 0)
        layout.setSpacing(8)
        layout.addWidget(title)
        layout.addStretch(1)
        layout.addWidget(self._caption("Org"))
        layout.addWidget(self.org_combo)
        layout.addSpacing(8)
        layout.addWidget(self._caption("Environment"))
        layout.addWidget(self.env_combo)
        layout.addSpacing(12)
        layout.addWidget(self.status_dot)
        layout.addWidget(self.status_text)

    @staticmethod
    def _caption(text: str) -> QLabel:
        label = QLabel(text)
        label.setObjectName("TopBarCaption")
        return label

    def set_connection_state(self, state: str, text: str) -> None:
        """state: 'disconnected' | 'connected' | 'error'."""
        self.status_dot.setProperty("state", state)
        style = self.status_dot.style()
        style.unpolish(self.status_dot)
        style.polish(self.status_dot)
        self.status_text.setText(text)

    def set_orgs(self, orgs: list[tuple[int, str]], active_id: int | None) -> None:
        """Populate the org selector; item data holds the org id."""
        self.org_combo.blockSignals(True)
        self.org_combo.clear()
        if not orgs:
            self.org_combo.addItem("No org connected", None)
        for org_id, name in orgs:
            self.org_combo.addItem(name, org_id)
        index = self.org_combo.findData(active_id) if active_id is not None else -1
        self.org_combo.setCurrentIndex(max(index, 0))
        self.org_combo.blockSignals(False)

    def _on_org_activated(self, index: int) -> None:
        org_id = self.org_combo.itemData(index)
        if org_id is not None:
            self.org_selected.emit(org_id)

    def set_environments(self, envs: list[tuple[int, str]], active_id: int | None) -> None:
        self.env_combo.blockSignals(True)
        self.env_combo.clear()
        self.env_combo.addItem("No environment", None)
        for env_id, name in envs:
            self.env_combo.addItem(name, env_id)
        index = self.env_combo.findData(active_id) if active_id is not None else 0
        self.env_combo.setCurrentIndex(max(index, 0))
        self.env_combo.blockSignals(False)
