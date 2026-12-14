"""Platform Events / Change Data Capture: live subscriber (CometD) and event publisher."""

from __future__ import annotations

import json
import time

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal
from PySide6.QtWidgets import (
    QComboBox, QHBoxLayout, QLabel, QLineEdit, QPlainTextEdit, QPushButton, QSplitter, QTableWidget,
    QTableWidgetItem, QVBoxLayout,
)
from PySide6.QtCore import Qt

from services import salesforce_api as sf
from services.request_service import ResponseData
from services.streaming import REPLAY_ALL, REPLAY_NEW, EventStream, StreamError, validate_channel
from ui.tool_tabs import ToolTab, _mono

MAX_EVENTS = 1000


class _Sig(QObject):
    event = Signal(object)
    status = Signal(str)
    finished = Signal(str)  # "" or error message


class _StreamWorker(QRunnable):
    def __init__(self, stream: EventStream, channel: str, replay: int) -> None:
        super().__init__()
        self.stream, self.channel, self.replay = stream, channel, replay
        self.signals = _Sig()
        self.setAutoDelete(False)

    def run(self) -> None:
        try:
            self.stream.run(self.channel, self.replay, self.signals.event.emit, self.signals.status.emit)
        except StreamError as exc:
            self.signals.finished.emit(str(exc))
        except Exception as exc:  # noqa: BLE001
            self.signals.finished.emit(f"Unexpected error: {exc.__class__.__name__}")
        else:
            self.signals.finished.emit("")


class EventsTab(ToolTab):
    def __init__(self, controller, parent=None) -> None:
        super().__init__(controller, parent)
        self._worker: _StreamWorker | None = None
        self._events: list[dict] = []

        self.channel_input = QLineEdit()
        self.channel_input.setPlaceholderText("/event/My_Event__e  or  /data/AccountChangeEvent")
        self.replay_combo = QComboBox()
        self.replay_combo.addItems(["New events only", "All retained (24 h)"])
        self.subscribe_button = QPushButton("Subscribe")
        self.subscribe_button.setObjectName("SendButton")
        self.clear_button = QPushButton("Clear")
        bar = QHBoxLayout()
        bar.addWidget(self.channel_input, 1)
        bar.addWidget(self.replay_combo)
        bar.addWidget(self.subscribe_button)
        bar.addWidget(self.clear_button)

        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["Time", "Replay Id", "Payload"])
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.detail = QPlainTextEdit()
        self.detail.setReadOnly(True)
        _mono(self.detail)

        self.publish_name = QLineEdit()
        self.publish_name.setPlaceholderText("Event API name, e.g. My_Event__e")
        self.publish_body = QPlainTextEdit()
        self.publish_body.setPlaceholderText('{"Message__c": "hello"}  (JSON fields of the platform event)')
        self.publish_body.setMaximumHeight(70)
        _mono(self.publish_body)
        self.publish_button = QPushButton("Publish")

        self.status = QLabel("Subscribe to see events as they arrive; Publish sends one event to the active org.")
        self.status.setObjectName("PanelHint")
        self.status.setWordWrap(True)

        split = QSplitter(Qt.Orientation.Vertical)
        split.addWidget(self.table)
        split.addWidget(self.detail)
        split.setChildrenCollapsible(False)
        pub = QHBoxLayout()
        pub.addWidget(self.publish_name, 1)
        pub.addWidget(self.publish_button)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 12, 12, 8)
        lay.addLayout(bar)
        lay.addWidget(split, 1)
        lay.addLayout(pub)
        lay.addWidget(self.publish_body)
        lay.addWidget(self.status)

        self.subscribe_button.clicked.connect(lambda: self.cancel() if self._worker else self.run())
        self.clear_button.clicked.connect(self._clear)
        self.publish_button.clicked.connect(self.publish)
        self.table.itemSelectionChanged.connect(self._show_detail)

    def tab_title(self) -> str:
        ch = self.channel_input.text().strip().rsplit("/", 1)[-1]
        return f"Events: {ch}" if ch else "Platform Events"

    # -- subscribe --------------------------------------------------------------------
    def run(self) -> None:
        if self._worker is not None:
            return
        try:
            channel = validate_channel(self.channel_input.text())
        except ValueError as exc:
            self.status.setText(str(exc))
            return
        variables, _trusted, org_id = self._controller.variables()
        if org_id is None or not variables.get("access_token"):
            self.status.setText("No active session. Connect to the selected org first.")
            return
        try:
            stream = EventStream(variables["instance_url"], variables.get("api_version", "v62.0"),
                                 variables["access_token"], self._controller.client_factory)
        except StreamError as exc:
            self.status.setText(str(exc))
            return
        replay = REPLAY_ALL if self.replay_combo.currentIndex() == 1 else REPLAY_NEW
        w = _StreamWorker(stream, channel, replay)
        w.signals.event.connect(self._on_event)
        w.signals.status.connect(self.status.setText)
        w.signals.finished.connect(self._on_finished)
        self._worker = w
        self.subscribe_button.setText("Stop")
        self.title_changed.emit(self.tab_title())
        QThreadPool.globalInstance().start(w)

    def cancel(self) -> None:
        if self._worker is not None:
            self._worker.stream.stop()

    def _on_finished(self, error: str) -> None:
        self._worker = None
        self.subscribe_button.setText("Subscribe")
        self.status.setText(error or "Stopped.")

    def _on_event(self, msg: dict) -> None:
        data = msg.get("data") or {}
        replay = (data.get("event") or {}).get("replayId", "")
        payload = data.get("payload", data)
        self._events.append(msg)
        if len(self._events) > MAX_EVENTS:
            del self._events[0]
            self.table.removeRow(0)
        r = self.table.rowCount()
        self.table.insertRow(r)
        for j, v in enumerate((time.strftime("%H:%M:%S"), str(replay), json.dumps(payload, separators=(",", ":"))[:500])):
            self.table.setItem(r, j, QTableWidgetItem(v))
        self.table.scrollToBottom()

    def _show_detail(self) -> None:
        rows = self.table.selectionModel().selectedRows()
        if rows and rows[0].row() < len(self._events):
            self.detail.setPlainText(json.dumps(self._events[rows[0].row()].get("data"), indent=2))

    def _clear(self) -> None:
        self._events.clear()
        self.table.setRowCount(0)
        self.detail.clear()

    # -- publish ----------------------------------------------------------------------
    def publish(self) -> None:
        import re
        name = self.publish_name.text().strip()
        body = self.publish_body.toPlainText().strip()
        if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*__e", name):
            self.status.setText("Enter the platform event API name (ending in __e).")
            return
        try:
            if not isinstance(json.loads(body), dict):
                raise ValueError("Body must be a JSON object.")
        except ValueError as exc:
            self.status.setText(f"Invalid event body: {exc}")
            return
        spec = sf.endpoint_spec("POST", f"/services/data/{{{{api_version}}}}/sobjects/{name}", body)
        self.status.setText("Publishing…")
        self._controller.run_spec(("publish", self), spec, self._published,
                                  lambda m: self.status.setText(m))

    def _published(self, resp: ResponseData) -> None:
        if resp.status_code in (200, 201):
            self.status.setText("Event published.")
        else:
            self.status.setText(sf.api_error_message(resp.text(), resp.status_code))
