"""Workspace tool tabs: SOQL Editor, REST API Explorer and Apex REST Explorer.

Tabs never touch the network themselves; they hand a ``RequestSpec`` to the controller's ``run_spec``
(which resolves variables, attaches the org session safely, runs off the UI thread and records history).
"""

from __future__ import annotations

import json
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QFontDatabase
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from app.config import HTTP_METHODS
from services import salesforce_api as sf
from services.request_service import RequestSpec, ResponseData
from ui.highlighter import SoqlHighlighter
from ui.key_value_table import KeyValueTable
from ui.query_builder import QueryBuilder
from ui.response_viewer import ResponseViewer
from app.themes import fg


def _mono(widget: QWidget) -> None:
    widget.setFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))


class ToolTab(QWidget):
    """Base: knows the controller and offers ``run()`` (Ctrl/Cmd+Enter) and ``cancel()``."""

    title_changed = Signal(str)
    open_as_request = Signal(object, str)  # RequestSpec, suggested name

    def __init__(self, controller, parent=None) -> None:
        super().__init__(parent)
        self._controller = controller

    def run(self) -> None:  # pragma: no cover - overridden
        raise NotImplementedError

    def cancel(self) -> None:
        if self._controller is not None:
            self._controller.cancel_owner(self)

    def _start(self, spec: RequestSpec, ok, err) -> bool:
        return self._controller.run_spec(self, spec, ok, err)


# ---------------------------------------------------------------------------------
class SoqlTab(ToolTab):
    def __init__(self, controller, parent=None) -> None:
        super().__init__(controller, parent)
        self._result = sf.QueryResult()
        self._last_spec: RequestSpec | None = None

        self.editor = QPlainTextEdit()
        self.editor.setObjectName("SoqlEditor")
        self.editor.setPlaceholderText("SELECT Id, Name FROM Account WHERE CreatedDate = TODAY LIMIT 100")
        self.editor.setTabChangesFocus(True)
        _mono(self.editor)
        self._highlighter = SoqlHighlighter(self.editor.document())

        self.tooling = QCheckBox("Tooling API")
        self.deleted = QCheckBox("Include deleted (queryAll)")
        self.run_button = QPushButton("Run")
        self.run_button.setObjectName("SendButton")
        self.run_button.setToolTip("Run query (Ctrl/Cmd+Enter)")
        self.more_button = QPushButton("Load More")
        self.more_button.setEnabled(False)
        self.export_button = QPushButton("Export CSV…")
        self.export_button.setEnabled(False)
        self.request_button = QPushButton("Open as Request")
        self.status = QLabel("Write a SOQL query and press Run.")
        self.status.setObjectName("PanelHint")
        self.status.setWordWrap(True)

        bar = QHBoxLayout()
        for w in (self.run_button, self.tooling, self.deleted):
            bar.addWidget(w)
        bar.addStretch(1)
        for w in (self.more_button, self.export_button, self.request_button):
            bar.addWidget(w)

        self.builder = QueryBuilder(controller, tooling=lambda: self.tooling.isChecked())
        self.builder.query_changed.connect(self.editor.setPlainText)
        self.builder.message.connect(self._builder_message)
        self.tooling.toggled.connect(lambda _on: self.builder.reset_for_mode())

        self.table = QTableWidget(0, 0)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().setDefaultSectionSize(26)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.raw = ResponseViewer()
        self.results = QTabWidget()
        self.results.addTab(self.table, "Results")
        self.results.addTab(self.raw, "Raw response")

        split = QSplitter(Qt.Orientation.Vertical)
        split.addWidget(self.editor)
        split.addWidget(self.results)
        split.setStretchFactor(0, 1)
        split.setStretchFactor(1, 3)
        split.setChildrenCollapsible(False)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 8)
        layout.addWidget(self.builder)
        layout.addLayout(bar)
        layout.addWidget(split, 1)
        layout.addWidget(self.status)

        self.run_button.clicked.connect(self._on_button)
        self.more_button.clicked.connect(self._load_more)
        self.export_button.clicked.connect(self.export_csv)
        self.request_button.clicked.connect(self._open_request)

    # -- actions -------------------------------------------------------------------
    def tab_title(self) -> str:
        return "SOQL Query"

    def _on_button(self) -> None:
        if self._controller.is_running(self):
            self.cancel()
        else:
            self.run()

    def _builder_message(self, text: str) -> None:
        self.status.setStyleSheet("")
        self.status.setText(text)

    def _set_busy(self, busy: bool) -> None:
        self.run_button.setText("Cancel" if busy else "Run")
        self.editor.setReadOnly(busy)
        self.tooling.setEnabled(not busy)
        self.deleted.setEnabled(not busy)
        if busy:
            self.more_button.setEnabled(False)

    def _spec(self) -> RequestSpec:
        return sf.soql_spec(self.editor.toPlainText(), self.tooling.isChecked(), self.deleted.isChecked())

    def run(self) -> None:
        if self._controller.is_running(self):
            return
        try:
            spec = self._spec()
        except ValueError as exc:
            self._error(str(exc))
            return
        self._last_spec = spec
        self._result = sf.QueryResult()
        self._execute(spec, append=False)

    def _load_more(self) -> None:
        if self._controller.is_running(self) or not self._result.next_url:
            return
        try:
            spec = sf.next_page_spec(self._result.next_url)
        except ValueError as exc:
            self._error(str(exc))
            return
        self._execute(spec, append=True)

    def _execute(self, spec: RequestSpec, append: bool) -> None:
        self.status.setText("Running…")
        self.status.setStyleSheet("")
        started = self._controller.run_spec(
            self, spec, lambda r: self._on_response(r, append), self._error
        )
        if started:
            self._set_busy(True)

    def _on_response(self, resp: ResponseData, append: bool) -> None:
        self._set_busy(False)
        self.raw.show_response(resp)
        if resp.status_code != 200:
            self._error(sf.api_error_message(resp.text(), resp.status_code))
            return
        try:
            page = sf.parse_query(resp.text())
        except ValueError as exc:
            self._error(str(exc))
            return
        if append:
            self._result.extend(page)
        else:
            self._result = page
        truncated = len(self._result.rows) >= sf.MAX_ROWS
        if truncated:
            self._result.rows = self._result.rows[: sf.MAX_ROWS]
            self._result.next_url = ""
        self._fill_table()
        self.more_button.setEnabled(bool(self._result.next_url) and not self._result.done)
        self.export_button.setEnabled(bool(self._result.rows))
        note = f" (capped at {sf.MAX_ROWS:,} rows)" if truncated else ""
        more = " — more available" if self._result.next_url else ""
        self.status.setStyleSheet("")
        self.status.setText(
            f"{len(self._result.rows):,} of {self._result.total_size:,} rows · {resp.elapsed_ms:.0f} ms{note}{more}"
        )

    def _error(self, message: str) -> None:
        self._set_busy(False)
        self.status.setStyleSheet(f"color: {fg('#ff6b6b')};")
        self.status.setText(message)

    def _fill_table(self) -> None:
        r = self._result
        t = self.table
        t.setUpdatesEnabled(False)
        t.clear()
        t.setColumnCount(len(r.columns))
        t.setHorizontalHeaderLabels(r.columns)
        t.setRowCount(len(r.rows))
        for i, row in enumerate(r.rows):
            for j, v in enumerate(row):
                t.setItem(i, j, QTableWidgetItem(v))
        t.resizeColumnsToContents()
        for j in range(t.columnCount()):
            t.setColumnWidth(j, min(t.columnWidth(j), 320))
        t.setUpdatesEnabled(True)

    def export_csv(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "Export CSV", "query-results.csv", "CSV (*.csv)")
        if path:
            self.write_csv(Path(path))

    def write_csv(self, path: Path) -> None:
        try:
            path.write_text(sf.to_csv(self._result.columns, self._result.rows), encoding="utf-8", newline="")
        except OSError as exc:
            QMessageBox.warning(self, "Export failed", str(exc))

    def _open_request(self) -> None:
        try:
            self.open_as_request.emit(self._spec(), "SOQL query")
        except ValueError as exc:
            self._error(str(exc))


# ---------------------------------------------------------------------------------
class EndpointTab(ToolTab):
    """REST API Explorer (``mode='rest'``) and Apex REST Explorer (``mode='apex'``)."""

    def __init__(self, controller, mode: str = "rest", parent=None) -> None:
        super().__init__(controller, parent)
        self.mode = mode
        self._base = "/services/data/{{api_version}}" + ("/tooling" if mode == "tooling" else "")
        self._objects: list[str] = []
        apex = mode == "apex"

        self.method_combo = QComboBox()
        self.method_combo.setObjectName("MethodCombo")
        self.method_combo.addItems(HTTP_METHODS)
        self.path_input = QLineEdit()
        self.path_input.setObjectName("UrlInput")
        self.path_input.setClearButtonEnabled(True)
        self.path_input.setPlaceholderText(
            "MyService/v1/accounts?limit=5" if apex else "/services/data/{{api_version}}/sobjects/Account/describe"
        )
        prefix = QLabel("…/services/apexrest/") if apex else QLabel("{{instance_url}}")
        prefix.setObjectName("PanelHint")
        self.send_button = QPushButton("Send")
        self.send_button.setObjectName("SendButton")
        self.request_button = QPushButton("Open as Request")

        url_bar = QHBoxLayout()
        url_bar.addWidget(self.method_combo)
        url_bar.addWidget(prefix)
        url_bar.addWidget(self.path_input, 1)
        url_bar.addSpacing(8)
        url_bar.addWidget(self.send_button)
        url_bar.addWidget(self.request_button)

        self.body = QPlainTextEdit()
        self.body.setPlaceholderText('{"Name": "Acme"}  (JSON; sent for POST/PUT/PATCH/DELETE)')
        _mono(self.body)
        self.params = KeyValueTable()
        self.headers = KeyValueTable()
        self.config = QTabWidget()
        self.config.addTab(self.body, "Body")
        self.config.addTab(self.params, "Query Params")
        self.config.addTab(self.headers, "Headers")
        self.response = ResponseViewer()

        right = QSplitter(Qt.Orientation.Vertical)
        right.addWidget(self.config)
        right.addWidget(self.response)
        right.setChildrenCollapsible(False)

        main = QSplitter(Qt.Orientation.Horizontal)
        main.setChildrenCollapsible(False)
        self.presets = QListWidget()
        self.presets.setObjectName("EnvList")
        self.object_filter = QLineEdit()
        self.object_filter.setPlaceholderText("Filter sObjects…")
        self.objects = QListWidget()
        self.objects.setObjectName("EnvList")
        self.load_objects = QPushButton("Load sObjects")
        if not apex:
            side = QWidget()
            sl = QVBoxLayout(side)
            sl.setContentsMargins(0, 0, 0, 0)
            sl.addWidget(QLabel("Common endpoints"))
            sl.addWidget(self.presets, 2)
            sl.addWidget(QLabel("sObjects (click → describe)"))
            sl.addWidget(self.object_filter)
            sl.addWidget(self.objects, 3)
            sl.addWidget(self.load_objects)
            main.addWidget(side)
            for label, method, path in (sf.TOOLING_PRESETS if mode == "tooling" else sf.REST_PRESETS):
                it = QListWidgetItem(label)
                it.setData(Qt.ItemDataRole.UserRole, (method, path))
                self.presets.addItem(it)
        main.addWidget(right)
        main.setStretchFactor(main.count() - 1, 1)
        if not apex:
            main.setSizes([230, 800])

        self.status = QLabel(
            "Calls any /services/apexrest/ endpoint exposed by an @RestResource class in the active org."
            if apex else "Pick an endpoint or type a path, then Send. The active org's session is used."
        )
        self.status.setObjectName("PanelHint")
        self.status.setWordWrap(True)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 8)
        layout.addLayout(url_bar)
        layout.addWidget(main, 1)
        layout.addWidget(self.status)

        self.send_button.clicked.connect(self._on_button)
        self.path_input.returnPressed.connect(self.run)
        self.request_button.clicked.connect(self._open_request)
        self.presets.itemClicked.connect(self._pick_preset)
        self.objects.itemClicked.connect(self._pick_object)
        self.load_objects.clicked.connect(self._load_objects)
        self.object_filter.textChanged.connect(self._filter_objects)
        self.path_input.textChanged.connect(lambda _: self.title_changed.emit(self.tab_title()))

    def tab_title(self) -> str:
        base = {"apex": "Apex REST", "tooling": "Tooling API"}.get(self.mode, "REST Explorer")
        path = self.path_input.text().strip().split("?")[0].rstrip("/").rsplit("/", 1)[-1]
        return f"{base}: {path}" if path else base

    # -- spec ------------------------------------------------------------------------
    def spec(self) -> RequestSpec:
        raw = self.path_input.text().strip()
        if not raw:
            raise ValueError("Enter a path first.")
        path = sf.apex_rest_path(raw) if self.mode == "apex" else raw
        method = self.method_combo.currentText()
        body = self.body.toPlainText() if method != "GET" else ""
        if body.strip():
            try:
                json.loads(body)
            except ValueError as exc:
                raise ValueError(f"Body is not valid JSON: {exc}") from exc
        return sf.endpoint_spec(method, path, body, self.params.rows(), self.headers.rows())

    # -- actions ---------------------------------------------------------------------
    def _on_button(self) -> None:
        if self._controller.is_running(self):
            self.cancel()
        else:
            self.run()

    def run(self) -> None:
        if self._controller.is_running(self):
            return
        try:
            spec = self.spec()
        except ValueError as exc:
            self.response.show_error(str(exc))
            return
        self.response.show_error("Sending…")
        if self._controller.run_spec(self, spec, self._on_response, self._on_error):
            self.send_button.setText("Cancel")

    def _on_response(self, resp: ResponseData) -> None:
        self.send_button.setText("Send")
        self.response.show_response(resp)
        self.status.setText(f"{resp.status_code} {resp.reason} · {resp.elapsed_ms:.0f} ms")

    def _on_error(self, message: str) -> None:
        self.send_button.setText("Send")
        self.response.show_error(message)
        self.status.setText(message)

    def _open_request(self) -> None:
        try:
            self.open_as_request.emit(self.spec(), self.tab_title())
        except ValueError as exc:
            self.status.setText(str(exc))

    def _pick_preset(self, item: QListWidgetItem) -> None:
        method, path = item.data(Qt.ItemDataRole.UserRole)
        self.method_combo.setCurrentText(method)
        self.path_input.setText(path)
        self.run()

    def _pick_object(self, item: QListWidgetItem) -> None:
        self.method_combo.setCurrentText("GET")
        self.path_input.setText(f"{self._base}/sobjects/{item.text()}/describe")
        self.run()

    def _load_objects(self) -> None:
        spec = sf.endpoint_spec("GET", f"{self._base}/sobjects")
        self.status.setText("Loading sObjects…")
        self._controller.run_spec(self.objects, spec, self._fill_objects, self._on_error)

    def _fill_objects(self, resp: ResponseData) -> None:
        try:
            names = sorted(o["name"] for o in json.loads(resp.text())["sobjects"])
        except (ValueError, KeyError, TypeError):
            self.status.setText(sf.api_error_message(resp.text(), resp.status_code))
            return
        self._objects = names
        self._filter_objects()
        self.status.setText(f"{len(names)} sObjects loaded.")

    def _filter_objects(self) -> None:
        needle = self.object_filter.text().strip().lower()
        self.objects.clear()
        self.objects.addItems([n for n in self._objects if needle in n.lower()])
