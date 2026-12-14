"""One request workspace tab: URL bar + config tabs + response viewer."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QLineEdit,
    QPushButton,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from app.config import HTTP_METHODS
from services.request_service import RequestSpec
from ui.request_builder import RequestConfigTabs, apply_spec, build_spec
from ui.response_viewer import ResponseViewer


class RequestTab(QWidget):
    """One request editor. Emits ``send_requested(self)`` / ``cancel_requested(self)``; a controller executes."""

    send_requested = Signal(object)
    cancel_requested = Signal(object)
    title_changed = Signal(str)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.item_id: int | None = None  # saved collection item this tab is bound to
        self.name: str = ""              # display name of the saved request

        self.method_combo = QComboBox()
        self.method_combo.setObjectName("MethodCombo")
        self.method_combo.addItems(HTTP_METHODS)
        self.url_input = QLineEdit()
        self.url_input.setObjectName("UrlInput")
        self.url_input.setPlaceholderText(
            "{{instance_url}}/services/data/{{api_version}}/sobjects/Account"
        )
        self.url_input.setClearButtonEnabled(True)
        self.send_button = QPushButton("Send")
        self.send_button.setObjectName("SendButton")
        self.send_button.setToolTip("Send request (Ctrl/Cmd+Enter)")

        url_bar = QHBoxLayout()
        url_bar.setSpacing(0)
        url_bar.addWidget(self.method_combo)
        url_bar.addWidget(self.url_input, 1)
        url_bar.addSpacing(8)
        url_bar.addWidget(self.send_button)

        self.config_tabs = RequestConfigTabs()
        self.response = ResponseViewer()

        splitter = QSplitter(Qt.Orientation.Vertical)
        splitter.addWidget(self.config_tabs)
        splitter.addWidget(self.response)
        splitter.setStretchFactor(0, 1)
        splitter.setStretchFactor(1, 1)
        splitter.setChildrenCollapsible(False)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 0)
        layout.setSpacing(8)
        layout.addLayout(url_bar)
        layout.addWidget(splitter, 1)

        self.method_combo.currentTextChanged.connect(self._on_method_changed)
        self.method_combo.currentTextChanged.connect(lambda _: self._emit_title())
        self.url_input.textChanged.connect(lambda _: self._emit_title())
        self.send_button.clicked.connect(self._on_send)
        self.url_input.returnPressed.connect(self._on_send)
        self._on_method_changed(self.method_combo.currentText())

    # -- helpers ----------------------------------------------------------
    def tab_title(self) -> str:
        if self.name:
            return self.name
        url = self.url_input.text().strip()
        if not url:
            return "Untitled Request"
        short = url.split("?")[0].rstrip("/").rsplit("/", 1)[-1] or url
        return f"{self.method_combo.currentText()} {short}"

    def _emit_title(self) -> None:
        self.title_changed.emit(self.tab_title())

    def _on_method_changed(self, method: str) -> None:
        # Drive the per-method colour in theme.qss, then re-polish the widget.
        self.method_combo.setProperty("method", method)
        style = self.method_combo.style()
        style.unpolish(self.method_combo)
        style.polish(self.method_combo)

    def load_spec(self, spec: RequestSpec, name: str = "", item_id: int | None = None) -> None:
        self.item_id, self.name = item_id, name
        self.method_combo.setCurrentText(spec.method)
        self.url_input.setText(spec.url)
        apply_spec(self.config_tabs, spec)
        self._emit_title()

    def bind(self, item_id: int, name: str) -> None:
        """Mark this tab as the saved request ``item_id``."""
        self.item_id, self.name = item_id, name
        self._emit_title()

    def spec(self) -> RequestSpec:
        return build_spec(self.config_tabs, self.method_combo.currentText(), self.url_input.text())

    def set_busy(self, busy: bool) -> None:
        self._busy = busy
        self.send_button.setText("Cancel" if busy else "Send")

    def _on_send(self) -> None:
        if getattr(self, "_busy", False):
            self.cancel_requested.emit(self)
        else:
            self.send_requested.emit(self)
