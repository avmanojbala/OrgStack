"""Persistent connection bar: brand, org (with type badge), status, environment, API version, details.

Secondary information (API usage, instance URL, user) lives in the Details popover. Tokens and
secrets are never shown here."""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QComboBox, QFormLayout, QFrame, QHBoxLayout, QLabel, QToolButton, QVBoxLayout, QWidget

ADD_ORG = "__add_org__"
MANAGE_ORGS = "__manage_orgs__"

from app.config import APP_NAME
from ui.top_search import TopSearch



class TopBar(QWidget):
    org_selected = Signal(int)
    environment_selected = Signal(object)  # int | None
    add_org_requested = Signal()
    manage_orgs_requested = Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("TopBar")
        self.setProperty("prod", False)
        self._last_org_index = 0

        title = QLabel(APP_NAME)
        title.setObjectName("AppTitle")

        self.org_combo = QComboBox()
        self.org_combo.addItem("No org connected")
        self.org_combo.setMinimumWidth(200)
        self.env_combo = QComboBox()
        self.env_combo.addItem("No environment", None)
        self.env_combo.setMinimumWidth(170)

        self.org_badge = QLabel("")
        self.org_badge.setObjectName("OrgBadge")
        self.org_badge.setVisible(False)
        self.org_badge.setFixedHeight(18)

        self.status_dot = QLabel("●")
        self.status_dot.setObjectName("StatusDot")
        self.status_text = QLabel("Disconnected")

        self.org_combo.activated.connect(self._on_org_activated)
        self.env_combo.activated.connect(lambda i: self.environment_selected.emit(self.env_combo.itemData(i)))

        self.setFixedHeight(68)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # Bar 1: app title
        self.title_bar = self._row("TitleBar", 28)
        tl = QHBoxLayout(self.title_bar)
        tl.setContentsMargins(14, 0, 14, 0)
        tl.addWidget(title)
        tl.addStretch(1)

        # Bar 2: command palette / search
        self.search_bar = self._row("SearchBar", 40)
        sl = QHBoxLayout(self.search_bar)
        sl.setContentsMargins(14, 0, 14, 0)
        sl.addStretch(1)
        self.search = TopSearch()
        sl.addWidget(self.search, 4)
        sl.addStretch(1)

        # Bottom bar: org, status, environment, API version, details
        self.control_bar = self._row("ControlBar", 44)
        self.control_bar.setProperty("prod", False)
        layout = QHBoxLayout(self.control_bar)
        layout.setContentsMargins(14, 0, 14, 0)
        layout.setSpacing(8)
        layout.addWidget(self._caption("Org"))
        layout.addWidget(self.org_combo)
        layout.addWidget(self.org_badge)
        layout.addSpacing(8)
        layout.addWidget(self.status_dot)
        layout.addWidget(self.status_text)
        layout.addSpacing(8)
        layout.addWidget(self._caption("Environment"))
        layout.addWidget(self.env_combo)
        layout.addStretch(1)
        # API version widgets are supplied by the main window.
        self.extras = QHBoxLayout()
        self.extras.setSpacing(8)
        layout.addLayout(self.extras)
        self.details_button = QToolButton()
        self.details_button.setText("Details ▾")
        self.details_button.setToolTip("Connection details and API usage")
        self.details_button.clicked.connect(self.show_details)
        layout.addWidget(self.details_button)
        outer.addWidget(self.title_bar)
        outer.addWidget(self.search_bar)
        # control_bar is placed at the bottom of the window by MainWindow.
        self._build_details_popup()

    # -- connection details popover (never holds tokens or secrets) ----------------
    def _build_details_popup(self) -> None:
        self.details_popup = QFrame(self, Qt.WindowType.Popup)
        self.details_popup.setObjectName("DetailsPopup")
        form = QFormLayout(self.details_popup)
        form.setContentsMargins(14, 12, 14, 12)
        form.setHorizontalSpacing(14)
        self.detail_values: dict[str, QLabel] = {}
        for key in ("Org", "Type", "Status", "Username", "Instance", "API usage"):
            value = QLabel("—")
            value.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            self.detail_values[key] = value
            form.addRow(self._caption(key), value)

    def set_details(self, **fields: str) -> None:
        for key, value in fields.items():
            label = self.detail_values.get(key.replace("_", " "))
            if label is not None:
                label.setText(value or "—")

    def set_usage(self, text: str, style: str = "") -> None:
        self.detail_values["API usage"].setText(text)
        self.detail_values["API usage"].setStyleSheet(style)

    def show_details(self) -> None:
        self.details_popup.adjustSize()
        pos = self.details_button.mapToGlobal(self.details_button.rect().topRight())
        self.details_popup.move(pos.x() - self.details_popup.width(), pos.y() - self.details_popup.height() - 4)
        self.details_popup.show()

    @staticmethod
    def _row(name: str, height: int) -> QWidget:
        row = QWidget()
        row.setObjectName(name)
        row.setFixedHeight(height)
        row.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        return row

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
        self.org_combo.insertSeparator(self.org_combo.count())
        self.org_combo.addItem("Add org…", ADD_ORG)
        self.org_combo.addItem("Manage orgs…", MANAGE_ORGS)
        index = self.org_combo.findData(active_id) if active_id is not None else -1
        self.org_combo.setCurrentIndex(max(index, 0))
        self._last_org_index = self.org_combo.currentIndex()
        self.org_combo.blockSignals(False)

    def _on_org_activated(self, index: int) -> None:
        data = self.org_combo.itemData(index)
        if data == ADD_ORG or data == MANAGE_ORGS:
            self.org_combo.setCurrentIndex(self._last_org_index)  # the entry is an action, not a selection
            (self.add_org_requested if data == ADD_ORG else self.manage_orgs_requested).emit()
        elif data is not None:
            self._last_org_index = index
            self.org_selected.emit(data)

    def show_org_picker(self) -> None:
        self.org_combo.setFocus()
        self.org_combo.showPopup()

    def set_org_type(self, org_type: str | None) -> None:
        """Tint the bar for production orgs so the target of every request is unmistakable."""
        prod = org_type == "Production"
        self.setProperty("prod", prod)
        self.org_badge.setText(f"{org_type}".upper() if org_type else "")
        self.org_badge.setProperty("orgType", org_type or "")
        self.org_badge.setVisible(bool(org_type))
        self.control_bar.setProperty("prod", prod)
        for w in (self, self.control_bar, self.org_badge):
            w.style().unpolish(w)
            w.style().polish(w)

    def set_environments(self, envs: list[tuple[int, str]], active_id: int | None) -> None:
        self.env_combo.blockSignals(True)
        self.env_combo.clear()
        self.env_combo.addItem("No environment", None)
        for env_id, name in envs:
            self.env_combo.addItem(name, env_id)
        index = self.env_combo.findData(active_id) if active_id is not None else 0
        self.env_combo.setCurrentIndex(max(index, 0))
        self.env_combo.blockSignals(False)
