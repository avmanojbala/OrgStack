"""Runs an AuthJob off the UI thread."""

from __future__ import annotations

import threading

from PySide6.QtCore import QObject, QRunnable, Signal

from integrations.oauth import AuthError
from security.redact import redact
from services.auth_service import AuthJob


class _Signals(QObject):
    open_url = Signal(str)
    succeeded = Signal(object)  # AuthResult
    failed = Signal(str)


class AuthWorker(QRunnable):
    def __init__(self, job: AuthJob) -> None:
        super().__init__()
        self.job = job
        self.signals = _Signals()
        self.cancel_event = threading.Event()
        self.setAutoDelete(False)  # we hold the signals object; owner releases the worker

    def run(self) -> None:
        try:
            result = self.job.run(self.signals.open_url.emit, self.cancel_event)
        except AuthError as exc:
            self.signals.failed.emit(str(exc))
        except Exception as exc:  # noqa: BLE001 – surface anything, redacted
            self.signals.failed.emit(redact(f"Unexpected error: {exc.__class__.__name__}: {exc}"))
        else:
            self.signals.succeeded.emit(result)
