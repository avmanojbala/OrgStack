"""Main application window: top bar, sidebar, workspace, status bar."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QInputDialog,
    QLabel,
    QMessageBox,
    QMainWindow,
    QSplitter,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

import json
from pathlib import Path

ORG_DEFAULT = "Org default"

from app.config import APP_NAME, APP_VERSION, DEFAULT_API_VERSION, default_db_path
from database.db import Database
from database.models import STATUS_CONNECTED, STATUS_ERROR, Org
from security.credential_store import CredentialStore, KeyringCredentialStore
from services.auth_service import AuthService
from services import postman
from services.collection_service import COLLECTION, CollectionService
from services.environment_service import EnvironmentService, EnvVar
from services.history_service import HistoryService
from services.org_service import OrgService
from ui.collections_panel import CollectionsPanel, save_request_flow
from ui.environments_panel import EnvironmentsPanel
from ui.history_panel import HistoryPanel
from ui.org_manager import OrgManagerPanel
from ui.sidebar import Sidebar
from ui.bulk_tab import BulkTab
from ui.composite_tab import CompositeTab
from services import versions
from ui.compare_tab import CompareTab
from ui.events_tab import EventsTab
from ui.code_tab import CodeTab
from ui.jobs_tab import JobsTab
from ui.limits_tab import LimitsTab
from ui.metadata_tab import MetadataTab
from ui.tool_tabs import EndpointTab, SoqlTab
from ui.tooling_tab import AnonymousApexTab
from ui.tools_panel import ToolsPanel
from ui.topbar import TopBar
from ui.request_controller import RequestController
from ui.workspace import Workspace


class MainWindow(QMainWindow):
    def __init__(
        self, db: Database | None = None, credentials: CredentialStore | None = None, http_client_factory=None
    ) -> None:
        super().__init__()
        _real_profile = db is None and credentials is None
        if db is None:
            from app.migration import migrate_database

            migrate_database(default_db_path())
        self.db = db or Database(default_db_path())
        self.orgs = OrgService(self.db, self)
        store = credentials or KeyringCredentialStore()
        if _real_profile:
            from app.migration import migrate_credentials

            migrate_credentials(default_db_path(), store)
        self.auth = AuthService(self.orgs, store, parent=self)
        self.collections = CollectionService(self.db, self)
        self.environments = EnvironmentService(self.db, store, self)
        self.history = HistoryService(self.db, parent=self)
        self.setWindowTitle(APP_NAME)
        self.resize(1360, 860)
        self.setMinimumSize(960, 600)

        self.topbar = TopBar()
        self.sidebar = Sidebar()
        self.workspace = Workspace()

        self._splitter = QSplitter(Qt.Orientation.Horizontal)
        self._splitter.addWidget(self.sidebar)
        self._splitter.addWidget(self.workspace)
        self._splitter.setCollapsible(1, False)
        self._splitter.setStretchFactor(0, 0)
        self._splitter.setStretchFactor(1, 1)
        self._splitter.setSizes([330, 1030])

        central = QWidget()
        layout = QVBoxLayout(central)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self.topbar)
        layout.addWidget(self._splitter, 1)
        self.setCentralWidget(central)

        self.requests = RequestController(
            self.orgs, self.auth, http_client_factory, self, environments=self.environments, history=self.history
        )
        self.workspace.send_requested.connect(self.requests.send)
        self.workspace.cancel_requested.connect(self.requests.cancel)
        self.sidebar.set_panel("connections", OrgManagerPanel(self.orgs, self.auth))
        self.tools_panel = ToolsPanel()
        self.sidebar.set_panel("tools", self.tools_panel)
        self.tools_panel.tool_requested.connect(self.open_tool)
        self.collections_panel = CollectionsPanel(self.collections)
        self.history_panel = HistoryPanel(self.history)
        self.sidebar.set_panel("collections", self.collections_panel)
        self.sidebar.set_panel("history", self.history_panel)
        self.sidebar.set_panel("environments", EnvironmentsPanel(self.environments))
        self.collections_panel.open_requested.connect(self._open_saved)
        self.history_panel.open_requested.connect(self._open_history)
        self.environments.environments_changed.connect(self._sync_environments)
        self.environments.active_changed.connect(lambda _: self._sync_environments())
        self.topbar.environment_selected.connect(self.environments.set_active)
        self._sync_environments()
        self.orgs.orgs_changed.connect(self._sync_topbar)
        self.orgs.active_changed.connect(self._on_active_changed)
        self.topbar.org_selected.connect(self.orgs.set_active)
        self._sync_topbar()

        self._build_menu()
        self._build_version_picker()
        self.usage_label = QLabel("")
        self.usage_label.setToolTip("Daily API requests used, from the Sforce-Limit-Info header of the latest response")
        self.statusBar().addPermanentWidget(self.usage_label)
        self.requests.api_usage.connect(self._show_usage)
        self.statusBar().addPermanentWidget(QLabel(f"v{APP_VERSION}"))
        self.statusBar().showMessage("Ready")

    # -- API version picker --------------------------------------------------
    def _build_version_picker(self) -> None:
        self.version_combo = QComboBox()
        self.version_combo.setEditable(True)
        self.version_combo.setToolTip("API version used for {{api_version}}. 'Org default' uses each org's own setting.")
        self.version_combo.setMinimumWidth(130)
        self._fill_versions(versions.fallback_versions(DEFAULT_API_VERSION))
        self.version_refresh = QToolButton()
        self.version_refresh.setText("↻")
        self.version_refresh.setToolTip("Ask the active org which API versions it supports")
        self.version_refresh.clicked.connect(self.refresh_versions)
        self.version_combo.activated.connect(lambda _=0: self.apply_version(self.version_combo.currentText()))
        self.version_combo.lineEdit().editingFinished.connect(lambda: self.apply_version(self.version_combo.currentText()))
        self.statusBar().addPermanentWidget(QLabel("API"))
        self.statusBar().addPermanentWidget(self.version_combo)
        self.statusBar().addPermanentWidget(self.version_refresh)

    def _show_usage(self, org_name: str, used: int, total: int) -> None:
        pct = 100 * used / total
        self.usage_label.setText(f"API calls {org_name}: {used:,}/{total:,} ({pct:.0f}%)")
        self.usage_label.setStyleSheet("color: #ff6b6b;" if pct >= 95 else "color: #e5a50a;" if pct >= 80 else "")

    def _fill_versions(self, items: list[str]) -> None:
        current = self.requests.version_override
        self.version_combo.blockSignals(True)
        self.version_combo.clear()
        self.version_combo.addItem(ORG_DEFAULT)
        self.version_combo.addItems(list(reversed(items)))
        self.version_combo.setCurrentText(current or ORG_DEFAULT)
        self.version_combo.blockSignals(False)

    def apply_version(self, text: str) -> None:
        text = text.strip()
        try:
            self.requests.set_version_override(None if text in ("", ORG_DEFAULT) else text)
        except ValueError as exc:
            self.version_combo.setCurrentText(self.requests.version_override or ORG_DEFAULT)
            self.statusBar().showMessage(str(exc), 5000)
            return
        shown = self.requests.version_override
        self.version_combo.setCurrentText(shown or ORG_DEFAULT)
        self.statusBar().showMessage(f"Using API {shown}" if shown else "Using each org's own API version", 4000)

    def refresh_versions(self) -> None:
        def ok(resp) -> None:
            try:
                if resp.status_code != 200:
                    raise ValueError(f"HTTP {resp.status_code}")
                self._fill_versions(versions.parse_versions(resp.text()))
                self.statusBar().showMessage("API versions updated from the org", 4000)
            except ValueError as exc:
                self.statusBar().showMessage(f"Could not read versions: {exc}", 5000)

        self.requests.run_spec(self, versions.versions_spec(), ok,
                               lambda m: self.statusBar().showMessage(f"Could not load versions: {m}", 5000))

    def _build_menu(self) -> None:
        file_menu = self.menuBar().addMenu("&File")
        new_tab = QAction("New Request", self)
        new_tab.setShortcut(QKeySequence.StandardKey.AddTab)  # Ctrl/Cmd+T
        new_tab.triggered.connect(self.workspace.new_request_tab)
        close_tab = QAction("Close Tab", self)
        close_tab.setShortcut(QKeySequence("Ctrl+W"))
        close_tab.triggered.connect(self.workspace.close_current_tab)
        quit_action = QAction("Quit", self)
        quit_action.setShortcut(QKeySequence.StandardKey.Quit)
        quit_action.triggered.connect(self.close)
        save = QAction("Save Request", self)
        save.setShortcut(QKeySequence.StandardKey.Save)
        save.triggered.connect(lambda: self.save_current(force_dialog=False))
        save_as = QAction("Save Request As…", self)
        save_as.setShortcut(QKeySequence("Ctrl+Shift+S"))
        save_as.triggered.connect(lambda: self.save_current(force_dialog=True))
        file_menu.addActions([new_tab, close_tab, save, save_as])
        file_menu.addSeparator()
        for text, fn in (
            ("Import Postman Collection…", self.import_postman_collection),
            ("Export Collection as Postman…", self.export_postman_collection),
            ("Import Postman Environment…", self.import_postman_environment),
            ("Export Environment as Postman…", self.export_postman_environment),
        ):
            a = QAction(text, self)
            a.triggered.connect(lambda _=False, f=fn: f())
            file_menu.addAction(a)
        file_menu.addSeparator()
        file_menu.addAction(quit_action)

        send = QAction("Send Request", self)
        send.setShortcut(QKeySequence("Ctrl+Return"))
        send.triggered.connect(self._send_current)

        view_menu = self.menuBar().addMenu("&View")
        toggle = QAction("Toggle Sidebar", self)
        toggle.setShortcut(QKeySequence("Ctrl+B"))
        toggle.triggered.connect(lambda: self.sidebar.setVisible(not self.sidebar.isVisible()))
        view_menu.addAction(toggle)
        view_menu.addAction(send)

    # -- Postman import / export -------------------------------------------
    def _info(self, title: str, text: str) -> None:
        QMessageBox.information(self, title, text)

    def _read_json_file(self, caption: str):
        path, _ = QFileDialog.getOpenFileName(self, caption, "", "JSON (*.json);;All files (*)")
        if not path:
            return None
        try:
            size = Path(path).stat().st_size
            if size > postman.MAX_FILE_BYTES:
                raise postman.PostmanError("File is larger than 10 MB.")
            return postman.load_json(Path(path).read_text(encoding="utf-8"), size)
        except (OSError, UnicodeDecodeError, postman.PostmanError) as exc:
            QMessageBox.warning(self, "Import failed", str(exc))
            return None

    def import_postman_collection(self, data: dict | None = None) -> None:
        data = data if isinstance(data, dict) else self._read_json_file("Import Postman Collection")
        if data is None:
            return
        try:
            result = postman.import_collection(self.collections, data)
        except postman.PostmanError as exc:
            QMessageBox.warning(self, "Import failed", str(exc))
            return
        msg = f"Imported '{result.name}': {result.requests} request(s), {result.folders} folder(s)."
        if result.warnings:
            msg += "\n\nNotes:\n- " + "\n- ".join(result.warnings[:15])
        self._info("Postman import", msg)
        if result.variables and QMessageBox.question(
            self, "Create environment?",
            f"The collection defines {len(result.variables)} variable(s). Create an environment from them?",
        ) == QMessageBox.StandardButton.Yes:
            env_id = self.environments.create(f"{result.name} variables")
            self.environments.set_variables(env_id, [EnvVar(n, v, False) for n, v in result.variables])

    def export_postman_collection(self) -> None:
        roots = [i for i in self.collections.items() if i.kind == COLLECTION and i.parent_id is None]
        if not roots:
            self._info("Export", "There are no collections to export.")
            return
        name, ok = QInputDialog.getItem(self, "Export collection", "Collection", [r.name for r in roots], 0, False)
        if not ok:
            return
        root = next(r for r in roots if r.name == name)
        path, _ = QFileDialog.getSaveFileName(self, "Export", f"{name}.postman_collection.json", "JSON (*.json)")
        if path:
            try:
                Path(path).write_text(json.dumps(postman.export_collection(self.collections, root.id), indent=2), encoding="utf-8")
                self.statusBar().showMessage(f"Exported '{name}'", 4000)
            except OSError as exc:
                QMessageBox.warning(self, "Export failed", str(exc))

    def import_postman_environment(self, data: dict | None = None) -> None:
        data = data if isinstance(data, dict) else self._read_json_file("Import Postman Environment")
        if data is None:
            return
        try:
            name, variables, warnings = postman.import_environment(data)
        except postman.PostmanError as exc:
            QMessageBox.warning(self, "Import failed", str(exc))
            return
        env_id = self.environments.create(name)
        self.environments.set_variables(env_id, variables)
        self._info("Postman import", f"Imported environment '{name}' with {len(variables)} variable(s)."
                   + ("\n\n" + "\n".join(warnings[:10]) if warnings else ""))

    def export_postman_environment(self) -> None:
        envs = self.environments.list()
        if not envs:
            self._info("Export", "There are no environments to export.")
            return
        name, ok = QInputDialog.getItem(self, "Export environment", "Environment", [e.name for e in envs], 0, False)
        if not ok:
            return
        env = next(e for e in envs if e.name == name)
        path, _ = QFileDialog.getSaveFileName(self, "Export", f"{name}.postman_environment.json", "JSON (*.json)")
        if path:
            try:
                data = postman.export_environment(name, self.environments.get_variables(env.id))
                Path(path).write_text(json.dumps(data, indent=2), encoding="utf-8")
                self.statusBar().showMessage(f"Exported '{name}' (secret values are never exported)", 5000)
            except OSError as exc:
                QMessageBox.warning(self, "Export failed", str(exc))

    # -- collections / history / environments ------------------------------
    def save_current(self, force_dialog: bool = False) -> None:
        tab = self.workspace.current_request()
        if tab is None:
            return
        spec = tab.spec()
        if not force_dialog and tab.item_id is not None and self.collections.get(tab.item_id) is not None:
            self.collections.update_request(tab.item_id, spec)
            self.statusBar().showMessage(f"Saved '{tab.name}'", 3000)
            return
        result = save_request_flow(self.collections, spec, tab.name or "", self)
        if result:
            item_id, name = result
            tab.bind(item_id, name)
            self.statusBar().showMessage(f"Saved '{name}'", 3000)

    def open_tool(self, kind: str) -> None:
        if kind == "soql":
            tab, title = SoqlTab(self.requests), "SOQL Query"
        elif kind in ("rest", "apex", "tooling"):
            tab = EndpointTab(self.requests, kind)
            title = tab.tab_title()
        elif kind == "composite":
            tab = CompositeTab(self.requests)
            title = tab.tab_title()
        elif kind == "bulk":
            tab = BulkTab(self.requests)
            title = tab.tab_title()
        elif kind == "anonymous":
            tab = AnonymousApexTab(self.requests)
            title = tab.tab_title()
        elif kind == "events":
            tab = EventsTab(self.requests)
            title = tab.tab_title()
        elif kind == "jobs":
            tab = JobsTab(self.requests)
            title = tab.tab_title()
        elif kind == "code":
            tab = CodeTab(self.requests)
            title = tab.tab_title()
        elif kind == "limits":
            tab = LimitsTab(self.requests)
            title = tab.tab_title()
        elif kind == "metadata":
            tab = MetadataTab(self.requests)
            title = tab.tab_title()
        elif kind == "compare":
            tab = CompareTab(self.requests)
            title = tab.tab_title()
        else:
            return
        tab.open_as_request.connect(lambda spec, name: self.workspace.open_request(spec, name))
        self.workspace.add_tool_tab(tab, title)

    def _open_saved(self, item_id: int) -> None:
        item = self.collections.get(item_id)
        if item is None:
            return
        self.workspace.open_request(self.collections.load_spec(item_id), item.name, item_id)

    def _open_history(self, entry_id: int) -> None:
        spec = self.history.load_spec(entry_id)
        if spec is not None:
            self.workspace.open_request(spec)

    def _sync_environments(self) -> None:
        self.topbar.set_environments(
            [(e.id, e.name) for e in self.environments.list()], self.environments.active_id()
        )

    def _send_current(self) -> None:
        tool = self.workspace.current_tool()
        if tool is not None:
            tool.run()
            return
        tab = self.workspace.current_request()
        if tab is not None:
            tab.send_button.click()

    # -- org wiring -------------------------------------------------------
    def _sync_topbar(self) -> None:
        active = self.orgs.active_org()
        self.topbar.set_orgs(
            [(o.id, o.name) for o in self.orgs.list_orgs()], active.id if active else None
        )
        self._show_status(active)

    def _on_active_changed(self, org: Org | None) -> None:
        self._sync_topbar()
        self.statusBar().showMessage(f"Active org: {org.name}" if org else "No active org", 4000)

    def _show_status(self, org: Org | None) -> None:
        if org is None:
            self.topbar.set_connection_state("disconnected", "No org selected")
        elif org.status == STATUS_CONNECTED:
            self.topbar.set_connection_state("connected", "Connected")
        elif org.status == STATUS_ERROR:
            self.topbar.set_connection_state("error", "Auth error")
        else:
            self.topbar.set_connection_state("disconnected", "Not authenticated")

    def closeEvent(self, event) -> None:  # noqa: N802
        self.db.close()
        super().closeEvent(event)
