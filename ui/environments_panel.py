"""Environments sidebar panel and variable editor dialog."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QVBoxLayout,
    QWidget,
)

from security.credential_store import CredentialStoreError
from services.environment_service import (
    EnvironmentService,
    EnvironmentValidationError,
    EnvVar,
)

_ID = Qt.ItemDataRole.UserRole


class EnvironmentDialog(QDialog):
    """Edit one environment's variables. Secret values are masked and stored in the OS keychain."""

    def __init__(self, service: EnvironmentService, env_id: int, name: str, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"Environment: {name}")
        self.resize(560, 400)
        self._service, self._env_id = service, env_id
        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["Variable", "Value", "Secret"])
        self.table.verticalHeader().setVisible(False)
        h = self.table.horizontalHeader()
        h.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        h.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        h.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        note = QLabel(
            "Use as {{name}} in URLs, headers, params and bodies. Secret values are kept in the OS keychain, "
            "not in the database. Built-ins (instance_url, api_version, access_token, login_url, org_name) "
            "cannot be redefined."
        )
        note.setObjectName("PanelHint")
        note.setWordWrap(True)
        add = QPushButton("Add Variable")
        remove = QPushButton("Remove Selected")
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        row = QHBoxLayout()
        row.addWidget(add)
        row.addWidget(remove)
        row.addStretch(1)
        layout = QVBoxLayout(self)
        layout.addWidget(note)
        layout.addWidget(self.table, 1)
        layout.addLayout(row)
        layout.addWidget(buttons)
        add.clicked.connect(lambda: self.add_row())
        remove.clicked.connect(self._remove)
        buttons.accepted.connect(self._save)
        buttons.rejected.connect(self.reject)
        try:
            for v in service.get_variables(env_id):
                self.add_row(v)
        except CredentialStoreError as exc:
            QMessageBox.warning(self, "Keychain", f"Secret values could not be read: {exc}")

    def add_row(self, var: EnvVar | None = None) -> None:
        r = self.table.rowCount()
        self.table.insertRow(r)
        name, value = QLineEdit(var.name if var else ""), QLineEdit(var.value if var else "")
        secret = QCheckBox()
        secret.setChecked(bool(var and var.secret))
        value.setEchoMode(QLineEdit.EchoMode.Password if secret.isChecked() else QLineEdit.EchoMode.Normal)
        secret.toggled.connect(
            lambda on, v=value: v.setEchoMode(QLineEdit.EchoMode.Password if on else QLineEdit.EchoMode.Normal)
        )
        holder = QWidget()
        hl = QHBoxLayout(holder)
        hl.setContentsMargins(0, 0, 0, 0)
        hl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        hl.addWidget(secret)
        self.table.setCellWidget(r, 0, name)
        self.table.setCellWidget(r, 1, value)
        self.table.setCellWidget(r, 2, holder)

    def _remove(self) -> None:
        for r in sorted({i.row() for i in self.table.selectedIndexes()}, reverse=True):
            self.table.removeRow(r)

    def variables(self) -> list[EnvVar]:
        out = []
        for r in range(self.table.rowCount()):
            name = self.table.cellWidget(r, 0).text().strip()
            value = self.table.cellWidget(r, 1).text()
            secret = self.table.cellWidget(r, 2).findChild(QCheckBox).isChecked()
            if name or value:
                out.append(EnvVar(name, value, secret))
        return out

    def _save(self) -> None:
        try:
            self._service.set_variables(self._env_id, self.variables())
        except (EnvironmentValidationError, CredentialStoreError) as exc:
            QMessageBox.warning(self, "Cannot save", str(exc))
            return
        self.accept()


class EnvironmentsPanel(QWidget):
    def __init__(self, service: EnvironmentService, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._service = service
        title = QLabel("Environments")
        title.setObjectName("PanelTitle")
        self.list = QListWidget()
        self.list.setObjectName("EnvList")
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.hint = QLabel("Variable sets such as Development, UAT and Production. The active one is applied to every request.")
        self.hint.setObjectName("PanelHint")
        self.hint.setWordWrap(True)
        self.new_btn = QPushButton("New")
        self.edit_btn = QPushButton("Edit Variables…")
        self.rename_btn = QPushButton("Rename")
        self.delete_btn = QPushButton("Delete")
        self.activate_btn = QPushButton("Set Active")
        self.activate_btn.setObjectName("SendButton")
        top = QHBoxLayout()
        for b in (self.new_btn, self.rename_btn, self.delete_btn):
            top.addWidget(b)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(10)
        layout.addWidget(title)
        layout.addWidget(self.hint)
        layout.addWidget(self.list, 1)
        layout.addWidget(self.activate_btn)
        layout.addWidget(self.edit_btn)
        layout.addLayout(top)

        self.new_btn.clicked.connect(self._new)
        self.rename_btn.clicked.connect(self._rename)
        self.delete_btn.clicked.connect(self._delete)
        self.edit_btn.clicked.connect(self._edit)
        self.activate_btn.clicked.connect(self._toggle_active)
        self.list.itemDoubleClicked.connect(lambda _: self._edit())
        self.list.currentItemChanged.connect(lambda *_: self._sync_buttons())
        service.environments_changed.connect(self.refresh)
        service.active_changed.connect(lambda _: self.refresh())
        self.refresh()

    def _current(self) -> tuple[int, str] | None:
        it = self.list.currentItem()
        return (it.data(_ID), it.data(_ID + 1)) if it else None

    def refresh(self) -> None:
        keep = self._current()
        active = self._service.active_id()
        self.list.clear()
        for env in self._service.list():
            it = QListWidgetItem(("● " if env.id == active else "   ") + env.name)
            it.setData(_ID, env.id)
            it.setData(_ID + 1, env.name)
            self.list.addItem(it)
            if keep and keep[0] == env.id:
                self.list.setCurrentItem(it)
        self._sync_buttons()

    def _sync_buttons(self) -> None:
        cur = self._current()
        for b in (self.edit_btn, self.rename_btn, self.delete_btn, self.activate_btn):
            b.setEnabled(cur is not None)
        self.activate_btn.setText("Deactivate" if cur and cur[0] == self._service.active_id() else "Set Active")

    def _guard(self, fn, *args) -> bool:
        try:
            fn(*args)
            return True
        except (EnvironmentValidationError, CredentialStoreError) as exc:
            QMessageBox.warning(self, "Environments", str(exc))
            return False

    def _new(self) -> None:
        name, ok = QInputDialog.getText(self, "New Environment", "Environment name (e.g. Development, UAT, Production)")
        if ok:
            self._guard(self._service.create, name)

    def _rename(self) -> None:
        cur = self._current()
        if cur:
            name, ok = QInputDialog.getText(self, "Rename Environment", "New name", text=cur[1])
            if ok:
                self._guard(self._service.rename, cur[0], name)

    def _delete(self) -> None:
        cur = self._current()
        if cur and QMessageBox.question(
            self, "Delete", f"Delete environment '{cur[1]}' and its variables (including keychain secrets)?"
        ) == QMessageBox.StandardButton.Yes:
            self._guard(self._service.delete, cur[0])

    def _edit(self) -> None:
        cur = self._current()
        if cur:
            EnvironmentDialog(self._service, cur[0], cur[1], self).exec()

    def _toggle_active(self) -> None:
        cur = self._current()
        if cur:
            self._service.set_active(None if cur[0] == self._service.active_id() else cur[0])
