"""Runs one HTTP request off the UI thread."""

from __future__ import annotations

import threading

from PySide6.QtCore import QObject, QRunnable, Signal

from services.request_service import PreparedRequest, RequestError, execute


class _Signals(QObject):
    succeeded = Signal(object)  # ResponseData
    failed = Signal(str)


class RequestWorker(QRunnable):
    def __init__(self, request: PreparedRequest, client_factory=None) -> None:
        super().__init__()
        self.request = request
        self._client_factory = client_factory
        self.signals = _Signals()
        self.cancel_event = threading.Event()
        self.setAutoDelete(False)

    def run(self) -> None:
        try:
            kwargs = {"client_factory": self._client_factory} if self._client_factory else {}
            resp = execute(self.request, cancel=self.cancel_event, **kwargs)
        except RequestError as exc:
            self.signals.failed.emit(str(exc))
        except Exception as exc:  # noqa: BLE001 - never let a worker die silently
            self.signals.failed.emit(f"Unexpected error: {exc.__class__.__name__}")
        else:
            self.signals.succeeded.emit(resp)
