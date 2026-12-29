"""Main workspace: closable, multi-tab request area."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QMenu, QTabWidget, QToolButton

from services.request_service import RequestSpec
from ui.icons import METHOD_COLORS, activity_icon, dot_icon
from ui.request_tab import RequestTab
from ui.tool_tabs import ToolTab
from app.themes import fg


class Workspace(QTabWidget):
    send_requested = Signal(object)
    cancel_requested = Signal(object)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("WorkspaceTabs")
        self.setTabsClosable(True)
        self.setMovable(True)
        self.setDocumentMode(True)
        self.tabCloseRequested.connect(self.close_tab)
        self._closed: list[tuple[RequestSpec, str, int | None]] = []  # in memory only, never persisted
        self.tabBar().setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tabBar().customContextMenuRequested.connect(self._tab_menu)

        new_button = QToolButton()
        new_button.setObjectName("NewTabButton")
        new_button.setText("+")
        new_button.setToolTip("New request (Ctrl/Cmd+T)")
        new_button.clicked.connect(self.new_request_tab)
        self.setCornerWidget(new_button)

        self._env_label = ""
        self._env_prod = False
        self.new_request_tab()

    def set_environment(self, label: str, production: bool) -> None:
        """Org/environment shown in every tab tooltip; production tabs get a red title."""
        self._env_label, self._env_prod = label, production
        bar = self.tabBar()
        bar.setProperty("prod", production)  # theme.qss turns the selected-tab accent red
        bar.style().unpolish(bar)
        bar.style().polish(bar)
        for i in range(self.count()):
            self._decorate(i)

    def _decorate(self, index: int) -> None:
        w = self.widget(index)
        if isinstance(w, RequestTab):
            color = METHOD_COLORS.get(w.method_combo.currentText().upper(), "#9a9ea6")
            self.setTabIcon(index, dot_icon(fg(color)))
            tip = self.tabText(index) + (f"\n{self._env_label}" if self._env_label else "")
            self.setTabToolTip(index, tip)
        elif isinstance(w, ToolTab):
            self.setTabIcon(index, activity_icon("tools", 14))

    def variable_names_provider(self) -> set[str]:
        """Replaced by the main window; names of variables that resolve now."""
        return set()

    def new_request_tab(self) -> RequestTab:
        tab = RequestTab()
        tab.variable_names_provider = lambda: self.variable_names_provider()
        index = self.addTab(tab, tab.tab_title())
        self.setCurrentIndex(index)
        self._decorate(index)
        tab.send_requested.connect(self.send_requested)
        tab.cancel_requested.connect(self.cancel_requested)
        tab.title_changed.connect(lambda title, t=tab: self._retitle(t, title))
        tab.url_input.setFocus()
        return tab

    def open_request(self, spec: RequestSpec, name: str = "", item_id: int | None = None) -> RequestTab:
        """Open ``spec`` in a new tab (or focus the tab already showing saved item ``item_id``)."""
        if item_id is not None:
            for i in range(self.count()):
                w = self.widget(i)
                if isinstance(w, RequestTab) and w.item_id == item_id:
                    self.setCurrentIndex(i)
                    return w
        tab = self._reuse_blank() or self.new_request_tab()
        tab.load_spec(spec, name, item_id)
        return tab

    def _reuse_blank(self) -> RequestTab | None:
        """An untouched 'Untitled Request' tab is reused instead of piling up tabs."""
        tab = self.current_request()
        if tab is not None and not tab.url_input.text() and tab.item_id is None and tab.name == "":
            return tab
        return None

    def tab_for_item(self, item_id: int) -> RequestTab | None:
        for i in range(self.count()):
            w = self.widget(i)
            if isinstance(w, RequestTab) and w.item_id == item_id:
                return w
        return None

    def add_tool_tab(self, tab: ToolTab, title: str) -> ToolTab:
        index = self.addTab(tab, title)
        self.setCurrentIndex(index)
        self._decorate(index)
        tab.title_changed.connect(lambda t, w=tab: self._retitle(w, t))
        return tab

    def current_tool(self) -> ToolTab | None:
        widget = self.currentWidget()
        return widget if isinstance(widget, ToolTab) else None

    def current_request(self) -> RequestTab | None:
        widget = self.currentWidget()
        return widget if isinstance(widget, RequestTab) else None

    def close_tab(self, index: int) -> None:
        widget = self.widget(index)
        if isinstance(widget, ToolTab):
            widget.cancel()
        elif isinstance(widget, RequestTab) and (widget.url_input.text() or widget.item_id is not None):
            self._closed.append((widget.spec(), widget.name, widget.item_id))
            del self._closed[:-20]
        self.removeTab(index)
        widget.deleteLater()
        if self.count() == 0:
            self.new_request_tab()  # never leave the workspace empty

    def close_current_tab(self) -> None:
        if self.currentIndex() >= 0:
            self.close_tab(self.currentIndex())

    def _retitle(self, tab: RequestTab, title: str) -> None:
        index = self.indexOf(tab)
        if index >= 0:
            self.setTabText(index, title)
            self._decorate(index)

    # -- navigation ----------------------------------------------------------
    def select_index(self, index: int) -> None:
        if 0 <= index < self.count():
            self.setCurrentIndex(index)

    def select_next(self) -> None:
        if self.count() > 1:
            self.setCurrentIndex((self.currentIndex() + 1) % self.count())

    def select_previous(self) -> None:
        if self.count() > 1:
            self.setCurrentIndex((self.currentIndex() - 1) % self.count())

    # -- bulk close / reopen / duplicate -------------------------------------
    def close_others(self, keep: int) -> None:
        keeper = self.widget(keep)
        for i in reversed(range(self.count())):
            if self.widget(i) is not keeper:
                self.close_tab(i)

    def close_to_right(self, index: int) -> None:
        for i in reversed(range(index + 1, self.count())):
            self.close_tab(i)

    def reopen_closed_tab(self) -> RequestTab | None:
        if not self._closed:
            return None
        spec, name, item_id = self._closed.pop()
        tab = self.new_request_tab()
        tab.load_spec(spec, name, item_id)
        return tab

    def duplicate_tab(self, index: int) -> RequestTab | None:
        widget = self.widget(index)
        if not isinstance(widget, RequestTab):
            return None
        tab = self.new_request_tab()
        tab.load_spec(widget.spec(), f"{widget.name} copy" if widget.name else "", None)
        return tab

    def tool_tab_for_kind(self, kind: str) -> ToolTab | None:
        for i in range(self.count()):
            w = self.widget(i)
            if isinstance(w, ToolTab) and getattr(w, "tool_kind", None) == kind:
                return w
        return None

    def _tab_menu(self, pos) -> None:
        index = self.tabBar().tabAt(pos)
        if index < 0:
            return
        menu = QMenu(self)
        menu.addAction("Close", lambda: self.close_tab(index))
        menu.addAction("Close Others", lambda: self.close_others(index)).setEnabled(self.count() > 1)
        menu.addAction("Close to the Right", lambda: self.close_to_right(index)).setEnabled(index < self.count() - 1)
        menu.addSeparator()
        dup = menu.addAction("Duplicate", lambda: self.duplicate_tab(index))
        dup.setEnabled(isinstance(self.widget(index), RequestTab))
        menu.addAction("Reopen Closed Tab", self.reopen_closed_tab).setEnabled(bool(self._closed))
        menu.exec(self.tabBar().mapToGlobal(pos))

    # -- session snapshot (ids and tool kinds only: no request bodies, headers or secrets) ----
    def snapshot(self) -> dict:
        tabs = []
        for i in range(self.count()):
            w = self.widget(i)
            if isinstance(w, RequestTab) and w.item_id is not None:
                tabs.append({"type": "item", "id": w.item_id})
            elif isinstance(w, ToolTab) and getattr(w, "tool_kind", None):
                tabs.append({"type": "tool", "kind": w.tool_kind})
        return {"tabs": tabs, "current": self.currentIndex()}
