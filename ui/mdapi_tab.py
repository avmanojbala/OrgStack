"""Metadata API tool: describe, list and retrieve metadata (XML) over the Metadata API using an org connected in OrgStack."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Callable

from PySide6.QtCore import QObject, QRunnable, Qt, QThreadPool, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QFontDatabase, QGuiApplication, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QCompleter, QFileDialog, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMessageBox,
    QPlainTextEdit, QPushButton, QSplitter, QVBoxLayout, QWidget,
)

from security.redact import redact
from services import mdapi
from services.request_service import NO_AUTH, RequestSpec
from services.response_format import XML
from ui.highlighter import BodyHighlighter
from ui.tool_tabs import ToolTab

DEFAULT_DIR = Path.home() / "Documents" / "OrgStack" / "Metadata"
POLL_MS = 2000
MAX_POLLS = 150  # ~5 minutes


class _Signals(QObject):
    done = Signal(object)
    failed = Signal(str)


class _Job(QRunnable):
    """Runs file work (unpacking a retrieved zip) off the UI thread."""

    def __init__(self, fn: Callable[[], object]) -> None:
        super().__init__()
        self.fn = fn
        self.signals = _Signals()
        self.setAutoDelete(False)

    def run(self) -> None:
        try:
            self.signals.done.emit(self.fn())
        except mdapi.MdapiError as exc:
            self.signals.failed.emit(str(exc))
        except Exception as exc:  # noqa: BLE001 - surfaced, redacted
            self.signals.failed.emit(redact(f"{exc.__class__.__name__}: {exc}"))


class MetadataApiTab(ToolTab):
    def __init__(self, controller, parent=None) -> None:
        super().__init__(controller, parent)
        self._jobs: set[_Job] = set()
        self._components_for = ""
        self._busy = False
        self._cancelled = False
        self._last_dir: Path | None = None
        self._folder_types: set[str] = set()
        self._current_path: Path | None = None
        self._deploying = False
        # Overridable (tests): ask before leaving unsaved edits -> "save" | "discard" | "cancel"; confirm a deploy -> bool.
        self.ask_unsaved: Callable[[str], str] = self._ask_unsaved
        self.confirm_deploy: Callable[[str, str], bool] = self._confirm_deploy

        self.org_box = QComboBox()
        self.org_box.setMinimumWidth(260)
        self.load_types = QPushButton("Load types")
        self.org_hint = QLabel("")
        self.org_hint.setObjectName("PanelHint")

        self.type_box = QComboBox()
        self.type_box.setEditable(True)
        self.type_box.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.type_box.lineEdit().setPlaceholderText("Metadata type, e.g. ApexClass")
        comp = QCompleter(self.type_box.model(), self.type_box)
        comp.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        comp.setFilterMode(Qt.MatchFlag.MatchContains)
        self.type_box.setCompleter(comp)
        self.load_components = QPushButton("List components")
        self.comp_filter = QLineEdit()
        self.comp_filter.setPlaceholderText("Filter components…")
        self.comp_filter.setClearButtonEnabled(True)
        self.comp_list = QListWidget()
        self.select_all = QPushButton("Select all")
        self.clear_sel = QPushButton("Clear")

        self.out_dir = QLineEdit(str(DEFAULT_DIR))
        self.browse = QPushButton("Browse…")
        self.retrieve_button = QPushButton("Retrieve")
        self.retrieve_button.setObjectName("SendButton")
        self.request_line = QLineEdit()
        self.request_line.setReadOnly(True)
        self.request_line.setObjectName("CommandPreview")

        self.file_list = QListWidget()
        self.viewer = QPlainTextEdit()
        self.viewer.setReadOnly(True)  # becomes editable once a retrieved file is open
        self.viewer.setFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))
        self.viewer.setPlaceholderText("Retrieved metadata files appear on the left; select one to read and edit its XML.")
        self._hl = BodyHighlighter(self.viewer.document())
        self._hl.set_kind(XML)
        self.copy_xml = QPushButton("Copy XML")
        self.save_file = QPushButton("Save")
        self.revert = QPushButton("Revert")
        self.save_as = QPushButton("Save as…")
        self.reveal = QPushButton("Show in folder")
        for b in (self.copy_xml, self.save_as, self.reveal, self.save_file, self.revert):
            b.setEnabled(False)
        self.edit_state = QLabel("")
        self.edit_state.setObjectName("PanelHint")
        self.validate_only = QCheckBox("Validate only")
        self.validate_only.setToolTip("Checks the package against the org without saving any changes")
        self.validate_only.setChecked(True)
        self.test_level = QComboBox()
        self.test_level.addItems(["Default", "NoTestRun", "RunLocalTests"])
        self.deploy_button = QPushButton("Deploy…")
        self.deploy_button.setEnabled(False)
        self.deploy_results = QListWidget()
        self.deploy_results.setMaximumHeight(120)
        self.deploy_results.setVisible(False)
        self.status = QLabel("Choose a connected org, load its metadata types, then Retrieve.")
        self.status.setObjectName("PanelHint")
        self.status.setWordWrap(True)

        top = QHBoxLayout()
        top.addWidget(QLabel("Org"))
        top.addWidget(self.org_box, 1)
        top.addWidget(self.load_types)
        top.addWidget(self.org_hint)

        left = QWidget()
        ll = QVBoxLayout(left)
        ll.setContentsMargins(0, 0, 0, 0)
        trow = QHBoxLayout()
        trow.addWidget(self.type_box, 1)
        trow.addWidget(self.load_components)
        ll.addLayout(trow)
        ll.addWidget(self.comp_filter)
        ll.addWidget(self.comp_list, 1)
        srow = QHBoxLayout()
        srow.addWidget(self.select_all)
        srow.addWidget(self.clear_sel)
        srow.addStretch(1)
        ll.addLayout(srow)
        orow = QHBoxLayout()
        orow.addWidget(QLabel("Save to"))
        orow.addWidget(self.out_dir, 1)
        orow.addWidget(self.browse)
        ll.addLayout(orow)
        ll.addWidget(self.retrieve_button)

        right = QWidget()
        rl = QVBoxLayout(right)
        rl.setContentsMargins(0, 0, 0, 0)
        inner = QSplitter(Qt.Orientation.Horizontal)
        inner.addWidget(self.file_list)
        inner.addWidget(self.viewer)
        inner.setSizes([260, 560])
        rl.addWidget(inner, 1)
        brow = QHBoxLayout()
        brow.addWidget(self.save_file)
        brow.addWidget(self.revert)
        brow.addWidget(self.edit_state)
        brow.addStretch(1)
        brow.addWidget(self.copy_xml)
        brow.addWidget(self.save_as)
        brow.addWidget(self.reveal)
        rl.addLayout(brow)
        drow = QHBoxLayout()
        drow.addWidget(QLabel("Deploy to org:"))
        drow.addWidget(self.validate_only)
        drow.addWidget(QLabel("Tests"))
        drow.addWidget(self.test_level)
        drow.addStretch(1)
        drow.addWidget(self.deploy_button)
        rl.addLayout(drow)
        rl.addWidget(self.deploy_results)

        outer = QSplitter(Qt.Orientation.Horizontal)
        outer.addWidget(left)
        outer.addWidget(right)
        outer.setSizes([360, 820])
        crow = QHBoxLayout()
        crow.addWidget(QLabel("Request"))
        crow.addWidget(self.request_line, 1)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 8)
        layout.addLayout(top)
        layout.addWidget(outer, 1)
        layout.addLayout(crow)
        layout.addWidget(self.status)

        self.org_box.currentIndexChanged.connect(self._org_changed)
        self.load_types.clicked.connect(self.fetch_types)
        self.load_components.clicked.connect(self.list_components)
        self.type_box.currentTextChanged.connect(self._update_request)
        self.comp_filter.textChanged.connect(self._filter_components)
        self.comp_list.itemChanged.connect(lambda *_: self._update_request())
        self.select_all.clicked.connect(lambda: self._set_checked(True))
        self.clear_sel.clicked.connect(lambda: self._set_checked(False))
        self.browse.clicked.connect(self._browse)
        self.retrieve_button.clicked.connect(self.run)
        self.file_list.currentItemChanged.connect(self._show_file)
        self.copy_xml.clicked.connect(lambda: QGuiApplication.clipboard().setText(self.viewer.toPlainText()))
        self.save_as.clicked.connect(self._save_as)
        self.save_file.clicked.connect(self.save_current)
        self.revert.clicked.connect(self._revert)
        self.deploy_button.clicked.connect(self.deploy)
        self.viewer.document().modificationChanged.connect(self._dirty_changed)
        QShortcut(QKeySequence.StandardKey.Save, self.viewer, self.save_current, context=Qt.ShortcutContext.WidgetWithChildrenShortcut)
        self.reveal.clicked.connect(self._reveal)
        self._fill_orgs()
        self._update_request()

    def tab_title(self) -> str:
        return "Metadata API"

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self._fill_orgs()  # local only: picks up orgs added or connected since last shown

    def cancel(self) -> None:
        self._cancelled = True
        super().cancel()

    # ---------------------------------------------------------------- orgs
    def _fill_orgs(self) -> None:
        if self._controller is None or self._busy:
            return
        orgs = self._controller.orgs.list_orgs()
        keep = self.org_box.currentData()
        active = self._controller.orgs.active_org()
        want = keep if keep is not None else (active.id if active else None)
        self.org_box.blockSignals(True)
        self.org_box.clear()
        for o in orgs:
            self.org_box.addItem(o.name + ("" if self._connected(o.id) else "  - not connected"), o.id)
        idx = self.org_box.findData(want) if want is not None else -1
        self.org_box.setCurrentIndex(idx if idx >= 0 else (0 if orgs else -1))
        self.org_box.blockSignals(False)
        self._refresh_hint()

    def _connected(self, org_id: int) -> bool:
        return bool(self._controller.variables(org_id)[0].get("access_token"))

    def _org_id(self) -> int | None:
        return self.org_box.currentData()

    def _refresh_hint(self) -> None:
        oid = self._org_id()
        if oid is None:
            self.org_hint.setText("Add an org under Orgs first.")
        elif not self._connected(oid):
            self.org_hint.setText("Not connected - connect it from the Orgs panel.")
        else:
            self.org_hint.setText("")

    def _org_changed(self) -> None:
        self.type_box.clear()
        self.comp_list.clear()
        self._components_for = ""
        self._folder_types.clear()
        self._refresh_hint()
        self._update_request()

    def _version(self) -> str:
        oid = self._org_id()
        return self._controller.variables(oid)[0].get("api_version", "v62.0") if oid is not None else "v62.0"

    # ---------------------------------------------------------------- requests
    def _set_busy(self, busy: bool) -> None:
        self._busy = busy
        for w in (self.load_types, self.load_components, self.retrieve_button, self.org_box):
            w.setEnabled(not busy)
        self.deploy_button.setEnabled(not busy and self._last_dir is not None)

    def _call(self, body: str, parse: Callable[[str, int], object], ok: Callable[[object], None], what: str) -> None:
        oid = self._org_id()
        if oid is None or not self._connected(oid):
            self.status.setText("Connect the selected org first (Orgs panel).")
            return
        version = self._version()
        spec = RequestSpec(
            method="POST", url="{{instance_url}}" + mdapi.endpoint_path(version), auth_type=NO_AUTH,
            headers=[(True, "Content-Type", "text/xml; charset=UTF-8"), (True, "SOAPAction", '""'),
                     (True, "Accept", "text/xml")],
        )

        def on_ok(resp) -> None:
            try:
                result = parse(resp.text(), resp.status_code)
                ok(result)
            except mdapi.MdapiError as exc:
                self._fail(str(exc))

        self.status.setText(what)
        self._set_busy(True)
        started = self._controller.run_spec(
            self, spec, on_ok, self._fail, content=lambda v: mdapi.envelope(v["access_token"], body),
            org_id=oid, version=version, record=False)
        if not started:
            self._set_busy(False)

    def _fail(self, message: str) -> None:
        self._set_busy(False)
        self.status.setText(redact(message))

    # ---------------------------------------------------------------- types / components
    def fetch_types(self) -> None:
        try:
            body = mdapi.describe_body(self._version())
        except mdapi.MdapiError as exc:
            self._fail(str(exc))
            return
        self._call(body, mdapi.parse_describe, self._types_loaded, "Loading metadata types…")

    def _types_loaded(self, types: list[mdapi.MetadataType]) -> None:
        self._set_busy(False)
        self._folder_types = {t.name for t in types if t.in_folder}
        self.type_box.blockSignals(True)
        self.type_box.clear()
        self.type_box.addItems([t.name for t in types])
        self.type_box.setCurrentIndex(-1)
        self.type_box.blockSignals(False)
        self.status.setText(f"{len(types)} metadata types available. Pick one, optionally list its components, then Retrieve.")

    def list_components(self) -> None:
        mtype = self.type_box.currentText().strip()
        try:
            body = mdapi.list_body(mtype, self._version())
        except mdapi.MdapiError as exc:
            self._fail(str(exc))
            return
        self._call(body, mdapi.parse_list, lambda r: self._components_loaded(mtype, r), f"Listing {mtype} components…")

    def _components_loaded(self, mtype: str, names: list[str]) -> None:
        self._set_busy(False)
        self._components_for = mtype
        self.comp_list.blockSignals(True)
        self.comp_list.clear()
        for n in names:
            it = QListWidgetItem(n)
            it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            it.setCheckState(Qt.CheckState.Unchecked)
            self.comp_list.addItem(it)
        self.comp_list.blockSignals(False)
        self._filter_components()
        self._update_request()
        note = " Folder-based type: components are listed as folders; retrieve with Folder/Name." if mtype in self._folder_types else ""
        self.status.setText(f"{len(names)} {mtype} component(s). Tick some to retrieve only those, or none to retrieve all.{note}")

    def _filter_components(self) -> None:
        q = self.comp_filter.text().strip().lower()
        for i in range(self.comp_list.count()):
            it = self.comp_list.item(i)
            it.setHidden(bool(q) and q not in it.text().lower())

    def _set_checked(self, on: bool) -> None:
        self.comp_list.blockSignals(True)
        for i in range(self.comp_list.count()):
            it = self.comp_list.item(i)
            if not it.isHidden():
                it.setCheckState(Qt.CheckState.Checked if on else Qt.CheckState.Unchecked)
        self.comp_list.blockSignals(False)
        self._update_request()

    def checked_names(self) -> list[str]:
        if self._components_for != self.type_box.currentText().strip():
            return []
        return [self.comp_list.item(i).text() for i in range(self.comp_list.count())
                if self.comp_list.item(i).checkState() == Qt.CheckState.Checked]

    def _update_request(self) -> None:
        mtype = self.type_box.currentText().strip()
        self.request_line.setText(mdapi.request_summary(mtype, self.checked_names(), self._version()) if mtype
                                  else "POST /services/Soap/m/<version>  retrieve  <Type>")

    def _browse(self) -> None:
        d = QFileDialog.getExistingDirectory(self, "Save retrieved metadata to", self.out_dir.text())
        if d:
            self.out_dir.setText(d)

    # ---------------------------------------------------------------- retrieve
    def run(self) -> None:
        if self._busy:
            return
        mtype, names = self.type_box.currentText().strip(), self.checked_names()
        try:
            body = mdapi.retrieve_body(mtype, names, self._version())
        except mdapi.MdapiError as exc:
            self._fail(str(exc))
            return
        self._cancelled = False
        self._retrieving = (mtype, names)
        what = f"Retrieving {mtype}{f' ({len(names)} selected)' if names else ' (all)'}…"
        self._call(body, mdapi.parse_retrieve_id, lambda pid: self._poll(pid, 0), what)

    def _poll(self, pid: str, n: int) -> None:
        if self._cancelled:
            self._fail("Retrieve cancelled.")
            return
        if n >= MAX_POLLS:
            self._fail("Timed out waiting for the retrieve to finish.")
            return
        self._set_busy(False)  # the previous request has completed; _call re-locks the controls
        try:
            body = mdapi.status_body(pid)
        except mdapi.MdapiError as exc:
            self._fail(str(exc))
            return

        def handle(st: mdapi.RetrieveStatus) -> None:
            if not st.done:
                self.status.setText(f"Retrieving… ({st.state or 'Pending'})")
                self._set_busy(False)
                QTimer.singleShot(POLL_MS, lambda: self._poll(pid, n + 1))
                return
            self._finish(st)

        self._call(body, mdapi.parse_status, handle, "Waiting for Salesforce to assemble the package…")

    def _finish(self, st: mdapi.RetrieveStatus) -> None:
        if not st.success or not st.zip_bytes:
            detail = f" {st.messages[0]}" if st.messages else ""
            self._fail(f"Salesforce could not retrieve that metadata.{detail}")
            return
        mtype, _ = self._retrieving
        oid = self._org_id()
        org = self._controller.orgs.get(oid)
        base = Path(self.out_dir.text().strip() or str(DEFAULT_DIR)).expanduser()
        job = _Job(lambda: mdapi.unpack(st.zip_bytes, base, org.name if org else "org", mtype, datetime.now()))
        self._jobs.add(job)
        self.status.setText("Saving files…")
        self._set_busy(True)

        def done(result) -> None:
            self._jobs.discard(job)
            self._set_busy(False)
            self._retrieved(*result, st.messages)

        def failed(msg: str) -> None:
            self._jobs.discard(job)
            self._fail(msg)

        job.signals.done.connect(done)
        job.signals.failed.connect(failed)
        QThreadPool.globalInstance().start(job)

    def _retrieved(self, dest: Path, files: list[Path], messages: list[str]) -> None:
        if not self._resolve_unsaved():
            self.status.setText("Retrieved, but kept your unsaved edits; the new files are in " + str(dest))
            return
        self.viewer.document().setModified(False)
        self._last_dir = dest
        self.file_list.clear()
        for f in sorted(files, key=lambda p: (not p.name.endswith(".xml"), str(p))):  # XML first
            it = QListWidgetItem(str(f.relative_to(dest)))
            it.setData(Qt.ItemDataRole.UserRole, str(f))
            it.setToolTip(str(f))
            self.file_list.addItem(it)
        self.reveal.setEnabled(True)
        self.deploy_button.setEnabled(True)
        extra = f" {messages[0]}" if messages else ""
        self.status.setText(f"Retrieved {len(files)} file(s) into {dest}.{extra}")
        if self.file_list.count():
            self.file_list.setCurrentRow(0)

    # ---------------------------------------------------------------- editing
    def is_dirty(self) -> bool:
        return self.viewer.document().isModified()

    def _dirty_changed(self, dirty: bool) -> None:
        self.save_file.setEnabled(dirty and self._current_path is not None)
        self.revert.setEnabled(dirty and self._current_path is not None)
        self.edit_state.setText("● unsaved changes" if dirty else "")

    def _ask_unsaved(self, name: str) -> str:
        box = QMessageBox(QMessageBox.Icon.Question, "Unsaved changes", f"Save your changes to {name}?",
                          QMessageBox.StandardButton.Save | QMessageBox.StandardButton.Discard | QMessageBox.StandardButton.Cancel, self)
        r = box.exec()
        return {QMessageBox.StandardButton.Save: "save", QMessageBox.StandardButton.Discard: "discard"}.get(r, "cancel")

    def _resolve_unsaved(self) -> bool:
        """True when it is fine to move on (nothing dirty, or saved/discarded)."""
        if not self.is_dirty() or self._current_path is None:
            return True
        choice = self.ask_unsaved(self._current_path.name)
        if choice == "save":
            return self.save_current()
        return choice == "discard"

    def _inside_retrieved(self, path: Path) -> bool:
        if self._last_dir is None:
            return False
        try:
            return self._last_dir.resolve() in path.resolve().parents
        except OSError:
            return False

    def save_current(self) -> bool:
        path = self._current_path
        if path is None or not self._inside_retrieved(path):
            self.status.setText("Nothing to save: open a retrieved file first.")
            return False
        text = self.viewer.toPlainText()
        if path.suffix.lower() == ".xml":
            try:
                mdapi.check_xml(text)
            except mdapi.MdapiError as exc:
                self.status.setText(f"Not saved. {redact(str(exc))}")
                return False
        try:
            path.write_text(text, encoding="utf-8")
        except OSError as exc:
            self.status.setText(redact(f"Could not save: {exc}"))
            return False
        self.viewer.document().setModified(False)
        self.status.setText(f"Saved {path.name}.")
        return True

    def _revert(self) -> None:
        if self._current_path is not None:
            self._load(self._current_path)
            self.status.setText("Reverted to the saved file.")

    def _load(self, path: Path) -> None:
        try:
            self.viewer.setPlainText(path.read_text(encoding="utf-8", errors="replace"))
        except OSError as exc:
            self.viewer.setPlainText(redact(f"Could not read file: {exc}"))
        self.viewer.document().setModified(False)
        self.viewer.setReadOnly(False)

    def _show_file(self, item: QListWidgetItem | None, previous: QListWidgetItem | None = None) -> None:
        if item is not None and self.is_dirty() and not self._resolve_unsaved():
            self.file_list.blockSignals(True)  # keep the edited file selected
            self.file_list.setCurrentItem(previous)
            self.file_list.blockSignals(False)
            return
        ok = item is not None
        self.copy_xml.setEnabled(ok)
        self.save_as.setEnabled(ok)
        if not ok:
            self._current_path = None
            self.viewer.setReadOnly(True)
            self.viewer.clear()
            self.viewer.document().setModified(False)
            return
        self._current_path = Path(item.data(Qt.ItemDataRole.UserRole))
        self._load(self._current_path)

    def _save_as(self) -> None:
        item = self.file_list.currentItem()
        if item is None:
            return
        path, _ = QFileDialog.getSaveFileName(self, "Save XML", Path(item.text()).name)
        if path:
            Path(path).write_text(self.viewer.toPlainText(), encoding="utf-8")
            self.status.setText(f"Saved {path}")

    def _reveal(self) -> None:
        if self._last_dir:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self._last_dir)))

    # ---------------------------------------------------------------- deploy
    def _target(self) -> tuple[str, str]:
        org = self._controller.orgs.get(self._org_id()) if self._org_id() is not None else None
        return (org.name if org else "the selected org", org.org_type if org else "")

    def _confirm_deploy(self, title: str, text: str) -> bool:
        box = QMessageBox(QMessageBox.Icon.Warning, title, text,
                          QMessageBox.StandardButton.Ok | QMessageBox.StandardButton.Cancel, self)
        box.setDefaultButton(QMessageBox.StandardButton.Cancel)
        return box.exec() == QMessageBox.StandardButton.Ok

    def deploy(self) -> None:
        if self._busy or self._last_dir is None:
            return
        oid = self._org_id()
        if oid is None or not self._connected(oid):
            self.status.setText("Connect the selected org first (Orgs panel).")
            return
        if not self._resolve_unsaved():
            return
        check_only = self.validate_only.isChecked()
        level = self.test_level.currentText()
        name, kind = self._target()
        prod = kind.lower() == "production"
        verb = "VALIDATE (no changes are saved)" if check_only else "DEPLOY (this changes the org)"
        text = (f"{verb} the retrieved package to “{name}”{' — a PRODUCTION org' if prod else ''}.\n\n"
                f"Folder: {self._last_dir.name}\nTest level: {level}\nRoll back on any error: yes")
        if not self.confirm_deploy("Confirm " + ("validation" if check_only else "deployment"), text):
            self.status.setText("Deployment cancelled; nothing was sent.")
            return
        self._cancelled = False
        self.deploy_results.clear()
        self.deploy_results.setVisible(False)
        folder = self._last_dir
        job = _Job(lambda: mdapi.encode_zip(mdapi.pack_dir(folder)[0]))
        self._jobs.add(job)
        self.status.setText("Packaging files…")
        self._set_busy(True)

        def packed(b64: str) -> None:
            self._jobs.discard(job)
            self._set_busy(False)
            try:
                body = mdapi.deploy_body(b64, check_only, level)
            except mdapi.MdapiError as exc:
                self._fail(str(exc))
                return
            self._call(body, mdapi.parse_deploy_id, lambda pid: self._poll_deploy(pid, 0, check_only),
                       "Validating…" if check_only else "Deploying…")

        def failed(msg: str) -> None:
            self._jobs.discard(job)
            self._fail(msg)

        job.signals.done.connect(packed)
        job.signals.failed.connect(failed)
        QThreadPool.globalInstance().start(job)

    def _poll_deploy(self, pid: str, n: int, check_only: bool) -> None:
        if self._cancelled:
            self._fail("Stopped waiting. The org may still finish this deployment; check Setup > Deployment Status.")
            return
        if n >= MAX_POLLS:
            self._fail("Timed out waiting for the deployment. Check Setup > Deployment Status in the org.")
            return
        self._set_busy(False)
        try:
            body = mdapi.deploy_status_body(pid)
        except mdapi.MdapiError as exc:
            self._fail(str(exc))
            return

        def handle(st: mdapi.DeployStatus) -> None:
            if not st.done:
                self.status.setText(f"{'Validating' if check_only else 'Deploying'}… {st.state or 'Pending'} "
                                    f"({st.components_deployed}/{st.components_total} components)")
                self._set_busy(False)
                QTimer.singleShot(POLL_MS, lambda: self._poll_deploy(pid, n + 1, check_only))
                return
            self._deploy_done(st, check_only)

        self._call(body, mdapi.parse_deploy_status, handle, "Waiting for Salesforce…")

    def _deploy_done(self, st: mdapi.DeployStatus, check_only: bool) -> None:
        self._set_busy(False)
        what = "Validation" if check_only else "Deployment"
        counts = f"{st.components_deployed}/{st.components_total} components, {st.component_errors} error(s)"
        if st.tests_run:
            counts += f"; {st.tests_run} test(s), {st.test_errors} failure(s)"
        if st.success:
            tail = " Nothing was changed in the org." if check_only else ""
            self.status.setText(f"{what} succeeded: {counts}.{tail}")
        else:
            extra = f" {st.message}" if st.message else ""
            self.status.setText(f"{what} {st.state.lower() or 'failed'}: {counts}.{extra}")
        self.deploy_results.clear()
        for p in st.problems:
            line = f":{p.line}" if p.line else ""
            self.deploy_results.addItem(f"[{p.kind}] {p.type} {p.name}{line} - {p.message}")
        self.deploy_results.setVisible(bool(st.problems))
