"""Add / edit Salesforce org dialog."""

from __future__ import annotations

import dataclasses

from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QLabel,
    QLineEdit,
    QVBoxLayout,
    QWidget,
)

from database.models import AUTH_FLOWS, ORG_TYPES, SESSION_ID_FLOW, Org
from services.org_service import OrgValidationError, validate_org
from app.themes import fg

# Which optional fields each flow needs (others are hidden).
_FLOW_FIELDS = {
    "Authorization Code + PKCE": {"client_id", "callback_url", "scopes"},
    "JWT Bearer": {"client_id", "username", "audience"},
    "Client Credentials": {"client_id", "scopes"},
    "Username-Password (legacy)": {"client_id", "username"},
    SESSION_ID_FLOW: set(),
}


class OrgDialog(QDialog):
    def __init__(self, org: Org | None = None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Edit Salesforce Org" if org else "Add Salesforce Org")
        self.setMinimumWidth(480)
        self._org = org or Org(name="")

        self.name = QLineEdit(self._org.name)
        self.name.setPlaceholderText("e.g. Acme UAT Sandbox")
        self.org_type = QComboBox()
        self.org_type.addItems(ORG_TYPES)
        self.org_type.setCurrentText(self._org.org_type)
        self.login_url = QLineEdit(self._org.login_url)
        self.login_url.setPlaceholderText("https://mydomain.my.salesforce.com")
        self.auth_flow = QComboBox()
        self.auth_flow.addItems(AUTH_FLOWS)
        self.auth_flow.setCurrentText(self._org.auth_flow)
        self.client_id = QLineEdit(self._org.client_id)
        self.client_id.setPlaceholderText("Consumer Key")
        self.username = QLineEdit(self._org.username)
        self.callback_url = QLineEdit(self._org.callback_url)
        self.scopes = QLineEdit(self._org.scopes)
        self.audience = QLineEdit(self._org.audience)
        self.audience.setPlaceholderText("Defaults to the login URL")
        self.api_version = QLineEdit(self._org.api_version)

        self._fields = {
            "client_id": self.client_id, "username": self.username,
            "callback_url": self.callback_url, "scopes": self.scopes,
            "audience": self.audience,
        }
        self.form = QFormLayout()
        self.form.addRow("Name", self.name)
        self.form.addRow("Org type", self.org_type)
        self.form.addRow("Login URL", self.login_url)
        self.form.addRow("Auth flow", self.auth_flow)
        self.form.addRow("Consumer Key", self.client_id)
        self.form.addRow("Username", self.username)
        self.form.addRow("Callback URL", self.callback_url)
        self.form.addRow("Scopes", self.scopes)
        self.form.addRow("Audience", self.audience)
        self.form.addRow("API version", self.api_version)

        note = QLabel(
            "Consumer secrets and private keys are never stored here; "
            "they go to the OS keychain when you authenticate (Phase 3)."
        )
        note.setObjectName("PanelHint")
        note.setWordWrap(True)
        self.error = QLabel("")
        self.error.setStyleSheet(f"color: {fg('#f85149')};")
        self.error.setWordWrap(True)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self._on_save)
        buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addLayout(self.form)
        layout.addWidget(note)
        layout.addWidget(self.error)
        layout.addWidget(buttons)

        self.org_type.currentTextChanged.connect(self._on_type_changed)
        self.auth_flow.currentTextChanged.connect(self._apply_flow_visibility)
        self._apply_flow_visibility()
        self._on_type_changed(self.org_type.currentText(), initial=org is not None)

    # -- behaviour --------------------------------------------------------
    def _on_type_changed(self, org_type: str, initial: bool = False) -> None:
        url = ORG_TYPES.get(org_type, "")
        custom = org_type == "Custom Domain"
        session = self.auth_flow.currentText() == SESSION_ID_FLOW
        if not initial and not session:
            self.login_url.setText(url)
        self.login_url.setReadOnly(not custom and not session)

    def _apply_flow_visibility(self, *_: object) -> None:
        wanted = _FLOW_FIELDS[self.auth_flow.currentText()]
        session = self.auth_flow.currentText() == SESSION_ID_FLOW
        label = self.form.labelForField(self.login_url)
        if label is not None:
            label.setText("Org URL" if session else "Login URL")
        self.login_url.setReadOnly(not session and self.org_type.currentText() != "Custom Domain")
        if session:
            self.login_url.setPlaceholderText("https://mydomain.my.salesforce.com")
        for key, widget in self._fields.items():
            self.form.setRowVisible(widget, key in wanted)

    def _collect(self) -> Org:
        flow = self.auth_flow.currentText()
        wanted = _FLOW_FIELDS[flow]
        values = {k: (w.text().strip() if k in wanted else "") for k, w in self._fields.items()}
        if flow == "JWT Bearer" and not values["audience"]:
            values["audience"] = self.login_url.text().strip()
        return dataclasses.replace(
            self._org,
            name=self.name.text().strip(),
            org_type=self.org_type.currentText(),
            login_url=self.login_url.text().strip().rstrip("/"),
            auth_flow=flow,
            api_version=self.api_version.text().strip(),
            **values,
        )

    def _on_save(self) -> None:
        org = self._collect()
        try:
            validate_org(org)
        except OrgValidationError as exc:
            self.error.setText(str(exc))
            return
        self._org = org
        self.accept()

    def result_org(self) -> Org:
        return self._org
