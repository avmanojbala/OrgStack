"""Request configuration: Params, Authorization, Headers, Body, Pre-request, Tests, Settings."""

from __future__ import annotations

import json

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QComboBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QSpinBox,
    QStackedWidget,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from app.config import AUTH_TYPES, BODY_TYPES
from services.assertions import parse_pre_request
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

        self.format_button = QPushButton("Format JSON")
        self.format_button.setToolTip("Re-indent the JSON body")
        self.format_button.setVisible(False)
        self.validation_label = QLabel("")
        self.validation_label.setObjectName("PanelHint")
        top = QHBoxLayout()
        top.addWidget(self.type_combo)
        top.addWidget(self.format_button)
        top.addWidget(self.validation_label, 1)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.addLayout(top)
        layout.addWidget(self._stack, 1)
        self.type_combo.currentTextChanged.connect(self._on_type_changed)
        self.editor.textChanged.connect(self._validate)
        self.format_button.clicked.connect(self.format_json)

    def _validate(self) -> None:
        text = self.editor.toPlainText()
        if self.type_combo.currentText() != "JSON" or not text.strip():
            self.validation_label.setText("")
            return
        if "{{" in text:  # variables are substituted at send time
            self.validation_label.setText("Contains {{variables}} - validated when sent")
            return
        try:
            json.loads(text)
            self.validation_label.setText("Valid JSON")
        except ValueError as exc:
            self.validation_label.setText(f"Invalid JSON: {exc}")

    def format_json(self) -> bool:
        """Re-indent the JSON body; returns False (leaving it untouched) if it does not parse."""
        try:
            data = json.loads(self.editor.toPlainText())
        except ValueError as exc:
            self.validation_label.setText(f"Cannot format - invalid JSON: {exc}")
            return False
        self.editor.setPlainText(json.dumps(data, indent=2, ensure_ascii=False))
        return True

    def _on_type_changed(self, text: str) -> None:
        self.format_button.setVisible(text == "JSON")
        self._validate()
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
        pre_request=tabs.pre_edit.toPlainText(),
        tests=tabs.tests_edit.toPlainText(),
        timeout_s=str(tabs.timeout_spin.value()) if tabs.timeout_spin.value() else "",
        follow_redirects={1: "yes", 2: "no"}.get(tabs.redirect_combo.currentIndex(), ""),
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
    tabs.pre_edit.setPlainText(spec.pre_request)
    tabs.tests_edit.setPlainText(spec.tests)
    try:
        tabs.timeout_spin.setValue(int(float(spec.timeout_s)) if spec.timeout_s else 0)
    except ValueError:
        tabs.timeout_spin.setValue(0)
    tabs.redirect_combo.setCurrentIndex({"yes": 1, "no": 2}.get(spec.follow_redirects, 0))


class RequestConfigTabs(QTabWidget):
    """The tab strip beneath the URL bar."""

    changed = Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("RequestTabs")
        self.setDocumentMode(True)

        self.params = KeyValueTable(compact=True)
        self.auth = AuthPanel()
        self.headers = KeyValueTable(compact=True)
        self.body = BodyPanel()

        self.addTab(self._padded(self.params), "Params")
        self.addTab(self.auth, "Authorization")
        self.addTab(self._padded(self.headers), "Headers")
        self.addTab(self.body, "Body")

        self.pre_edit = QPlainTextEdit()
        self.pre_edit.setPlaceholderText(
            "Set variables for this request only, one per line:\n\n"
            "  limit = 5\n  object = Account\n\nUse them as {{limit}} in the URL, params, headers or body."
        )
        self.tests_edit = QPlainTextEdit()
        self.tests_edit.setPlaceholderText(
            "One assertion per line (results appear in the response's Test Results tab):\n\n"
            "  status == 200\n  status in 200-299\n  time < 800\n"
            "  header Content-Type contains json\n  body contains \"totalSize\"\n"
            "  json records[0].Name == \"Acme\"\n  json totalSize >= 1"
        )
        for editor in (self.pre_edit, self.tests_edit):
            editor.setObjectName("ScriptEditor")
        self.timeout_spin = QSpinBox()
        self.timeout_spin.setRange(0, 300)
        self.timeout_spin.setSpecialValueText("Default")
        self.timeout_spin.setSuffix(" s")
        self.timeout_spin.setFixedWidth(120)
        self.redirect_combo = QComboBox()
        self.redirect_combo.addItems(["Default (follow)", "Follow redirects", "Do not follow"])
        self.redirect_combo.setFixedWidth(180)
        settings = QWidget()
        form = QFormLayout(settings)
        form.setContentsMargins(12, 12, 12, 12)
        form.addRow("Timeout", self.timeout_spin)
        form.addRow("Redirects", self.redirect_combo)
        note = QLabel("TLS certificate verification is always on and cannot be disabled here.")
        note.setObjectName("PanelHint")
        form.addRow(note)
        self.addTab(self._with_margin(self.pre_edit), "Pre-request")
        self.addTab(self._with_margin(self.tests_edit), "Tests")
        self.addTab(settings, "Settings")

        for sig in (
            self.params.changed, self.headers.changed, self.body.form_table.changed,
            self.body.editor.textChanged, self.body.type_combo.currentTextChanged,
            self.auth.type_combo.currentIndexChanged, self.auth.token_input.textChanged,
            self.pre_edit.textChanged, self.tests_edit.textChanged,
            self.timeout_spin.valueChanged, self.redirect_combo.currentIndexChanged,
        ):
            sig.connect(self._on_changed)
        self._update_labels()

    def _on_changed(self, *_args) -> None:
        self._update_labels()
        self.changed.emit()

    def _update_labels(self) -> None:
        """Show how much each section holds so nothing hides behind an unopened tab."""
        n_params = sum(1 for en, k, _ in self.params.rows() if en and k)
        n_headers = sum(1 for en, k, _ in self.headers.rows() if en and k)
        self.setTabText(0, f"Params ({n_params})" if n_params else "Params")
        self.setTabText(1, "Authorization" + (" •" if self.auth.type_combo.currentIndex() else ""))
        self.setTabText(2, f"Headers ({n_headers})" if n_headers else "Headers")
        self.setTabText(3, "Body" + (" •" if self.body.type_combo.currentText() != "none" else ""))
        n_pre = len(parse_pre_request(self.pre_edit.toPlainText()))
        n_tests = sum(1 for ln in self.tests_edit.toPlainText().splitlines() if ln.strip() and not ln.strip().startswith("#"))
        self.setTabText(4, f"Pre-request ({n_pre})" if n_pre else "Pre-request")
        self.setTabText(5, f"Tests ({n_tests})" if n_tests else "Tests")
        custom = self.timeout_spin.value() or self.redirect_combo.currentIndex()
        self.setTabText(6, "Settings" + (" •" if custom else ""))

    @staticmethod
    def _with_margin(widget: QWidget) -> QWidget:
        holder = QWidget()
        layout = QVBoxLayout(holder)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.addWidget(widget)
        return holder

    @staticmethod
    def _padded(widget: QWidget) -> QWidget:
        holder = QWidget()
        layout = QVBoxLayout(holder)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.addWidget(widget)
        layout.addStretch(1)
        return holder
