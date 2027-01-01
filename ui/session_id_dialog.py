"""Masked prompt for a pasted Salesforce session ID. The value is never stored or logged."""

from __future__ import annotations

from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QLabel,
    QLineEdit,
    QVBoxLayout,
    QWidget,
)


class SessionIdDialog(QDialog):
    def __init__(self, org_name: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"Connect with a session ID – {org_name}")
        self.setMinimumWidth(480)
        self.token = QLineEdit()
        self.token.setEchoMode(QLineEdit.EchoMode.Password)
        self.token.setPlaceholderText("Paste the session ID / access token")
        note = QLabel(
            "The session ID is kept in memory only. It is never saved to disk or the keychain, "
            "is never shown again, and is discarded on disconnect, expiry, or when OrgStack quits.\n\n"
            "It acts as your user until it expires, so only paste one for an org you are allowed to use. "
            "Tip: <code>sf org display --verbose</code> prints an access token."
        )
        note.setObjectName("PanelHint")
        note.setWordWrap(True)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("Connect")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addWidget(self.token)
        layout.addWidget(note)
        layout.addWidget(buttons)

    def take_session_id(self) -> str:
        """Return the pasted value and clear the field so it does not linger in the widget."""
        value = self.token.text()
        self.token.clear()
        return value
