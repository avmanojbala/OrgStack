"""Org Comparison: run the same SOQL query or GET request against two orgs (or two API versions) side by side."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox, QHBoxLayout, QLabel, QLineEdit, QPlainTextEdit, QPushButton, QSplitter, QTabWidget, QVBoxLayout, QWidget,
)

from services import compare
from services import salesforce_api as sf
from services.request_service import RequestSpec, ResponseData
from services.versions import normalize_version
from ui.tool_tabs import ToolTab, _mono
from app.themes import fg

SIDES = ("a", "b")


def build_spec(mode: str, text: str) -> RequestSpec:
    """SOQL (read-only SELECT) or a GET path. Comparison never sends anything that changes data."""
    if mode == "soql":
        return sf.soql_spec(text)
    path = text.strip()
    if not path:
        raise ValueError("Enter a path such as /services/data/{{api_version}}/limits")
    if "://" in path:
        raise ValueError("Enter a path on the org (starting with /), not a full URL.")
    return sf.endpoint_spec("GET", path)


class CompareTab(ToolTab):
    def __init__(self, controller, parent=None) -> None:
        super().__init__(controller, parent)
        self._results: dict[str, ResponseData | str | None] = {s: None for s in SIDES}
        self._owners = {s: (self, s) for s in SIDES}

        self.mode = QComboBox()
        self.mode.addItem("SOQL query", "soql")
        self.mode.addItem("REST GET path", "rest")
        self.org_box = {s: QComboBox() for s in SIDES}
        self.version_edit = {s: QLineEdit() for s in SIDES}
        for s in SIDES:
            self.version_edit[s].setPlaceholderText("API version (default)")
            self.version_edit[s].setMaximumWidth(150)
        self.swap_button = QPushButton("⇄ Swap")
        self.run_button = QPushButton("Compare")
        self.run_button.setObjectName("SendButton")
        self.editor = QPlainTextEdit()
        self.editor.setPlaceholderText("SELECT Id, Name FROM Account ORDER BY Name LIMIT 50")
        self.editor.setMaximumHeight(110)
        self.editor.setTabChangesFocus(True)
        _mono(self.editor)
        self.status = QLabel("Pick two orgs (the same org with two API versions also works) and press Compare. "
                             "Only the first page of query results is compared; only read-only requests are sent.")
        self.status.setObjectName("PanelHint")
        self.status.setWordWrap(True)

        top = QHBoxLayout()
        top.addWidget(self.mode)
        for label, s in (("A", "a"), ("B", "b")):
            top.addWidget(QLabel(label))
            top.addWidget(self.org_box[s], 1)
            top.addWidget(self.version_edit[s])
            if s == "a":
                top.addWidget(self.swap_button)
        top.addWidget(self.run_button)

        self.summary = QPlainTextEdit()
        self.summary.setReadOnly(True)
        _mono(self.summary)
        self.pane = {s: QPlainTextEdit() for s in SIDES}
        side = QSplitter(Qt.Orientation.Horizontal)
        for s in SIDES:
            self.pane[s].setReadOnly(True)
            self.pane[s].setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
            _mono(self.pane[s])
            side.addWidget(self.pane[s])
        self.diff = QPlainTextEdit()
        self.diff.setReadOnly(True)
        self.diff.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        _mono(self.diff)
        self.tabs = QTabWidget()
        self.tabs.addTab(self.summary, "Summary")
        self.tabs.addTab(side, "Side by side")
        self.tabs.addTab(self.diff, "Diff")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 8)
        layout.addLayout(top)
        layout.addWidget(self.editor)
        layout.addWidget(self.tabs, 1)
        layout.addWidget(self.status)

        self.mode.currentIndexChanged.connect(self._on_mode)
        self.swap_button.clicked.connect(self._swap)
        self.run_button.clicked.connect(self._on_button)
        self._refresh_orgs()
        controller.orgs.orgs_changed.connect(self._refresh_orgs)
        self._on_mode()

    def tab_title(self) -> str:
        return "Org Comparison"

    # -- inputs ----------------------------------------------------------------------
    def _refresh_orgs(self) -> None:
        orgs = self._controller.orgs.list_orgs()
        active = self._controller.orgs.active_org()
        for i, s in enumerate(SIDES):
            box = self.org_box[s]
            keep = box.currentData()
            box.clear()
            for o in orgs:
                box.addItem(o.name, o.id)
            want = keep if keep is not None else (active.id if active and i == 0 else None)
            idx = box.findData(want) if want is not None else -1
            if idx < 0 and orgs:
                idx = min(i, len(orgs) - 1)
            if idx >= 0:
                box.setCurrentIndex(idx)

    def _on_mode(self) -> None:
        if self.mode.currentData() == "soql":
            self.editor.setPlaceholderText("SELECT Id, Name FROM Account ORDER BY Name LIMIT 50")
        else:
            self.editor.setPlaceholderText("/services/data/{{api_version}}/limits")

    def _swap(self) -> None:
        a, b = self.org_box["a"], self.org_box["b"]
        ia, ib = a.currentIndex(), b.currentIndex()
        a.setCurrentIndex(ib)
        b.setCurrentIndex(ia)
        ta, tb = self.version_edit["a"].text(), self.version_edit["b"].text()
        self.version_edit["a"].setText(tb)
        self.version_edit["b"].setText(ta)

    def _on_button(self) -> None:
        if self._busy():
            self.cancel()
        else:
            self.run()

    def _busy(self) -> bool:
        return any(self._controller.is_running(o) for o in self._owners.values())

    def cancel(self) -> None:
        for o in self._owners.values():
            self._controller.cancel_owner(o)

    # -- running ---------------------------------------------------------------------
    def run(self) -> None:
        if self._busy():
            return
        try:
            spec = build_spec(self.mode.currentData(), self.editor.toPlainText())
            targets = {}
            for s in SIDES:
                org_id = self.org_box[s].currentData()
                if org_id is None:
                    raise ValueError("Add at least one org first (Connections).")
                v = self.version_edit[s].text().strip()
                targets[s] = (org_id, normalize_version(v) if v else None)
        except ValueError as exc:
            self._fail(str(exc))
            return
        self._results = {s: None for s in SIDES}
        for s in SIDES:
            self.pane[s].setPlainText("Running…")
        self.summary.setPlainText("Running…")
        self.diff.setPlainText("")
        self.status.setStyleSheet("")
        self.status.setText("Running against both orgs…")
        self.run_button.setText("Cancel")
        for s in SIDES:
            org_id, version = targets[s]
            started = self._controller.run_spec(
                self._owners[s], spec,
                lambda r, side=s: self._arrived(side, r), lambda m, side=s: self._arrived(side, m),
                org_id=org_id, version=version)
            if not started and self._results[s] is None:  # run_spec already reported through the callback
                self._results[s] = self._results[s] or "Could not start."

    def _arrived(self, side: str, result: ResponseData | str) -> None:
        self._results[side] = result
        if all(self._results[s] is not None for s in SIDES) and not self._busy():
            self.run_button.setText("Compare")
            self._finish()

    def _label(self, side: str) -> str:
        v = self.version_edit[side].text().strip()
        return f"{self.org_box[side].currentText()}" + (f" ({v})" if v else "")

    def _fail(self, message: str) -> None:
        self.status.setStyleSheet(f"color: {fg('#ff6b6b')};")
        self.status.setText(message)

    def _finish(self) -> None:
        texts: dict[str, str] = {}
        lines: list[str] = []
        for s in SIDES:
            r = self._results[s]
            name = self._label(s)
            if isinstance(r, str):
                texts[s] = f"Error: {r}"
                lines.append(f"{s.upper()} ({name}): {r}")
            elif r.status_code != 200:
                msg = sf.api_error_message(r.text(), r.status_code)
                texts[s] = f"HTTP {r.status_code}\n{compare.pretty(r.text())}"
                lines.append(f"{s.upper()} ({name}): HTTP {r.status_code} - {msg}")
            else:
                texts[s] = compare.pretty(r.text())
                lines.append(f"{s.upper()} ({name}): HTTP 200 · {r.elapsed_ms:.0f} ms · {r.size:,} bytes")
        for s in SIDES:
            self.pane[s].setPlainText(texts[s])
        ok = all(not isinstance(self._results[s], str) and self._results[s].status_code == 200 for s in SIDES)
        if not ok:
            self.summary.setPlainText("\n".join(lines) + "\n\nFix the failing side and compare again.")
            self.diff.setPlainText("")
            self._fail("One or both requests failed.")
            return
        self.diff.setPlainText(compare.diff_text(self._results["a"].text(), self._results["b"].text(),
                                                 self._label("a"), self._label("b")))
        body = ["\n".join(lines), ""]
        if self.mode.currentData() == "soql":
            try:
                cmp = compare.compare_query(sf.parse_query(self._results["a"].text()),
                                            sf.parse_query(self._results["b"].text()))
            except ValueError as exc:
                body.append(f"Could not parse query results: {exc}")
            else:
                body.append(cmp.summary())
                shown = cmp.changed[: compare.MAX_LISTED]
                body += [f"  changed  {k} · {col}: {a!r} → {b!r}" for k, col, a, b in shown]
                if len(cmp.changed) > len(shown):
                    body.append(f"  … {len(cmp.changed) - len(shown)} more changed value(s)")
                body += [f"  only in A  {k}" for k in cmp.only_a[: compare.MAX_LISTED]]
                body += [f"  only in B  {k}" for k in cmp.only_b[: compare.MAX_LISTED]]
        else:
            same = compare.pretty(self._results["a"].text()) == compare.pretty(self._results["b"].text())
            body.append("Responses are identical." if same else "Responses differ - see the Diff tab.")
        self.summary.setPlainText("\n".join(body))
        self.status.setStyleSheet("")
        self.status.setText("Done.")
