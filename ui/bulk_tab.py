"""Bulk API 2.0 tab: ingest (insert/update/upsert/delete/hardDelete from CSV) and query jobs."""

from __future__ import annotations

import csv
import io
import json
from pathlib import Path

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QFileDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QMessageBox,
    QPlainTextEdit, QPushButton, QTableWidget, QTableWidgetItem, QTabWidget, QVBoxLayout, QWidget,
)

from services import bulk
from services import salesforce_api as sf
from services.request_service import ResponseData
from ui.highlighter import SoqlHighlighter
from ui.tool_tabs import ToolTab, _mono

MAX_PAGES = 200
MAX_RESULT_CHARS = 100 * 1024 * 1024
PREVIEW_ROWS = 1000


def _locator(resp: ResponseData) -> str:
    for k, v in resp.headers:
        if k.lower() == "sforce-locator":
            return "" if v.strip().lower() == "null" else v.strip()
    return ""


class BulkTab(ToolTab):
    poll_ms = 2000

    def __init__(self, controller, parent=None) -> None:
        super().__init__(controller, parent)
        self._active = False
        self._kind = ""
        self._job_id = ""
        self._csv = ""
        self._pages: list[str] = []
        self._page_count = 0
        self._result_text = ""

        # -- ingest page
        self.object_input = QLineEdit()
        self.object_input.setPlaceholderText("Account")
        self.op_combo = QComboBox()
        self.op_combo.addItems(bulk.OPERATIONS)
        self.ext_input = QLineEdit()
        self.ext_input.setPlaceholderText("External_Id__c (upsert only)")
        self.load_button = QPushButton("Load CSV…")
        self.csv_edit = QPlainTextEdit()
        self.csv_edit.setPlaceholderText("Paste CSV here (first row = field names) or use Load CSV…")
        _mono(self.csv_edit)
        self.save_success = QPushButton("Save Successful…")
        self.save_failed = QPushButton("Save Failed…")
        self.save_unprocessed = QPushButton("Save Unprocessed…")
        ingest = QWidget()
        form = QFormLayout()
        form.addRow("Object", self.object_input)
        form.addRow("Operation", self.op_combo)
        form.addRow("External id", self.ext_input)
        il = QVBoxLayout(ingest)
        il.addLayout(form)
        il.addWidget(self.load_button)
        il.addWidget(self.csv_edit, 1)
        rb = QHBoxLayout()
        for b in (self.save_success, self.save_failed, self.save_unprocessed):
            b.setEnabled(False)
            rb.addWidget(b)
        rb.addStretch(1)
        il.addLayout(rb)

        # -- query page
        self.soql_edit = QPlainTextEdit()
        self.soql_edit.setPlaceholderText("SELECT Id, Name FROM Account")
        _mono(self.soql_edit)
        self.soql_hl = SoqlHighlighter(self.soql_edit.document())
        self.all_check = QCheckBox("Include deleted (queryAll)")
        self.table = QTableWidget(0, 0)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.save_query = QPushButton("Save Results CSV…")
        self.save_query.setEnabled(False)
        query = QWidget()
        ql = QVBoxLayout(query)
        ql.addWidget(self.soql_edit, 1)
        ql.addWidget(self.all_check)
        ql.addWidget(self.table, 2)
        ql.addWidget(self.save_query)

        self.tabs = QTabWidget()
        self.tabs.addTab(ingest, "Ingest (CSV → Salesforce)")
        self.tabs.addTab(query, "Query")

        self.run_button = QPushButton("Run Job")
        self.run_button.setObjectName("SendButton")
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMaximumHeight(130)
        self.status = QLabel("Bulk API 2.0. Jobs run asynchronously; progress is polled every 2 s.")
        self.status.setObjectName("PanelHint")
        self.status.setWordWrap(True)
        top = QHBoxLayout()
        top.addStretch(1)
        top.addWidget(self.run_button)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 12, 12, 8)
        lay.addLayout(top)
        lay.addWidget(self.tabs, 1)
        lay.addWidget(self.log)
        lay.addWidget(self.status)

        self.run_button.clicked.connect(lambda: self.cancel() if self._active else self.run())
        self.load_button.clicked.connect(self._pick_csv)
        self.save_success.clicked.connect(lambda: self.save_ingest_results("successful"))
        self.save_failed.clicked.connect(lambda: self.save_ingest_results("failed"))
        self.save_unprocessed.clicked.connect(lambda: self.save_ingest_results("unprocessed"))
        self.save_query.clicked.connect(lambda: self.save_query_csv())

    def tab_title(self) -> str:
        return "Bulk API"

    # -- helpers ----------------------------------------------------------------------
    def _log(self, text: str) -> None:
        self.log.appendPlainText(text)

    def _confirm(self, text: str) -> bool:
        return QMessageBox.question(self, "Confirm bulk job", text) == QMessageBox.StandardButton.Yes

    def _set_active(self, active: bool) -> None:
        self._active = active
        self.run_button.setText("Cancel" if active else "Run Job")

    def _fail(self, message: str) -> None:
        self._set_active(False)
        self.status.setText(message)
        self._log(f"✗ {message}")

    def _call(self, spec, cb, content: bytes | None = None, owner=None) -> None:
        def guarded(resp: ResponseData) -> None:
            if resp.status_code >= 300:
                self._fail(sf.api_error_message(resp.text(), resp.status_code))
            elif self._active:
                cb(resp)

        if not self._controller.run_spec(owner or self, spec, guarded, self._fail, content):
            if not self._controller.is_running(owner or self):
                self._set_active(False)

    def _later(self, fn) -> None:
        QTimer.singleShot(self.poll_ms, lambda: fn() if self._active else None)

    def _job(self, resp: ResponseData) -> dict | None:
        try:
            return bulk.parse_job(resp.text())
        except ValueError:
            self._fail("Unexpected job response from Salesforce.")
            return None

    # -- run / cancel -----------------------------------------------------------------
    def run(self) -> None:
        if self._active:
            return
        (self._start_ingest if self.tabs.currentIndex() == 0 else self._start_query)()

    def cancel(self) -> None:
        was_active, kind, job = self._active, self._kind, self._job_id
        self._set_active(False)
        self._controller.cancel_owner(self)
        if was_active and job:
            try:
                self._controller.run_spec(("abort", self), bulk.set_state_spec(kind, job, "Aborted"),
                                          lambda r: self._log("Abort requested."), lambda m: self._log(f"Abort failed: {m}"))
            except ValueError:
                pass
        self.status.setText("Cancelled.")

    # -- ingest -----------------------------------------------------------------------
    def _pick_csv(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Load CSV", "", "CSV (*.csv);;All files (*)")
        if path:
            self.load_csv(Path(path))

    def load_csv(self, path: Path) -> None:
        try:
            if path.stat().st_size > bulk.MAX_CSV_BYTES:
                raise ValueError("File is larger than 50 MB.")
            self.csv_edit.setPlainText(path.read_text(encoding="utf-8-sig"))
        except (OSError, UnicodeDecodeError, ValueError) as exc:
            self.status.setText(f"Could not load CSV: {exc}")

    def _start_ingest(self) -> None:
        obj, op = self.object_input.text().strip(), self.op_combo.currentText()
        try:
            create = bulk.ingest_create_spec(obj, op, self.ext_input.text().strip())
            rows, header = bulk.validate_csv(self.csv_edit.toPlainText())
        except ValueError as exc:
            self.status.setText(str(exc))
            return
        warn = "\n\nThis PERMANENTLY deletes records." if op in bulk.DESTRUCTIVE else ""
        if not self._confirm(f"Run Bulk {op} on {rows} row(s) of {obj} in the active org?{warn}"):
            return
        self._csv, self._kind, self._job_id = bulk.normalize_csv(self.csv_edit.toPlainText()), "ingest", ""
        for b in (self.save_success, self.save_failed, self.save_unprocessed):
            b.setEnabled(False)
        self.log.clear()
        self._set_active(True)
        self.status.setText("Creating job…")
        self._call(create, self._ingest_created)

    def _ingest_created(self, resp: ResponseData) -> None:
        job = self._job(resp)
        if job is None:
            return
        self._job_id = str(job["id"])
        self._log(f"Job {self._job_id} created ({job.get('operation')} {job.get('object')}).")
        self.status.setText("Uploading CSV…")
        self._call(bulk.upload_spec(self._job_id), self._ingest_uploaded, content=self._csv.encode("utf-8"))

    def _ingest_uploaded(self, _resp) -> None:
        self._log("CSV uploaded.")
        self._call(bulk.set_state_spec("ingest", self._job_id, "UploadComplete"), self._ingest_closed)

    def _ingest_closed(self, _resp) -> None:
        self._log("Upload complete; waiting for processing…")
        self._later(self._poll)

    def _poll(self) -> None:
        self._call(bulk.status_spec(self._kind, self._job_id), self._polled)

    def _polled(self, resp: ResponseData) -> None:
        job = self._job(resp)
        if job is None:
            return
        state = str(job.get("state"))
        done, failed = job.get("numberRecordsProcessed", 0), job.get("numberRecordsFailed", 0)
        self.status.setText(f"{state} · processed {done} · failed {failed}")
        if state not in bulk.TERMINAL:
            self._later(self._poll)
            return
        self._log(f"Job {state}: processed {done}, failed {failed}." +
                  (f" {job.get('errorMessage')}" if job.get("errorMessage") else ""))
        if self._kind == "ingest":
            self._set_active(False)
            self.save_success.setEnabled(done - failed > 0)
            self.save_failed.setEnabled(failed > 0)
            self.save_unprocessed.setEnabled(state != "JobComplete")
        elif state == "JobComplete":
            self._result_text, self._pages, self._page_count = "", [], 0
            self._fetch_page("")
        else:
            self._fail(f"Query job {state}: {job.get('errorMessage') or 'no details'}")

    def save_ingest_results(self, which: str, path: Path | None = None) -> None:
        if path is None:
            name, _ = QFileDialog.getSaveFileName(self, "Save results", f"{which}-results.csv", "CSV (*.csv)")
            if not name:
                return
            path = Path(name)
        try:
            spec = bulk.ingest_results_spec(self._job_id, which)
        except ValueError as exc:
            self.status.setText(str(exc))
            return

        def write(resp: ResponseData) -> None:
            if resp.status_code >= 300:
                self.status.setText(sf.api_error_message(resp.text(), resp.status_code))
                return
            try:
                path.write_bytes(resp.body)
                self.status.setText(f"Saved {which} results to {path.name}.")
            except OSError as exc:
                self.status.setText(f"Could not save: {exc}")

        self._controller.run_spec(("results", self, which), spec, write, lambda m: self.status.setText(m))

    # -- query ------------------------------------------------------------------------
    def _start_query(self) -> None:
        try:
            create = bulk.query_create_spec(self.soql_edit.toPlainText(), self.all_check.isChecked())
        except ValueError as exc:
            self.status.setText(str(exc))
            return
        self._kind, self._job_id = "query", ""
        self.log.clear()
        self.table.setRowCount(0)
        self.save_query.setEnabled(False)
        self._set_active(True)
        self.status.setText("Creating job…")
        self._call(create, self._query_created)

    def _query_created(self, resp: ResponseData) -> None:
        job = self._job(resp)
        if job is None:
            return
        self._job_id = str(job["id"])
        self._log(f"Query job {self._job_id} created.")
        self._later(self._poll)

    def _fetch_page(self, locator: str) -> None:
        try:
            spec = bulk.query_results_spec(self._job_id, locator)
        except ValueError as exc:
            self._fail(str(exc))
            return
        self._call(spec, self._page)

    def _page(self, resp: ResponseData) -> None:
        text = resp.text()
        self._page_count += 1
        if self._pages:
            text = text.split("\n", 1)[1] if "\n" in text else ""  # drop repeated header
        self._pages.append(text)
        total = sum(len(p) for p in self._pages)
        loc = _locator(resp)
        if loc and (self._page_count >= MAX_PAGES or total > MAX_RESULT_CHARS):
            self._log("Result limit reached; remaining pages not downloaded.")
            loc = ""
        if loc:
            self.status.setText(f"Downloaded page {self._page_count}…")
            self._fetch_page(loc)
            return
        self._result_text = "".join(p if p.endswith("\n") or not p else p + "\n" for p in self._pages)
        self._set_active(False)
        self._show_preview()

    def _show_preview(self) -> None:
        reader = csv.reader(io.StringIO(self._result_text))
        header = next(reader, [])
        rows = []
        n = 0
        for r in reader:
            n += 1
            if len(rows) < PREVIEW_ROWS:
                rows.append(r)
        self.table.setColumnCount(len(header))
        self.table.setHorizontalHeaderLabels(header)
        self.table.setRowCount(len(rows))
        for i, r in enumerate(rows):
            for j, v in enumerate(r[:len(header)]):
                self.table.setItem(i, j, QTableWidgetItem(v))
        self.save_query.setEnabled(n > 0)
        self.status.setText(f"{n} row(s) downloaded" + (f" (showing first {PREVIEW_ROWS})" if n > PREVIEW_ROWS else "") + ".")
        self._log(self.status.text())

    def save_query_csv(self, path: Path | None = None) -> None:
        if path is None:
            name, _ = QFileDialog.getSaveFileName(self, "Save results", "bulk-query.csv", "CSV (*.csv)")
            if not name:
                return
            path = Path(name)
        try:
            # Same formula-injection guard as the SOQL tab's export.
            reader = csv.reader(io.StringIO(self._result_text))
            header = next(reader, [])
            path.write_text(sf.to_csv(header, [r for r in reader]), encoding="utf-8", newline="")
        except OSError as exc:
            self.status.setText(f"Could not save: {exc}")
