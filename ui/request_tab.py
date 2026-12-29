"""One request workspace tab: URL bar + config tabs + response viewer."""

from __future__ import annotations

from PySide6.QtCore import QStringListModel, Qt, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QCompleter,
    QComboBox,
    QLabel,
    QHBoxLayout,
    QLineEdit,
    QPushButton,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from app.config import HTTP_METHODS
from app.layout_state import bind_request_splitter
from services.curl import to_curl
from services.request_service import RequestSpec
from services.variables import find_variables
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
        self.curl_button = QPushButton("cURL")
        self.curl_button.setToolTip("Copy as cURL (secrets are replaced with placeholders)")
        self.var_hint = QLabel("")
        self.var_hint.setObjectName("VarHint")
        self.var_hint.setVisible(False)
        self.send_button = QPushButton("Send")
        self.send_button.setObjectName("SendButton")
        self.send_button.setToolTip("Send request (Ctrl/Cmd+Enter)")

        url_bar = QHBoxLayout()
        url_bar.setSpacing(0)
        url_bar.addWidget(self.method_combo)
        url_bar.addWidget(self.url_input, 1)
        url_bar.addSpacing(8)
        url_bar.addWidget(self.curl_button)
        url_bar.addSpacing(4)
        url_bar.addWidget(self.send_button)

        self.config_tabs = RequestConfigTabs()
        self.response = ResponseViewer()

        splitter = QSplitter(Qt.Orientation.Vertical)
        splitter.addWidget(self.config_tabs)
        splitter.addWidget(self.response)
        self.splitter = splitter
        bind_request_splitter(splitter)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 0)
        layout.setSpacing(8)
        layout.addLayout(url_bar)
        layout.addWidget(self.var_hint)
        layout.addWidget(splitter, 1)

        # {{variable}} names available right now (names only, never values); set by the workspace.
        self.variable_names_provider = lambda: set()
        self._baseline: RequestSpec | None = None
        self._dirty = False
        self._completer = QCompleter(QStringListModel(), self.url_input)
        self._completer.setWidget(self.url_input)
        self._completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self._completer.activated[str].connect(self._insert_variable)
        self.url_input.textChanged.connect(self._on_url_text)
        self.config_tabs.changed.connect(self._refresh_dirty)
        self.method_combo.currentTextChanged.connect(lambda _: self._refresh_dirty())
        self.url_input.textChanged.connect(lambda _: self._refresh_dirty())
        self.curl_button.clicked.connect(self.copy_curl)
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
        self.title_changed.emit(self.tab_title() + (" ●" if self._dirty else ""))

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
        self._baseline = self.spec() if item_id is not None else None
        self._dirty = False
        self._emit_title()

    def bind(self, item_id: int, name: str) -> None:
        """Mark this tab as the saved request ``item_id``."""
        self.item_id, self.name = item_id, name
        self._baseline = self.spec()
        self._dirty = False
        self._emit_title()

    # -- unsaved-changes marker (saved requests only) ---------------------
    @property
    def dirty(self) -> bool:
        return self._dirty

    def _refresh_dirty(self) -> None:
        dirty = self._baseline is not None and self.spec() != self._baseline
        if dirty != self._dirty:
            self._dirty = dirty
            self._emit_title()

    # -- variables: hint + autocomplete -----------------------------------
    def _on_url_text(self, text: str) -> None:
        used = list(dict.fromkeys(find_variables(text)))
        known = self.variable_names_provider()
        missing = [n for n in used if n not in known]
        if not used:
            self.var_hint.setVisible(False)
        else:
            if missing:
                self.var_hint.setText("Undefined: " + ", ".join("{{" + n + "}}" for n in missing))
                self.var_hint.setProperty("state", "missing")
            else:
                self.var_hint.setText(f"{len(used)} variable{'s' if len(used) != 1 else ''} resolved")
                self.var_hint.setProperty("state", "ok")
            st = self.var_hint.style()
            st.unpolish(self.var_hint)
            st.polish(self.var_hint)
            self.var_hint.setVisible(True)
        self._suggest(text)

    def _suggest(self, text: str) -> None:
        pos = self.url_input.cursorPosition()
        head = text[:pos]
        start = head.rfind("{{")
        if start < 0 or "}}" in head[start:]:
            self._completer.popup().hide()
            return
        prefix = head[start + 2:].lstrip()
        names = sorted(self.variable_names_provider())
        if not names:
            return
        self._completer.model().setStringList(names)
        self._completer.setCompletionPrefix(prefix)
        if self._completer.completionCount():
            self._completer.complete()
        else:
            self._completer.popup().hide()

    def _insert_variable(self, name: str) -> None:
        text, pos = self.url_input.text(), self.url_input.cursorPosition()
        start = text[:pos].rfind("{{")
        if start < 0:
            return
        tail = text[pos:]
        tail = tail[2:] if tail.startswith("}}") else tail
        self.url_input.setText(text[:start] + "{{" + name + "}}" + tail)
        self.url_input.setCursorPosition(start + len(name) + 4)

    def copy_curl(self) -> str:
        cmd = to_curl(self.spec())
        QGuiApplication.clipboard().setText(cmd)
        return cmd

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
