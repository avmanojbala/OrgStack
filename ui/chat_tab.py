"""Chat tab: talk to a connected org. The model requests read-only tools; OrgStack validates and runs them.

Security notes: the org access token never leaves ``RequestController`` (the model only sees tool results, which are
redacted and size-capped by ``services.chat_tools``); the Anthropic key is read from the OS keychain per call and is not
kept in the transcript; history lives in memory only.
"""

from __future__ import annotations

from typing import Callable

from PySide6.QtCore import QObject, QRunnable, Qt, QThreadPool, Signal
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import (
    QComboBox, QFrame, QHBoxLayout, QLabel, QPlainTextEdit, QPushButton, QScrollArea, QToolButton, QVBoxLayout, QWidget,
)

from security.redact import redact
from services import chat_tools, llm
from ui.chat_panel import PRIVACY, ChatSettings
from ui.tool_tabs import ToolTab

EXAMPLES = ("How many Accounts were created this month?", "What fields does Opportunity have that reference User?",
            "Which Apex classes were modified in the last 7 days?", "How close am I to my API request limit?")


class _Signals(QObject):
    done = Signal(object)
    failed = Signal(str)


class _ModelJob(QRunnable):
    def __init__(self, fn: Callable[[], llm.Reply]) -> None:
        super().__init__()
        self.fn = fn
        self.signals = _Signals()
        self.setAutoDelete(False)

    def run(self) -> None:
        try:
            self.signals.done.emit(self.fn())
        except llm.LlmError as exc:
            self.signals.failed.emit(str(exc))
        except Exception as exc:  # noqa: BLE001 - surfaced, redacted
            self.signals.failed.emit(redact(f"{exc.__class__.__name__}: {exc}"))


class _Input(QPlainTextEdit):
    submitted = Signal()

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and not (event.modifiers() & Qt.KeyboardModifier.ShiftModifier):
            self.submitted.emit()
            return
        super().keyPressEvent(event)


class _ToolBlock(QFrame):
    """One tool call: a one-line header (the exact query/path) that expands to show what was returned."""

    def __init__(self, summary: str, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("ChatTool")
        self.header = QToolButton()
        self.header.setText(f"▸  {summary}")
        self.header.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        self.header.setCheckable(True)
        self.header.setStyleSheet("QToolButton { border: none; text-align: left; }")
        self.body = QLabel("Running…")
        self.body.setWordWrap(True)
        self.body.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.body.setVisible(False)
        self._summary = summary
        self.header.toggled.connect(self._toggle)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 4, 8, 4)
        lay.setSpacing(2)
        lay.addWidget(self.header)
        lay.addWidget(self.body)

    def _toggle(self, on: bool) -> None:
        self.header.setText(f"{'▾' if on else '▸'}  {self._summary}")
        self.body.setVisible(on)

    def set_result(self, text: str, error: bool) -> None:
        shown = text if len(text) <= 1500 else text[:1500] + "…"
        self.body.setText(shown)
        self.body.setTextFormat(Qt.TextFormat.PlainText)
        if error:
            self.header.setText(self.header.text() + "   (failed)")


class ChatTab(ToolTab):
    def __init__(self, controller, chat: ChatSettings, parent=None, client_factory=None) -> None:
        super().__init__(controller, parent)
        self._chat = chat
        self._client_factory = client_factory  # tests: MockTransport for the model API
        self._history: list[dict] = []
        self._busy = False
        self._gen = 0                           # bumped on Stop / New chat so stale replies are ignored
        self._steps = 0
        self._jobs: set[_ModelJob] = set()
        self._pending: list[llm.ToolUse] = []
        self._results: list[dict] = []
        self._block: _ToolBlock | None = None
        self._user_label_count = 0

        self.org_box = QComboBox()
        self.org_box.setMinimumWidth(240)
        self.org_hint = QLabel("")
        self.org_hint.setObjectName("PanelHint")
        self.new_button = QPushButton("New chat")
        top = QHBoxLayout()
        top.addWidget(QLabel("Org"))
        top.addWidget(self.org_box)
        top.addWidget(self.org_hint, 1)
        top.addWidget(self.new_button)

        self.messages = QVBoxLayout()
        self.messages.setContentsMargins(8, 8, 8, 8)
        self.messages.setSpacing(8)
        self.messages.addStretch(1)
        holder = QWidget()
        holder.setLayout(self.messages)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setWidget(holder)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.verticalScrollBar().rangeChanged.connect(lambda _a, hi: self.scroll.verticalScrollBar().setValue(hi))

        self.input = _Input()
        self.input.setPlaceholderText("Ask about this org…  (Enter to send, Shift+Enter for a new line)")
        self.input.setFixedHeight(64)
        self.send_button = QPushButton("Send")
        self.send_button.setObjectName("SendButton")
        self.stop_button = QPushButton("Stop")
        self.stop_button.setVisible(False)
        self.status = QLabel("")
        self.status.setObjectName("PanelHint")
        self.status.setWordWrap(True)
        notice = QLabel(PRIVACY)
        notice.setObjectName("PanelHint")
        notice.setWordWrap(True)
        buttons = QVBoxLayout()
        buttons.addWidget(self.send_button)
        buttons.addWidget(self.stop_button)
        buttons.addStretch(1)
        bottom = QHBoxLayout()
        bottom.addWidget(self.input, 1)
        bottom.addLayout(buttons)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 8, 10, 8)
        layout.addLayout(top)
        layout.addWidget(self.scroll, 1)
        layout.addWidget(self.status)
        layout.addLayout(bottom)
        layout.addWidget(notice)

        self.send_button.clicked.connect(self.send)
        self.input.submitted.connect(self.send)
        self.stop_button.clicked.connect(self.cancel)
        self.new_button.clicked.connect(self.new_chat)
        self.org_box.currentIndexChanged.connect(self._org_changed)
        chat.changed.connect(self._refresh_state)
        self._fill_orgs()
        self._welcome()
        self._refresh_state()

    def tab_title(self) -> str:
        return "Chat"

    def run(self) -> None:
        self.send()

    # ---------------------------------------------------------------- orgs
    def _connected(self, org_id: int) -> bool:
        return bool(self._controller.variables(org_id)[0].get("access_token"))

    def _org_id(self) -> int | None:
        return self.org_box.currentData()

    def _fill_orgs(self) -> None:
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

    def showEvent(self, event) -> None:  # noqa: N802
        if not self._busy:
            self._fill_orgs()
            self._refresh_state()
        super().showEvent(event)

    def _org_changed(self) -> None:
        # A different org is a different conversation: the model must not carry one org's data into another.
        if self._history:
            self.new_chat()
        self._refresh_state()

    def _refresh_state(self) -> None:
        oid = self._org_id()
        if oid is None:
            hint = "Add an org under Orgs first."
        elif not self._connected(oid):
            hint = "Not connected - connect it from the Orgs panel."
        else:
            org = self._controller.orgs.get(oid)
            hint = "Production - read-only" if org and org.org_type.lower() == "production" else ""
        self.org_hint.setText(hint)
        ready = oid is not None and self._connected(oid) and self._chat.has_key()
        if not self._chat.has_key():
            self.status.setText("Add your Anthropic API key in the Chat panel (sidebar) to start.")
        elif not self._busy and not (oid is not None and self._connected(oid)):
            self.status.setText("Select a connected org to start.")
        elif not self._busy:
            self.status.setText("")
        self.send_button.setEnabled(ready and not self._busy)
        self.org_box.setEnabled(not self._busy)
        self.new_button.setEnabled(not self._busy)

    # ---------------------------------------------------------------- transcript
    def _add(self, widget: QWidget) -> None:
        self.messages.insertWidget(self.messages.count() - 1, widget)

    def _bubble(self, text: str, role: str, markdown: bool = False) -> QLabel:
        label = QLabel()
        label.setWordWrap(True)
        label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse | Qt.TextInteractionFlag.LinksAccessibleByMouse)
        label.setTextFormat(Qt.TextFormat.MarkdownText if markdown else Qt.TextFormat.PlainText)
        label.setText(text)
        label.setObjectName("ChatUser" if role == "user" else "ChatAssistant")
        label.setContentsMargins(10, 6, 10, 6)
        label.setStyleSheet(
            "QLabel { background: palette(alternate-base); border-radius: 8px; }" if role == "user" else "")
        return label

    def _note(self, text: str) -> None:
        label = QLabel(text)
        label.setObjectName("PanelHint")
        label.setWordWrap(True)
        self._add(label)

    def _welcome(self) -> None:
        self._note("Try:  " + "   •   ".join(f"“{e}”" for e in EXAMPLES[:2]))

    def _clear_transcript(self) -> None:
        while self.messages.count() > 1:
            item = self.messages.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

    def transcript_text(self) -> str:
        """All visible text (used by tests to check that nothing secret is displayed)."""
        out = []
        for i in range(self.messages.count()):
            w = self.messages.itemAt(i).widget()
            if isinstance(w, QLabel):
                out.append(w.text())
            elif isinstance(w, _ToolBlock):
                out.append(w.header.text() + " " + w.body.text())
        return "\n".join(out)

    # ---------------------------------------------------------------- conversation
    def new_chat(self) -> None:
        self._abort()
        self._history = []
        self._clear_transcript()
        self._welcome()
        self._refresh_state()

    def _abort(self) -> None:
        self._gen += 1
        self._busy = False
        self._pending = []
        self._results = []
        self._block = None
        self.stop_button.setVisible(False)
        self._controller.cancel_owner(self)

    def cancel(self) -> None:
        if not self._busy:
            return
        self._abort()
        self._note("Stopped.")
        self.status.setText("")
        self._refresh_state()

    def send(self) -> None:
        text = self.input.toPlainText().strip()
        if not text or self._busy or not self.send_button.isEnabled():
            return
        self.input.clear()
        self._add(self._bubble(text, "user"))
        self._history.append({"role": "user", "content": text})
        self._steps = 0
        self._busy = True
        self.stop_button.setVisible(True)
        self._refresh_state()
        self._call_model()

    def _system(self) -> str:
        org = self._controller.orgs.get(self._org_id())
        name = org.name if org else "the org"
        return chat_tools.system_prompt(name, org.org_type if org else "", org.api_version if org else "v62.0")

    def _call_model(self) -> None:
        key = self._chat.api_key()
        if not key:
            self._fail("Add your Anthropic API key in the Chat panel first.")
            return
        tools = chat_tools.TOOLS if self._steps < chat_tools.MAX_STEPS else []
        system, history, model, factory = self._system(), list(self._history), self._chat.model(), self._client_factory
        gen = self._gen
        self.status.setText("Thinking…")
        job = _ModelJob(lambda: llm.create_message(key, model, system, history, tools, factory))
        self._jobs.add(job)
        job.signals.done.connect(lambda r, j=job, g=gen: self._model_done(j, g, r))
        job.signals.failed.connect(lambda m, j=job, g=gen: self._model_failed(j, g, m))
        QThreadPool.globalInstance().start(job)

    def _model_done(self, job: _ModelJob, gen: int, reply: llm.Reply) -> None:
        self._jobs.discard(job)
        if gen != self._gen:
            return
        self._history.append({"role": "assistant", "content": reply.content})
        if reply.text.strip():
            self._add(self._bubble(reply.text.strip(), "assistant", markdown=True))
        if reply.tool_uses:
            self._steps += 1
            self._pending = list(reply.tool_uses)
            self._results = []
            self._run_next_tool()
        else:
            self._finish()

    def _model_failed(self, job: _ModelJob, gen: int, message: str) -> None:
        self._jobs.discard(job)
        if gen != self._gen:
            return
        self._fail(message)

    def _fail(self, message: str) -> None:
        self._busy = False
        self.stop_button.setVisible(False)
        self._note("⚠ " + redact(message))
        self.status.setText("")
        self._refresh_state()

    def _finish(self) -> None:
        self._busy = False
        self.stop_button.setVisible(False)
        self.status.setText("")
        self._refresh_state()

    # ---------------------------------------------------------------- tools
    def _run_next_tool(self) -> None:
        if not self._pending:
            self._history.append({"role": "user", "content": self._results})
            self._results = []
            self._call_model()
            return
        use = self._pending.pop(0)
        self._block = _ToolBlock(chat_tools.summarize_call(use.name, use.input))
        self._add(self._block)
        self.status.setText("Running " + use.name + "…")
        gen = self._gen
        block = self._block

        def finish(text: str, error: bool) -> None:
            if gen != self._gen:
                return
            block.set_result(text, error)
            self._results.append({"type": "tool_result", "tool_use_id": use.id, "content": text, "is_error": error})
            self._run_next_tool()

        try:
            plan = chat_tools.plan(use.name, use.input)
        except (chat_tools.ToolError, ValueError) as exc:
            finish(str(exc), True)
            return
        oid = self._org_id()

        def ok(resp) -> None:
            try:
                finish(plan.shape(resp), False)
            except (chat_tools.ToolError, ValueError) as exc:
                finish(redact(str(exc)), True)

        def err(message: str) -> None:
            finish(redact(message), True)

        self._controller.run_spec(self, plan.spec, ok, err, org_id=oid, record=False)
