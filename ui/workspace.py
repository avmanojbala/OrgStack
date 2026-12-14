"""Main workspace: closable, multi-tab request area."""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QTabWidget, QToolButton

from services.request_service import RequestSpec
from ui.request_tab import RequestTab
from ui.tool_tabs import ToolTab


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

        new_button = QToolButton()
        new_button.setObjectName("NewTabButton")
        new_button.setText("+")
        new_button.setToolTip("New request (Ctrl/Cmd+T)")
        new_button.clicked.connect(self.new_request_tab)
        self.setCornerWidget(new_button)

        self.new_request_tab()

    def new_request_tab(self) -> RequestTab:
        tab = RequestTab()
        index = self.addTab(tab, tab.tab_title())
        self.setCurrentIndex(index)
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
            self.setTabToolTip(index, title)
