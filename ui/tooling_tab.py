"""Anonymous Apex runner (Tooling API ``executeAnonymous``)."""

from __future__ import annotations

import json
from urllib.parse import quote

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QHBoxLayout, QLabel, QMessageBox, QPlainTextEdit, QPushButton, QSplitter, QTabWidget, QVBoxLayout,
)

from services import salesforce_api as sf
from services.request_service import RequestSpec, ResponseData
from ui.response_viewer import ResponseViewer
from ui.tool_tabs import ToolTab, _mono

MAX_CODE_CHARS = 12_000  # the code travels in the URL query string


def anonymous_spec(code: str) -> RequestSpec:
    code = code.strip()
    if not code:
        raise ValueError("Enter some Apex first.")
    if len(quote(code)) > MAX_CODE_CHARS:
        raise ValueError("Apex is too long for executeAnonymous over GET; shorten it or use the Developer Console.")
    return sf.endpoint_spec("GET", "/services/data/{{api_version}}/tooling/executeAnonymous/",
                            params=[(True, "anonymousBody", code)])


def summarize_anonymous(text: str) -> str:
    try:
        d = json.loads(text)
    except ValueError:
        return "Unexpected response."
    if not isinstance(d, dict) or "compiled" not in d:
        return sf.api_error_message(text, 400)
    if not d.get("compiled"):
        return f"Compile error at line {d.get('line')}, col {d.get('column')}: {d.get('compileProblem')}"
    if not d.get("success"):
        return f"Runtime error: {d.get('exceptionMessage')}\n{d.get('exceptionStackTrace') or ''}".strip()
    return "Executed successfully."


class AnonymousApexTab(ToolTab):
    def __init__(self, controller, parent=None) -> None:
        super().__init__(controller, parent)
        self.editor = QPlainTextEdit()
        self.editor.setPlaceholderText("System.debug('hello');  // runs as the org user; can change data")
        _mono(self.editor)
        self.run_button = QPushButton("Execute")
        self.run_button.setObjectName("SendButton")
        self.summary = QLabel("")
        self.summary.setWordWrap(True)
        self.raw = ResponseViewer()
        self.status = QLabel("Anonymous Apex runs with your org user's permissions and may modify data. "
                             "Debug logs are not returned here (view them in Setup).")
        self.status.setObjectName("PanelHint")
        self.status.setWordWrap(True)
        bar = QHBoxLayout()
        bar.addStretch(1)
        bar.addWidget(self.run_button)
        out = QTabWidget()
        out.addTab(self.summary, "Result")
        out.addTab(self.raw, "Raw")
        split = QSplitter(Qt.Orientation.Vertical)
        split.addWidget(self.editor)
        split.addWidget(out)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 12, 12, 8)
        lay.addLayout(bar)
        lay.addWidget(split, 1)
        lay.addWidget(self.status)
        self._confirmed = False
        self.run_button.clicked.connect(lambda: self.cancel() if self._controller.is_running(self) else self.run())

    def tab_title(self) -> str:
        return "Anonymous Apex"

    def _confirm(self) -> bool:
        if self._confirmed:
            return True
        ok = QMessageBox.question(self, "Execute Anonymous Apex",
                                  "This runs Apex in the active org as your user and can change data. Execute?"
                                  ) == QMessageBox.StandardButton.Yes
        self._confirmed = ok
        return ok

    def run(self) -> None:
        if self._controller.is_running(self):
            return
        try:
            spec = anonymous_spec(self.editor.toPlainText())
        except ValueError as exc:
            self.summary.setText(str(exc))
            return
        if not self._confirm():
            return
        self.summary.setText("Executing…")
        if self._controller.run_spec(self, spec, self._ok, self._err):
            self.run_button.setText("Cancel")

    def _ok(self, resp: ResponseData) -> None:
        self.run_button.setText("Execute")
        self.raw.show_response(resp)
        self.summary.setText(summarize_anonymous(resp.text()) if resp.status_code == 200
                             else sf.api_error_message(resp.text(), resp.status_code))

    def _err(self, message: str) -> None:
        self.run_button.setText("Execute")
        self.summary.setText(message)
