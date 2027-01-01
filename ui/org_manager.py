"""Connections sidebar panel: list, add, edit, delete and switch orgs."""

from __future__ import annotations

from PySide6.QtCore import QThreadPool, Qt
from PySide6.QtGui import QDesktopServices
from PySide6.QtCore import QUrl
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from database.models import SESSION_ID_FLOW, STATUS_CONNECTED, Org
from security.credential_store import CredentialStoreError
from services.auth_service import AuthResult, AuthService
from services.org_service import OrgService, OrgValidationError
from ui.auth_worker import AuthWorker
from ui.credentials_dialog import CredentialsDialog
from ui.org_dialog import OrgDialog
from ui.session_id_dialog import SessionIdDialog

_ID_ROLE = Qt.ItemDataRole.UserRole


class OrgManagerPanel(QWidget):
    def __init__(self, service: OrgService, auth: AuthService, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._service = service
        self._auth = auth
        self._worker: AuthWorker | None = None

        title = QLabel("Salesforce Connections")
        title.setObjectName("PanelTitle")
        self.list = QListWidget()
        self.list.setObjectName("OrgList")
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.details = QLabel("")
        self.details.setObjectName("PanelHint")
        self.details.setWordWrap(True)
        self.details.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)

        self.add_btn = QPushButton("Add")
        self.edit_btn = QPushButton("Edit")
        self.delete_btn = QPushButton("Delete")
        self.switch_btn = QPushButton("Set Active")
        self.connect_btn = QPushButton("Connect")
        self.connect_btn.setObjectName("SendButton")
        self.disconnect_btn = QPushButton("Disconnect")
        self.creds_btn = QPushButton("Credentials…")
        row = QHBoxLayout()
        for b in (self.add_btn, self.edit_btn, self.delete_btn):
            row.addWidget(b)
        auth_row = QHBoxLayout()
        auth_row.addWidget(self.connect_btn, 1)
        auth_row.addWidget(self.disconnect_btn)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(10)
        layout.addWidget(title)
        layout.addWidget(self.list, 1)
        layout.addLayout(auth_row)
        layout.addWidget(self.creds_btn)
        layout.addWidget(self.switch_btn)
        layout.addLayout(row)
        layout.addWidget(self.details)

        self.add_btn.clicked.connect(self.add_org)
        self.edit_btn.clicked.connect(self.edit_selected)
        self.delete_btn.clicked.connect(self.delete_selected)
        self.switch_btn.clicked.connect(self.activate_selected)
        self.connect_btn.clicked.connect(self.connect_or_cancel)
        self.disconnect_btn.clicked.connect(self.disconnect_selected)
        self.creds_btn.clicked.connect(self.edit_credentials)
        self.list.itemDoubleClicked.connect(lambda _: self.activate_selected())
        self.list.currentItemChanged.connect(lambda *_: self._refresh_details())
        service.orgs_changed.connect(self.refresh)
        service.active_changed.connect(lambda _: self.refresh())
        self.refresh()

    # -- view -------------------------------------------------------------
    def refresh(self) -> None:
        selected = self._selected_id()
        active = self._service.active_org()
        active_id = active.id if active else None
        self.list.blockSignals(True)
        self.list.clear()
        for org in self._service.list_orgs():
            prefix = "● " if org.id == active_id else "   "
            item = QListWidgetItem(f"{prefix}{org.name}\n    {org.org_type}")
            item.setData(_ID_ROLE, org.id)
            self.list.addItem(item)
            if org.id == (selected or active_id):
                self.list.setCurrentItem(item)
        self.list.blockSignals(False)
        self._refresh_details()

    def _refresh_details(self) -> None:
        org = self._selected_org()
        has = org is not None
        busy = self._worker is not None
        for b in (self.edit_btn, self.delete_btn, self.switch_btn):
            b.setEnabled(has and not busy)
        # A pasted session ID has no stored credentials, so the Credentials dialog does not apply.
        self.creds_btn.setEnabled(has and not busy and org.auth_flow != SESSION_ID_FLOW)
        self.connect_btn.setEnabled(has)
        self.connect_btn.setText("Cancel" if busy else "Connect")
        self.disconnect_btn.setEnabled(has and not busy and org.status == STATUS_CONNECTED)
        if not org:
            self.details.setText("No orgs yet. Click Add to create a connection.")
            return
        state = "Connected" if org.status == STATUS_CONNECTED else "Not authenticated"
        self.details.setText(
            f"Status: {state}\n"
            f"Login URL: {org.login_url}\n"
            f"Org ID: {org.org_id or '—'}\n"
            f"Instance URL: {org.instance_url or '—'}\n"
            f"Username: {org.auth_username or org.username or '—'}\n"
            f"API version: {org.api_version}"
        )

    # -- actions ----------------------------------------------------------
    def _selected_id(self) -> int | None:
        item = self.list.currentItem()
        return item.data(_ID_ROLE) if item else None

    def _selected_org(self) -> Org | None:
        org_id = self._selected_id()
        return self._service.get(org_id) if org_id is not None else None

    def add_org(self) -> None:
        dialog = OrgDialog(parent=self)
        if dialog.exec():
            self._save(lambda: self._service.add(dialog.result_org()))

    def edit_selected(self) -> None:
        org = self._selected_org()
        if not org:
            return
        dialog = OrgDialog(org, parent=self)
        if dialog.exec():
            self._save(lambda: self._service.update(dialog.result_org()))

    def delete_selected(self) -> None:
        org = self._selected_org()
        if not org:
            return
        answer = QMessageBox.question(
            self, "Delete org", f"Delete '{org.name}'? This cannot be undone."
        )
        if answer == QMessageBox.StandardButton.Yes:
            try:
                self._auth.forget_org(org.id)  # keychain entries go with the org
            except CredentialStoreError as exc:
                QMessageBox.warning(self, "Keychain", f"Org removed, but stored secrets may remain: {exc}")
            self._service.delete(org.id)

    def activate_selected(self) -> None:
        org_id = self._selected_id()
        if org_id is not None:
            self._service.set_active(org_id)

    def _save(self, action) -> None:
        try:
            action()
        except OrgValidationError as exc:
            QMessageBox.warning(self, "Cannot save org", str(exc))

    # -- authentication ---------------------------------------------------
    def edit_credentials(self) -> None:
        org = self._selected_org()
        if org:
            CredentialsDialog(org, self._auth.store, self).exec()

    def connect_or_cancel(self) -> None:
        if self._worker is not None:
            self._worker.cancel_event.set()
            return
        org = self._selected_org()
        if not org:
            return
        session_id = ""
        if org.auth_flow == SESSION_ID_FLOW:
            dialog = SessionIdDialog(org.name, self)
            accepted = dialog.exec()
            session_id = dialog.take_session_id()
            dialog.deleteLater()
            if not accepted:
                return
        try:
            job = self._auth.create_job(org, session_id)
            session_id = ""
        except CredentialStoreError as exc:
            QMessageBox.warning(self, "Keychain", str(exc))
            return
        worker = AuthWorker(job)
        worker.signals.open_url.connect(lambda url: QDesktopServices.openUrl(QUrl(url)))
        worker.signals.succeeded.connect(self._on_auth_ok)
        worker.signals.failed.connect(lambda msg, oid=org.id: self._on_auth_failed(oid, msg))
        self._worker = worker
        self._refresh_details()
        self.details.setText("Connecting… complete the login in your browser if prompted.")
        QThreadPool.globalInstance().start(worker)

    def _finish_worker(self) -> None:
        self._worker = None

    def _on_auth_ok(self, result: AuthResult) -> None:
        self._finish_worker()
        try:
            self._auth.complete(result)
        except CredentialStoreError as exc:
            QMessageBox.warning(self, "Keychain", f"Connected, but the refresh token could not be saved: {exc}")
        self._refresh_details()

    def _on_auth_failed(self, org_id: int, message: str) -> None:
        self._finish_worker()
        if message != "Cancelled.":
            self._auth.fail(org_id)
            QMessageBox.warning(self, "Authentication failed", message)
        self._refresh_details()

    def disconnect_selected(self) -> None:
        org = self._selected_org()
        if org:
            self._auth.disconnect(org)
