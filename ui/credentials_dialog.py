"""Enter secrets for an org. Values go straight to the OS keychain."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from database.models import Org
from security import credential_store as cs
from security.credential_store import CredentialStore, CredentialStoreError
from app.themes import fg


class CredentialsDialog(QDialog):
    def __init__(self, org: Org, store: CredentialStore, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._org, self._store = org, store
        self.setWindowTitle(f"Credentials – {org.name}")
        self.setMinimumWidth(500)
        flow = org.auth_flow

        self.secret = QLineEdit()
        self.secret.setEchoMode(QLineEdit.EchoMode.Password)
        self.password = QLineEdit()
        self.password.setEchoMode(QLineEdit.EchoMode.Password)
        self.password.setPlaceholderText("password + security token, concatenated")
        self.key = QPlainTextEdit()
        self.key.setPlaceholderText("-----BEGIN PRIVATE KEY-----\n…")
        self.key.setFixedHeight(120)
        load = QPushButton("Load .pem / .key file…")
        load.clicked.connect(self._load_key)

        form = QFormLayout()
        if flow != "JWT Bearer":
            form.addRow("Consumer Secret", self.secret)
            self.secret.setPlaceholderText(self._hint(cs.CLIENT_SECRET, optional=flow.startswith("Authorization")))
        if flow == "Username-Password (legacy)":
            form.addRow("Password", self.password)
            self.password.setPlaceholderText(self._hint(cs.PASSWORD) or self.password.placeholderText())
        if flow == "JWT Bearer":
            form.addRow("Private key (PEM)", self.key)
            row = QHBoxLayout()
            row.addStretch(1)
            row.addWidget(load)
            form.addRow("", row)
            self.key.setPlaceholderText(self._hint(cs.PRIVATE_KEY) or self.key.placeholderText())

        note = QLabel(
            "Stored in your operating system keychain, never in the database. "
            "Leave a field blank to keep what is already stored."
        )
        note.setObjectName("PanelHint")
        note.setWordWrap(True)
        self.error = QLabel("")
        self.error.setStyleSheet(f"color: {fg('#f85149')};")

        clear = QPushButton("Clear all stored credentials")
        clear.clicked.connect(self._clear)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self._save)
        buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(note)
        layout.addWidget(self.error)
        layout.addWidget(clear)
        layout.addWidget(buttons)

    def _hint(self, kind: str, optional: bool = False) -> str:
        if self._store.get(self._org.id, kind):
            return "●●●●●● stored"
        return "optional" if optional else ""

    def _load_key(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Select private key", "", "PEM (*.pem *.key);;All files (*)")
        if path:
            try:
                self.key.setPlainText(Path(path).read_text(encoding="utf-8"))
            except (OSError, UnicodeDecodeError) as exc:
                self.error.setText(f"Could not read file: {exc.__class__.__name__}")

    def _save(self) -> None:
        pairs = [(cs.CLIENT_SECRET, self.secret.text()), (cs.PASSWORD, self.password.text()),
                 (cs.PRIVATE_KEY, self.key.toPlainText())]
        try:
            for kind, value in pairs:
                if value.strip():
                    self._store.set(self._org.id, kind, value.strip())
        except CredentialStoreError as exc:
            self.error.setText(str(exc))
            return
        self.accept()

    def _clear(self) -> None:
        try:
            cs.delete_all(self._store, self._org.id)
        except CredentialStoreError as exc:
            self.error.setText(str(exc))
            return
        self.accept()
