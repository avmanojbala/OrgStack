"""Response viewer: status strip, body (Pretty/Raw/Preview, search, copy, save), headers, cookies."""

from __future__ import annotations

import json
from pathlib import Path

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QColor, QGuiApplication, QPixmap, QTextCharFormat, QTextCursor, QTextDocument
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QTreeWidget,
    QTreeWidgetItem,
    QTabWidget,
    QTextBrowser,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from services import response_format as fmt
from services.request_service import ResponseData
from ui.highlighter import BodyHighlighter
from ui.key_value_table import KeyValueTable
from app.themes import fg, is_light

DISPLAY_LIMIT = 5 * 1024 * 1024


class _SafeBrowser(QTextBrowser):
    """HTML preview that never follows links or fetches external resources."""

    def __init__(self) -> None:
        super().__init__()
        self.setOpenLinks(False)
        self.setOpenExternalLinks(False)

    def loadResource(self, _type, _url):  # noqa: N802 - Qt override
        return None


def _ro_table(headers: list[str]) -> KeyValueTable:
    t = KeyValueTable()
    t.setHorizontalHeaderLabels(headers)
    t.setColumnHidden(0, True)
    t.setEditTriggers(t.EditTrigger.NoEditTriggers)
    return t


EMPTY_HINT = "Response will appear here\nEnter a URL, then press Send (Ctrl/Cmd+Enter)"


class ResponseViewer(QWidget):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._last: ResponseData | None = None
        self._kind = fmt.TEXT
        self._text = ""

        # -- status strip
        self.status_value = self._value("—")
        self.time_value = self._value("—")
        self.size_value = self._value("—")
        bar = QWidget()
        bar.setObjectName("ResponseBar")
        bl = QHBoxLayout(bar)
        bl.setContentsMargins(12, 6, 12, 6)
        bl.setSpacing(8)
        bl.addWidget(QLabel("Response"))
        bl.addStretch(1)
        for caption, value in (("Status:", self.status_value), ("Time:", self.time_value), ("Size:", self.size_value)):
            bl.addWidget(QLabel(caption))
            bl.addWidget(value)
            bl.addSpacing(10)

        # -- body toolbar
        self.view_mode = QComboBox()
        self.view_mode.addItems(["Pretty", "Raw", "Preview", "Tree"])
        self.view_mode.setFixedWidth(100)
        self.wrap_check = QCheckBox("Wrap")
        self.wrap_check.setChecked(True)
        self.find_input = QLineEdit()
        self.find_input.setPlaceholderText("Find in body…")
        self.find_input.setClearButtonEnabled(True)
        self.find_input.setMaximumWidth(220)
        self.find_prev = QPushButton("Prev")
        self.find_next = QPushButton("Next")
        for b in (self.find_prev, self.find_next):
            b.setFixedWidth(56)
        self.find_label = QLabel("")
        self.find_label.setObjectName("PanelHint")
        self.copy_button = QPushButton("Copy")
        self.save_button = QPushButton("Save…")
        tb = QHBoxLayout()
        tb.setSpacing(6)
        for w in (self.view_mode, self.wrap_check, self.find_input, self.find_prev, self.find_next, self.find_label):
            tb.addWidget(w)
        tb.addStretch(1)
        tb.addWidget(self.copy_button)
        tb.addWidget(self.save_button)

        # -- body views
        self.body_view = QPlainTextEdit()
        self.body_view.setReadOnly(True)
        self.highlighter = BodyHighlighter(self.body_view.document())
        self.html_view = _SafeBrowser()
        self.image_label = QLabel()
        self.image_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        image_scroll = QScrollArea()
        image_scroll.setWidgetResizable(True)
        image_scroll.setWidget(self.image_label)
        self.notice = QLabel()
        self.notice.setObjectName("PanelHint")
        self.notice.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.notice.setWordWrap(True)
        self.body_stack = QStackedWidget()
        self.tree_view = QTreeWidget()
        self.tree_view.setHeaderLabels(["Key", "Value"])
        self.tree_view.setUniformRowHeights(True)
        self.tree_view.itemExpanded.connect(self._expand_node)
        for w in (self.body_view, self.html_view, image_scroll, self.notice, self.tree_view):
            self.body_stack.addWidget(w)
        self._image_scroll = image_scroll
        self.truncated_label = QLabel("")
        self.truncated_label.setObjectName("PanelHint")

        body = QWidget()
        bl2 = QVBoxLayout(body)
        bl2.setContentsMargins(12, 8, 12, 8)
        bl2.addLayout(tb)
        bl2.addWidget(self.body_stack, 1)
        bl2.addWidget(self.truncated_label)

        # -- headers / cookies
        self.headers_table = _ro_table(["", "Header", "Value", ""])
        self.headers_table.setColumnHidden(3, True)
        self.cookies_table = _ro_table(["", "Name", "Value", "Attributes"])

        self.tests_table = QTableWidget(0, 3)
        self.tests_table.setHorizontalHeaderLabels(["Result", "Assertion", "Detail"])
        self.tests_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.tests_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.tests_table.verticalHeader().setVisible(False)
        self.tests_table.horizontalHeader().setStretchLastSection(True)
        self.tests_empty = QLabel("No tests defined.\nAdd assertions in the request's Tests tab, e.g.  status == 200")
        self.tests_empty.setObjectName("PanelHint")
        self.tests_empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.tests_stack = QStackedWidget()
        self.tests_stack.addWidget(self.tests_empty)
        self.tests_stack.addWidget(self.tests_table)

        self.tabs = QTabWidget()
        self.tabs.setObjectName("RequestTabs")
        self.tabs.setDocumentMode(True)
        self.tabs.addTab(body, "Body")
        self.tabs.addTab(self.headers_table, "Headers")
        self.tabs.addTab(self.cookies_table, "Cookies")
        self.tabs.addTab(self.tests_stack, "Test Results")

        self.placeholder = QLabel(EMPTY_HINT)
        self.placeholder.setObjectName("ResponsePlaceholder")
        self.placeholder.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.placeholder.setWordWrap(True)
        self._stack = QStackedWidget()
        self._stack.addWidget(self.placeholder)
        self._stack.addWidget(self.tabs)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(bar)
        layout.addWidget(self._stack, 1)

        self.view_mode.currentTextChanged.connect(lambda _: self._render_body())
        self.wrap_check.toggled.connect(self._apply_wrap)
        self.find_input.textChanged.connect(lambda _: self._find(first=True))
        self.find_input.returnPressed.connect(lambda: self._find())
        self.find_next.clicked.connect(lambda: self._find())
        self.find_prev.clicked.connect(lambda: self._find(backward=True))
        self.copy_button.clicked.connect(self.copy_body)
        self.save_button.clicked.connect(self.save_body)
        self._apply_wrap(True)

    @staticmethod
    def _value(text: str) -> QLabel:
        label = QLabel(text)
        label.setProperty("role", "value")
        return label

    # -- public API ------------------------------------------------------------
    def show_message(self, text: str) -> None:
        self.placeholder.setText(text)
        self._stack.setCurrentWidget(self.placeholder)

    def show_error(self, message: str) -> None:
        self._last = None
        self.status_value.setText("—")
        self.status_value.setStyleSheet("")
        self.time_value.setText("—")
        self.size_value.setText("—")
        self.show_message(message)

    def show_response(self, resp: ResponseData) -> None:
        self._last = resp
        self._kind = fmt.detect_kind(resp)
        self.status_value.setText(f"{resp.status_code} {resp.reason}".strip())
        self.status_value.setStyleSheet(f"color: {fg(_status_color(resp.status_code))};")
        self.time_value.setText(f"{resp.elapsed_ms:.0f} ms")
        self.size_value.setText(_human_size(resp.size))
        self._fill_headers(resp)
        self._fill_cookies(resp)
        self.set_test_results([])
        self.tabs.setTabText(1, f"Headers ({len(resp.headers)})")
        n = self.cookies_table.rowCount()
        self.tabs.setTabText(2, f"Cookies ({n})" if n else "Cookies")
        self.view_mode.blockSignals(True)
        self.view_mode.setCurrentText("Preview" if self._kind in (fmt.IMAGE,) else "Pretty")
        self.view_mode.blockSignals(False)
        self._render_body()
        self._stack.setCurrentWidget(self.tabs)

    def set_test_results(self, results) -> None:
        t = self.tests_table
        t.setRowCount(0)
        for r in results:
            row = t.rowCount()
            t.insertRow(row)
            mark = QTableWidgetItem("PASS" if r.passed else "FAIL")
            mark.setForeground(QColor(fg("#4caf84" if r.passed else "#e5604d")))
            t.setItem(row, 0, mark)
            t.setItem(row, 1, QTableWidgetItem(r.line))
            t.setItem(row, 2, QTableWidgetItem(r.detail))
        t.resizeColumnToContents(0)
        t.setColumnWidth(1, 320)
        self.tests_stack.setCurrentWidget(t if results else self.tests_empty)
        passed = sum(1 for r in results if r.passed)
        self.tabs.setTabText(3, f"Test Results ({passed}/{len(results)})" if results else "Test Results")

    # -- JSON tree (children are built lazily, so huge bodies stay responsive) ----
    def _tree_label(self, value) -> str:
        if isinstance(value, dict):
            return f"{{{len(value)}}}"
        if isinstance(value, list):
            return f"[{len(value)}]"
        return json.dumps(value, ensure_ascii=False)

    def _add_children(self, parent, value) -> None:
        items = value.items() if isinstance(value, dict) else enumerate(value)
        for k, v in items:
            node = QTreeWidgetItem([str(k), self._tree_label(v)])
            if isinstance(v, (dict, list)) and v:
                node.setData(0, Qt.ItemDataRole.UserRole, v)
                node.addChild(QTreeWidgetItem())  # placeholder so the expander shows
            parent.addChild(node)

    def _expand_node(self, item) -> None:
        value = item.data(0, Qt.ItemDataRole.UserRole)
        if value is None or item.childCount() != 1 or item.child(0).text(0):
            return
        item.takeChild(0)
        self._add_children(item, value)

    def _fill_tree(self, text: str) -> bool:
        try:
            data = json.loads(text)
        except ValueError:
            return False
        tree = self.tree_view
        tree.clear()
        root = QTreeWidgetItem(["(root)", self._tree_label(data)])
        tree.addTopLevelItem(root)
        if isinstance(data, (dict, list)):
            self._add_children(root, data)
        root.setExpanded(True)
        tree.resizeColumnToContents(0)
        return True

    def body_text(self) -> str:
        return self._text

    # -- rendering --------------------------------------------------------------
    def _fill_headers(self, resp: ResponseData) -> None:
        t = self.headers_table
        t.blockSignals(True)
        t.setRowCount(0)
        for name, value in resp.headers:
            row = t.rowCount()
            t.insertRow(row)
            t.setItem(row, 1, QTableWidgetItem(name))
            t.setItem(row, 2, QTableWidgetItem(fmt.masked_header_value(name, value)))
        t.blockSignals(False)

    def _fill_cookies(self, resp: ResponseData) -> None:
        t = self.cookies_table
        t.blockSignals(True)
        t.setRowCount(0)
        for c in fmt.parse_cookies(resp):
            row = t.rowCount()
            t.insertRow(row)
            t.setItem(row, 1, QTableWidgetItem(c.name))
            t.setItem(row, 2, QTableWidgetItem(c.value))
            t.setItem(row, 3, QTableWidgetItem(c.attributes))
        t.blockSignals(False)

    def _render_body(self) -> None:
        resp = self._last
        self.truncated_label.setText("")
        self.find_label.setText("")
        if resp is None:
            return
        mode, kind = self.view_mode.currentText(), self._kind
        has_text = kind not in (fmt.BINARY, fmt.IMAGE)
        for w in (self.view_mode, self.find_input, self.find_prev, self.find_next, self.wrap_check, self.copy_button):
            w.setEnabled(has_text or w is self.view_mode)
        self.save_button.setEnabled(True)

        if not resp.body:
            self._text = ""
            self.notice.setText("(empty response body)")
            self.body_stack.setCurrentWidget(self.notice)
            return
        if kind == fmt.IMAGE:
            pix = QPixmap()
            if pix.loadFromData(resp.body):
                self.image_label.setPixmap(pix)
                self.body_stack.setCurrentWidget(self._image_scroll)
                return
            kind = fmt.BINARY
        if kind == fmt.BINARY:
            self._text = ""
            self.notice.setText(f"Binary response ({_human_size(resp.size)}, {fmt.content_type(resp) or 'unknown type'}).\nUse Save… to write it to a file.")
            self.body_stack.setCurrentWidget(self.notice)
            return

        raw = resp.text()
        shown = raw if len(raw) <= DISPLAY_LIMIT else raw[:DISPLAY_LIMIT]
        if len(raw) > DISPLAY_LIMIT:
            self.truncated_label.setText(f"Showing the first {DISPLAY_LIMIT // (1024 * 1024)} MB. Use Save… for the full body.")
        if mode == "Preview" and kind == fmt.HTML:
            self.html_view.setHtml(shown)
            self._text = raw
            self.body_stack.setCurrentWidget(self.html_view)
            return
        if mode == "Tree":
            if kind == fmt.JSON and len(raw) <= DISPLAY_LIMIT and self._fill_tree(raw):
                self._text = fmt.pretty(shown, kind)
                self.body_stack.setCurrentWidget(self.tree_view)
                return
            self.truncated_label.setText("Tree view needs a valid JSON body; showing Pretty instead.")
            mode = "Pretty"
        text = fmt.pretty(shown, kind) if mode in ("Pretty", "Preview") else shown
        self._text = text
        self.body_view.setPlainText(text)
        self.highlighter.set_kind(kind if len(text) <= fmt.HIGHLIGHT_LIMIT else None)
        self.body_stack.setCurrentWidget(self.body_view)
        if self.find_input.text():
            self._find(first=True)

    def _apply_wrap(self, on: bool) -> None:
        self.body_view.setLineWrapMode(
            QPlainTextEdit.LineWrapMode.WidgetWidth if on else QPlainTextEdit.LineWrapMode.NoWrap
        )

    # -- search -------------------------------------------------------------------
    def _find(self, first: bool = False, backward: bool = False) -> None:
        needle = self.find_input.text()
        view = self.body_view
        if not needle or self.body_stack.currentWidget() is not view:
            view.setExtraSelections([])
            self.find_label.setText("")
            return
        flags = QTextDocument.FindFlag(0)
        if backward:
            flags |= QTextDocument.FindFlag.FindBackward
        if first:
            view.moveCursor(QTextCursor.MoveOperation.Start)
        if not view.find(needle, flags):  # wrap around
            view.moveCursor(QTextCursor.MoveOperation.End if backward else QTextCursor.MoveOperation.Start)
            view.find(needle, flags)
        total = self._text.lower().count(needle.lower())
        self.find_label.setText(f"{total} match{'es' if total != 1 else ''}" if total else "no matches")
        # highlight all matches
        sels, doc = [], view.document()
        hl = QTextCharFormat()
        hl.setBackground(QColor("#ffe58f" if is_light() else "#5b4a12"))
        cur = doc.find(needle, 0)
        while not cur.isNull() and len(sels) < 500:
            s = QTextEdit.ExtraSelection()
            s.cursor, s.format = cur, hl
            sels.append(s)
            cur = doc.find(needle, cur)
        view.setExtraSelections(sels)

    # -- copy / save ------------------------------------------------------------------
    def copy_body(self) -> None:
        QGuiApplication.clipboard().setText(self._text)

    def save_body(self) -> None:
        if self._last is None:
            return
        path, _ = QFileDialog.getSaveFileName(self, "Save response body", fmt.suggested_filename(self._last))
        if path:
            self.write_body(Path(path))

    def write_body(self, path: Path) -> None:
        """Write the exact response bytes (not the pretty-printed text)."""
        if self._last is None:
            return
        try:
            path.write_bytes(self._last.body)
        except OSError as exc:
            QMessageBox.warning(self, "Save failed", f"Could not write file: {exc.strerror or exc.__class__.__name__}")


def _status_color(code: int) -> str:
    if code < 300:
        return "#3fb950"
    if code < 400:
        return "#d29922"
    return "#f85149"


def _human_size(n: int) -> str:
    if n < 1024:
        return f"{n} B"
    if n < 1024 * 1024:
        return f"{n / 1024:.1f} KB"
    return f"{n / (1024 * 1024):.1f} MB"
