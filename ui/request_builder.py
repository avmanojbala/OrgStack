"""Request configuration: Params, Authorization, Headers, Body, Pre-request."""

from __future__ import annotations

from PySide6.QtWidgets import (
    QComboBox,
    QFormLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QStackedWidget,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from app.config import AUTH_TYPES, BODY_TYPES
from services.request_service import RequestSpec
from ui.key_value_table import KeyValueTable


class AuthPanel(QWidget):
    """Authorization tab."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.type_combo = QComboBox()
        self.type_combo.addItems(AUTH_TYPES)

        self._stack = QStackedWidget()
        self._stack.addWidget(self._note("This request does not use any authorization."))

        bearer = QWidget()
        form = QFormLayout(bearer)
        form.setContentsMargins(0, 12, 0, 0)
        self.token_input = QLineEdit()
        self.token_input.setPlaceholderText("{{access_token}}")
        self.token_input.setEchoMode(QLineEdit.EchoMode.Password)
        form.addRow("Token", self.token_input)
        self._stack.addWidget(bearer)

        self._stack.addWidget(
            self._note(
                "Uses the access token of the selected org's connection. It is only sent "
                "over https to that org's own instance URL, and is never displayed."
            )
        )

        top = QFormLayout()
        top.addRow("Type", self.type_combo)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.addLayout(top)
        layout.addWidget(self._stack)
        layout.addStretch(1)
        self.type_combo.currentIndexChanged.connect(self._stack.setCurrentIndex)

    @staticmethod
    def _note(text: str) -> QLabel:
        label = QLabel(text)
        label.setObjectName("PanelHint")
        label.setWordWrap(True)
        return label


class BodyPanel(QWidget):
    """Body tab with a type selector and a matching editor."""

    _RAW_TYPES = {"JSON", "Raw", "XML"}
    _FORM_TYPES = {"Form URL Encoded", "Multipart Form"}

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.type_combo = QComboBox()
        self.type_combo.addItems(BODY_TYPES)
        self.type_combo.setFixedWidth(200)

        self.editor = QPlainTextEdit()
        self.editor.setPlaceholderText('{\n  "Name": "Acme Corp"\n}')
        self.form_table = KeyValueTable()
        self._empty = QLabel("This request does not have a body.")
        self._empty.setObjectName("PanelHint")

        self._stack = QStackedWidget()
        self._stack.addWidget(self._empty)       # 0 none
        self._stack.addWidget(self.editor)       # 1 raw/json/xml
        self._stack.addWidget(self.form_table)   # 2 form

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.addWidget(self.type_combo)
        layout.addWidget(self._stack, 1)
        self.type_combo.currentTextChanged.connect(self._on_type_changed)

    def _on_type_changed(self, text: str) -> None:
        if text in self._RAW_TYPES:
            self._stack.setCurrentWidget(self.editor)
        elif text in self._FORM_TYPES:
            self._stack.setCurrentWidget(self.form_table)
        else:
            self._stack.setCurrentWidget(self._empty)


def build_spec(tabs: "RequestConfigTabs", method: str, url: str) -> RequestSpec:
    body = tabs.body
    return RequestSpec(
        method=method,
        url=url,
        params=tabs.params.rows(),
        headers=tabs.headers.rows(),
        auth_type=tabs.auth.type_combo.currentText(),
        bearer_token=tabs.auth.token_input.text(),
        body_type=body.type_combo.currentText(),
        body_text=body.editor.toPlainText(),
        form=body.form_table.rows(),
    )


def apply_spec(tabs: "RequestConfigTabs", spec: RequestSpec) -> None:
    """Inverse of ``build_spec`` for the config tabs (method/URL are set by the caller)."""
    tabs.params.set_rows(spec.params)
    tabs.headers.set_rows(spec.headers)
    tabs.auth.type_combo.setCurrentText(spec.auth_type)
    tabs.auth.token_input.setText(spec.bearer_token)
    body = tabs.body
    body.type_combo.setCurrentText(spec.body_type)
    body.editor.setPlainText(spec.body_text)
    body.form_table.set_rows(spec.form)


class RequestConfigTabs(QTabWidget):
    """The tab strip beneath the URL bar."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("RequestTabs")
        self.setDocumentMode(True)

        self.params = KeyValueTable()
        self.auth = AuthPanel()
        self.headers = KeyValueTable()
        self.body = BodyPanel()

        self.addTab(self._padded(self.params), "Params")
        self.addTab(self.auth, "Authorization")
        self.addTab(self._padded(self.headers), "Headers")
        self.addTab(self.body, "Body")

        pre = QLabel("Pre-request scripts and variable setters are a future enhancement.")
        pre.setObjectName("PanelHint")
        pre.setMargin(12)
        self.addTab(pre, "Pre-request")
        self.setTabEnabled(self.indexOf(pre), False)

    @staticmethod
    def _padded(widget: QWidget) -> QWidget:
        holder = QWidget()
        layout = QVBoxLayout(holder)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.addWidget(widget)
        return holder
