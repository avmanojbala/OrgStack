"""Collapsible Console at the bottom of the window: every request and response, newest first."""

from __future__ import annotations

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QFontDatabase
from PySide6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QToolButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from app.themes import fg
from services import console_log as cl
from services.console_log import ConsoleEntry
from services.request_service import PreparedRequest, ResponseData

_ENTRY_ROLE = Qt.ItemDataRole.UserRole
_TEXT_ROLE = Qt.ItemDataRole.UserRole + 1


class ConsoleLog(QObject):
    """Session-only store shared by the request controller (writer) and the panel (reader)."""

    changed = Signal()

    def __init__(self) -> None:
        super().__init__()
        self.entries: list[ConsoleEntry] = []

    def start(self, req: PreparedRequest, org: str = "") -> ConsoleEntry:
        entry = cl.request_entry(req, org)
        self.entries.append(entry)
        del self.entries[: -cl.MAX_ENTRIES]
        self.changed.emit()
        return entry

    def succeed(self, entry: ConsoleEntry | None, resp: ResponseData) -> None:
        if entry is not None:
            cl.finish_ok(entry, resp)
            self.changed.emit()

    def fail(self, entry: ConsoleEntry | None, message: str) -> None:
        if entry is not None:
            cl.finish_error(entry, message)
            self.changed.emit()

    def clear(self) -> None:
        self.entries.clear()
        self.changed.emit()


def _status_colour(entry: ConsoleEntry) -> str:
    if entry.pending:
        return fg("#8b949e")
    if entry.error or entry.status is None or entry.status >= 400:
        return fg("#ff6b6b")
    if entry.status >= 300:
        return fg("#e5a50a")
    return fg("#3fb950")


class ConsolePanel(QWidget):
    expanded_changed = Signal(bool)

    def __init__(self, log: ConsoleLog, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("ConsolePanel")
        self._log = log
        self._expanded = False

        self.toggle = QToolButton()
        self.toggle.setObjectName("ConsoleToggle")
        self.toggle.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        self.toggle.setToolTip("Show or hide the console (Ctrl+`)")
        self.toggle.clicked.connect(lambda: self.set_expanded(not self._expanded))
        self.count = QLabel("")
        self.count.setObjectName("ConsoleCount")
        self.copy_button = QPushButton("Copy")
        self.copy_button.setToolTip("Copy the selected entry's text to the clipboard")
        self.copy_button.clicked.connect(self._copy)
        self.clear_button = QPushButton("Clear")
        self.clear_button.setToolTip("Remove all console entries")
        self.clear_button.clicked.connect(self._log.clear)

        header = QWidget()
        header.setObjectName("ConsoleHeader")
        header.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        hl = QHBoxLayout(header)
        hl.setContentsMargins(8, 3, 8, 3)
        hl.addWidget(self.toggle)
        hl.addWidget(self.count)
        hl.addStretch(1)
        hl.addWidget(self.copy_button)
        hl.addWidget(self.clear_button)
        self.header = header

        self.tree = QTreeWidget()
        self.tree.setObjectName("ConsoleTree")
        self.tree.setHeaderHidden(True)
        self.tree.setUniformRowHeights(False)
        self.tree.setRootIsDecorated(True)
        self.tree.itemExpanded.connect(self._on_expanded)
        self.empty = QLabel("No requests yet. Send a request and its headers, payload and response will show up here.")
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty.setObjectName("ConsoleEmpty")

        self.body = QWidget()
        bl = QVBoxLayout(self.body)
        bl.setContentsMargins(0, 0, 0, 0)
        bl.setSpacing(0)
        bl.addWidget(self.tree, 1)
        bl.addWidget(self.empty, 1)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(header)
        lay.addWidget(self.body, 1)

        self._log.changed.connect(self.refresh)
        self.set_expanded(False)
        self.refresh()

    # -- collapse / expand ---------------------------------------------------
    def is_expanded(self) -> bool:
        return self._expanded

    def set_expanded(self, expanded: bool) -> None:
        self._expanded = expanded
        self.body.setVisible(expanded)
        self.toggle.setText(("▾ " if expanded else "▸ ") + "Console")
        self.expanded_changed.emit(expanded)

    def collapsed_height(self) -> int:
        return self.header.sizeHint().height()

    # -- content -------------------------------------------------------------
    def refresh(self) -> None:
        entries = self._log.entries
        n = len(entries)
        self.count.setText(f"{n} request{'s' if n != 1 else ''}" if n else "")
        self.empty.setVisible(n == 0)
        self.tree.setVisible(n > 0)
        self.clear_button.setEnabled(n > 0)
        # Remember which entries were open so a live update does not collapse what the user is reading.
        open_ids = {
            self.tree.topLevelItem(i).data(0, _ENTRY_ROLE)
            for i in range(self.tree.topLevelItemCount())
            if self.tree.topLevelItem(i).isExpanded()
        }
        self.tree.setUpdatesEnabled(False)
        self.tree.clear()
        for entry in reversed(entries):  # newest first
            item = self._entry_item(entry)
            self.tree.addTopLevelItem(item)
            if entry.id in open_ids:
                item.setExpanded(True)
        self.tree.setUpdatesEnabled(True)

    def _entry_item(self, e: ConsoleEntry) -> QTreeWidgetItem:
        if e.pending:
            result = "Sending…"
        elif e.error:
            result = f"Failed: {e.error}"
        else:
            result = f"{e.status} {e.reason}  ·  {e.elapsed_ms:.0f} ms  ·  {e.size:,} B"
        org = f"  [{e.org}]" if e.org else ""
        item = QTreeWidgetItem([f"{e.time}   {e.method:<7} {e.path}{org}   —   {result}"])
        item.setData(0, _ENTRY_ROLE, e.id)
        item.setForeground(0, QBrush(QColor(_status_colour(e))))
        f = item.font(0)
        f.setBold(True)
        item.setFont(0, f)
        req = QTreeWidgetItem(["Request"])
        req.addChild(self._section(f"Headers ({len(e.request_headers)})", _headers_text(e.request_headers)))
        req.addChild(self._section("Payload / Body", e.request_body, empty="(no body)"))
        item.addChild(req)
        res = QTreeWidgetItem(["Response" if not e.error else "Response (none)"])
        if e.pending:
            res.setText(0, "Response (waiting…)")
        elif not e.error:
            res.addChild(self._section(f"Headers ({len(e.response_headers)})", _headers_text(e.response_headers)))
            res.addChild(self._section("Body", e.response_body, empty="(empty body)"))
        item.addChild(res)
        return item

    def _section(self, title: str, text: str, empty: str = "(none)") -> QTreeWidgetItem:
        sec = QTreeWidgetItem([title])
        holder = QTreeWidgetItem([""])
        holder.setData(0, _TEXT_ROLE, text or empty)
        sec.addChild(holder)
        return sec

    def _on_expanded(self, item: QTreeWidgetItem) -> None:
        """Create the (potentially large) text view only when a section is first opened."""
        for i in range(item.childCount()):
            holder = item.child(i)
            text = holder.data(0, _TEXT_ROLE)
            if text is None or self.tree.itemWidget(holder, 0) is not None:
                continue
            box = QPlainTextEdit(text)
            box.setReadOnly(True)
            box.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
            box.setFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))
            lines = min(text.count("\n") + 1, 14)
            box.setFixedHeight(lines * box.fontMetrics().lineSpacing() + 18)
            self.tree.setItemWidget(holder, 0, box)
            holder.setSizeHint(0, box.sizeHint().expandedTo(box.minimumSize()))
            holder.setFirstColumnSpanned(True)

    # -- copy ----------------------------------------------------------------
    def _copy(self) -> None:
        item = self.tree.currentItem()
        while item is not None and item.parent() is not None:
            item = item.parent()
        if item is None:
            return
        e = next((x for x in self._log.entries if x.id == item.data(0, _ENTRY_ROLE)), None)
        if e is not None:
            QApplication.clipboard().setText(entry_text(e))


def _headers_text(headers: list[tuple[str, str]]) -> str:
    return "\n".join(f"{k}: {v}" for k, v in headers)


def entry_text(e: ConsoleEntry) -> str:
    out = [f"{e.method} {e.url}", "", "Request headers:", _headers_text(e.request_headers), "", "Request body:", e.request_body or "(none)", ""]
    if e.error:
        out += [f"Error: {e.error}"]
    elif not e.pending:
        out += [f"Response: {e.status} {e.reason} ({e.elapsed_ms:.0f} ms)", "", "Response headers:",
                _headers_text(e.response_headers), "", "Response body:", e.response_body or "(empty)"]
    return "\n".join(out)
