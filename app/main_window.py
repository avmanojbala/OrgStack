"""Main application window: top bar, sidebar, workspace, status bar."""

from __future__ import annotations

from PySide6.QtCore import QSettings, Qt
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

from app.commands import Command, CommandRegistry
from app.config import SIDEBAR_SECTIONS, APP_NAME, APP_VERSION, DEFAULT_API_VERSION, default_db_path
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
from ui.settings_panel import SettingsPanel, restore_enabled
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
from ui.chat_panel import ChatPanel, ChatSettings
from ui.chat_tab import ChatTab
from ui.mdapi_tab import MetadataApiTab
from ui.metadata_tab import MetadataTab
from ui.tool_tabs import EndpointTab, SoqlTab
from ui.tooling_tab import AnonymousApexTab
from ui.tools_panel import ToolsPanel
from ui.topbar import TopBar
from ui.request_controller import RequestController
from ui.workspace import Workspace
from app.themes import fg


class MainWindow(QMainWindow):
    def __init__(
        self, db: Database | None = None, credentials: CredentialStore | None = None, http_client_factory=None
    ) -> None:
        super().__init__()
        _real_profile = db is None and credentials is None
        from app import layout_state

        layout_state.set_persistence(_real_profile)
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
        from PySide6.QtWidgets import QApplication as _App
        if _App.instance() is not None:
            _App.instance().aboutToQuit.connect(self.auth.wipe_all)  # belt and braces with closeEvent
        self.collections = CollectionService(self.db, self)
        self.environments = EnvironmentService(self.db, store, self)
        self.history = HistoryService(self.db, parent=self)
        self.setWindowTitle(APP_NAME)
        self.resize(1360, 860)
        self.setMinimumSize(960, 600)

        self.commands = CommandRegistry()
        self.topbar = TopBar()
        self.topbar.search.set_provider_factory(self._palette_provider)
        self.sidebar = Sidebar()
        self.workspace = Workspace()

        self._splitter = QSplitter(Qt.Orientation.Horizontal)
        self._splitter.addWidget(self.sidebar)
        self._splitter.addWidget(self.workspace)
        self._splitter.setCollapsible(1, False)
        self._splitter.setStretchFactor(0, 0)
        self._splitter.setStretchFactor(1, 1)
        self._splitter.setSizes([layout_state.load_sidebar_width(310), 1050])
        self._splitter.splitterMoved.connect(lambda *_: layout_state.save_sidebar_width(self._splitter.sizes()[0]))

        from ui.console_panel import ConsoleLog, ConsolePanel

        self.console_log = ConsoleLog()
        self.console = ConsolePanel(self.console_log)
        self._console_height = 240
        self._vsplit = QSplitter(Qt.Orientation.Vertical)
        self._vsplit.addWidget(self._splitter)
        self._vsplit.addWidget(self.console)
        self._vsplit.setCollapsible(0, False)
        self._vsplit.setCollapsible(1, False)
        self._vsplit.setStretchFactor(0, 1)
        self._vsplit.setStretchFactor(1, 0)
        self._vsplit.setChildrenCollapsible(False)
        self._vsplit.splitterMoved.connect(self._remember_console_height)
        self.console.expanded_changed.connect(self._apply_console_state)

        central = QWidget()
        layout = QVBoxLayout(central)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self.topbar)
        layout.addWidget(self._vsplit, 1)
        layout.addWidget(self.topbar.control_bar)
        self.setCentralWidget(central)

        self.requests = RequestController(
            self.orgs, self.auth, http_client_factory, self, environments=self.environments, history=self.history,
            console=self.console_log,
        )
        self.workspace.variable_names_provider = self.requests.variable_names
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
        self.sidebar.set_panel("settings", SettingsPanel(self._settings(), persist=_real_profile))
        self.chat_client_factory = None  # tests: a MockTransport client for the model API
        self.chat = ChatSettings(store, self._settings() if _real_profile else None, self)
        chat_panel = ChatPanel(self.chat)
        chat_panel.open_requested.connect(lambda: self.open_tool("chat"))
        self.sidebar.set_panel("chat", chat_panel)
        for sig in (self.history.changed, self.collections.changed):
            sig.connect(self._update_badges)
        self._update_badges()
        self.collections_panel.open_requested.connect(self._open_saved)
        self.history_panel.open_requested.connect(self._open_history)
        self.environments.environments_changed.connect(self._sync_environments)
        self.environments.active_changed.connect(lambda _: self._sync_environments())
        self.topbar.environment_selected.connect(self.environments.set_active)
        self._sync_environments()
        self.orgs.orgs_changed.connect(self._sync_topbar)
        self.orgs.active_changed.connect(self._on_active_changed)
        self.topbar.org_selected.connect(self.orgs.set_active)
        self.topbar.add_org_requested.connect(lambda: self._show_section("connections"))
        self.topbar.manage_orgs_requested.connect(lambda: self._show_section("connections"))
        self._sync_topbar()

        self._build_menu()
        from ui.tools_panel import TOOLS

        for key, label in TOOLS:
            self.commands.register(Command(f"tool.{key}", f"Open {label}", "Tools", None, lambda k=key: self.open_tool(k)))
        for key, label in SIDEBAR_SECTIONS:
            self.commands.register(Command(f"view.{key}", f"Show {label}", "View", None, lambda k=key: self._show_section(k)))
        self.commands.register(Command("view.console", "Toggle Console", "View", None,
                                       lambda: self.console.set_expanded(not self.console.is_expanded())))
        self.commands.register(Command("console.clear", "Clear Console", "View", None, self.console_log.clear))
        self._apply_console_state(self.console.is_expanded())
        self._build_version_picker()
        self.requests.api_usage.connect(self._show_usage)
        self.statusBar().addPermanentWidget(QLabel(f"v{APP_VERSION}"))
        self.statusBar().showMessage("Ready")
        self._persist_session = _real_profile
        if _real_profile and restore_enabled(self._settings()):
            self._restore_session()

    # -- console -------------------------------------------------------------
    def _apply_console_state(self, expanded: bool) -> None:
        total = max(self._vsplit.height(), 400)
        if expanded:
            h = min(self._console_height, total - 200)
            self._vsplit.setSizes([total - h, h])
            self.console.setMinimumHeight(self.console.collapsed_height() + 80)
            self.console.setMaximumHeight(16777215)
        else:
            h = self.console.collapsed_height()
            self.console.setMinimumHeight(h)
            self.console.setMaximumHeight(h)
            self._vsplit.setSizes([total - h, h])

    def _remember_console_height(self, *_: object) -> None:
        if self.console.is_expanded():
            self._console_height = self._vsplit.sizes()[1]

    # -- API version picker --------------------------------------------------
    def _build_version_picker(self) -> None:
        self.version_combo = QComboBox()
        self.version_combo.setEditable(True)
        self.version_combo.setToolTip("API version used for {{api_version}}. 'Org default' uses each org's own setting.")
        self.version_combo.setMinimumWidth(110)
        self._fill_versions(versions.fallback_versions(DEFAULT_API_VERSION))
        self.version_refresh = QToolButton()
        self.version_refresh.setText("↻")
        self.version_refresh.setToolTip("Ask the active org which API versions it supports")
        self.version_refresh.clicked.connect(self.refresh_versions)
        self.version_combo.activated.connect(lambda _=0: self.apply_version(self.version_combo.currentText()))
        self.version_combo.lineEdit().editingFinished.connect(lambda: self.apply_version(self.version_combo.currentText()))
        self.topbar.extras.addWidget(QLabel("API"))
        self.topbar.extras.addWidget(self.version_combo)
        self.topbar.extras.addWidget(self.version_refresh)

    def _show_usage(self, org_name: str, used: int, total: int) -> None:
        pct = 100 * used / total
        self.topbar.set_usage(
            f"{used:,} / {total:,} ({pct:.0f}%) - {org_name}",
            f"color: {fg('#ff6b6b')};" if pct >= 95 else f"color: {fg('#e5a50a')};" if pct >= 80 else "",
        )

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
        toggle_console = QAction("Toggle Console", self)
        toggle_console.setShortcut(QKeySequence("Ctrl+`"))
        toggle_console.triggered.connect(lambda: self.console.set_expanded(not self.console.is_expanded()))
        clear_console = QAction("Clear Console", self)
        clear_console.triggered.connect(self.console_log.clear)
        view_menu.addActions([toggle_console, clear_console])
        view_menu.addAction(send)
        view_menu.addSeparator()
        ws = self.workspace
        specs = [
            Command("palette.open", "Command Palette…", "General", "Ctrl+K", self.open_palette),
            Command("org.switch", "Switch Org…", "Org", "Ctrl+Shift+O", self.topbar.show_org_picker),
            Command("tab.next", "Next Tab", "Tabs", "Ctrl+Tab", ws.select_next),
            Command("tab.prev", "Previous Tab", "Tabs", "Ctrl+Shift+Tab", ws.select_previous),
            Command("tab.reopen", "Reopen Closed Tab", "Tabs", "Ctrl+Shift+T", ws.reopen_closed_tab),
            Command("tab.close_others", "Close Other Tabs", "Tabs", None, lambda: ws.close_others(ws.currentIndex())),
        ]
        for c in specs:
            self.commands.register(c)
            view_menu.addAction(self.commands.make_action(c, self))
        extra = [
            Command("request.focus_url", "Focus URL Bar", "Request", "Ctrl+L", self._focus_url),
            Command("layout.reset", "Reset Layout", "View", None, self.reset_layout),
        ]
        for n, name in enumerate(["Params", "Authorization", "Headers", "Body", "Pre-request", "Tests", "Settings"], 1):
            extra.append(Command(f"request.section{n}", f"Request: {name}", "Request", f"Alt+{n}",
                                 lambda i=n - 1: self._select_request_section(i)))
        for c in extra:
            self.commands.register(c)
            self.addAction(self.commands.make_action(c, self))
        for n in range(1, 10):
            c = Command(f"tab.go{n}", f"Go to Tab {n}", "Tabs", f"Ctrl+{n}", lambda i=n - 1: ws.select_index(i))
            self.commands.register(c)
            self.addAction(self.commands.make_action(c, self))  # shortcut only, no menu clutter

    def _focus_url(self) -> None:
        tab = self.workspace.currentWidget()
        if hasattr(tab, "url_input"):
            tab.url_input.setFocus()
            tab.url_input.selectAll()

    def _select_request_section(self, index: int) -> None:
        tab = self.workspace.currentWidget()
        tabs = getattr(tab, "config_tabs", None)
        if tabs is not None and 0 <= index < tabs.count():
            tabs.setCurrentIndex(index)

    def reset_layout(self) -> None:
        """Forget saved panel sizes and apply the defaults right away."""
        from app import layout_state

        layout_state.reset_layout()
        self.sidebar.setVisible(True)
        self._splitter.setSizes([310, max(self.width() - 310, 600)])
        tab = self.workspace.currentWidget()
        splitter = getattr(tab, "splitter", None)
        if splitter is not None:
            r = layout_state.DEFAULT_REQUEST_RATIO
            splitter.setSizes([int(r * 1000), int((1 - r) * 1000)])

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

    def _show_section(self, key: str) -> None:
        self.sidebar.setVisible(True)
        self.sidebar.select(key)

    # kinds where several simultaneous tabs make sense (different queries / endpoints)
    MULTI_TOOLS = frozenset({"soql", "rest", "apex", "tooling", "anonymous"})

    def open_tool(self, kind: str) -> None:
        if kind not in self.MULTI_TOOLS:
            existing = self.workspace.tool_tab_for_kind(kind)
            if existing is not None:
                self.workspace.setCurrentWidget(existing)
                return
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
        elif kind == "mdapi":
            tab = MetadataApiTab(self.requests)
            title = tab.tab_title()
        elif kind == "chat":
            tab = ChatTab(self.requests, self.chat, client_factory=self.chat_client_factory)
            title = tab.tab_title()
        elif kind == "compare":
            tab = CompareTab(self.requests)
            title = tab.tab_title()
        else:
            return
        tab.tool_kind = kind
        tab.open_as_request.connect(lambda spec, name: self.workspace.open_request(spec, name))
        self.workspace.add_tool_tab(tab, title)

    def _palette_provider(self):
        from app.palette import PaletteProvider

        return PaletteProvider(
            self.commands, self.orgs, self.collections, self.history, self._open_saved, self._open_history
        )

    def open_palette(self) -> None:
        """Ctrl+K: jump to the top search bar in command mode."""
        self.topbar.search.focus_commands()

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
    def _update_badges(self) -> None:
        from services.collection_service import REQUEST

        self.sidebar.set_badge("history", len(self.history.list(limit=100)))
        self.sidebar.set_badge("collections", sum(1 for i in self.collections.items() if i.kind == REQUEST))

    def _sync_topbar(self) -> None:
        active = self.orgs.active_org()
        self.topbar.set_orgs(
            [(o.id, o.name) for o in self.orgs.list_orgs()], active.id if active else None
        )
        self.topbar.set_org_type(active.org_type if active else None)
        self._show_status(active)
        self.topbar.set_details(
            Org=active.name if active else "", Type=active.org_type if active else "",
            Status=self.topbar.status_text.text(), Username=(active.auth_username or active.username) if active else "",
            Instance=active.instance_url if active else "",
        )
        self.workspace.set_environment(
            f"{active.name} ({active.org_type})" if active else "", bool(active and active.org_type == "Production")
        )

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

    # -- session restore -----------------------------------------------------
    @staticmethod
    def _settings() -> QSettings:
        return QSettings("OrgStack", "OrgStack")

    def _restore_session(self) -> None:
        try:
            data = json.loads(self._settings().value("session/workspace", "") or "{}")
            entries = data.get("tabs", [])
            if not isinstance(entries, list):
                return
            for e in entries[:30]:
                if e.get("type") == "item" and isinstance(e.get("id"), int):
                    self._open_saved(e["id"])
                elif e.get("type") == "tool" and isinstance(e.get("kind"), str):
                    self.open_tool(e["kind"])
            first = self.workspace.widget(0)
            if entries and self.workspace.count() > 1 and getattr(first, "item_id", 1) is None and not first.url_input.text():
                self.workspace.removeTab(0)  # drop the untouched start-up tab
                first.deleteLater()
            cur = data.get("current")
            if isinstance(cur, int):
                self.workspace.select_index(cur)
        except (ValueError, TypeError, AttributeError):
            pass  # a bad session file must never block start-up

    def _save_session(self) -> None:
        self._settings().setValue("session/workspace", json.dumps(self.workspace.snapshot()))

    def closeEvent(self, event) -> None:  # noqa: N802
        if getattr(self, "_persist_session", False):
            self._save_session()
        self.auth.wipe_all()  # pasted session IDs and access tokens never outlive the app
        self.db.close()
        super().closeEvent(event)
