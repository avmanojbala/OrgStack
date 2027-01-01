"""Glue between request tabs, the selected org's session and the HTTP worker."""

from __future__ import annotations

import logging

from PySide6.QtCore import QObject, QThreadPool, Signal

from security.credential_store import CredentialStoreError
from services.auth_service import AuthService
from services.environment_service import EnvironmentService
from services.history_service import HistoryService
from services.limits import parse_api_usage
from services.org_service import OrgService
from services.request_service import RequestError, prepare
from services.versions import normalize_version
from ui.request_tab import RequestTab
from ui.request_worker import RequestWorker


log = logging.getLogger(__name__)


class RequestController(QObject):
    api_usage = Signal(str, int, int)  # org name, used, max (from the Sforce-Limit-Info header)

    def __init__(
        self,
        orgs: OrgService,
        auth: AuthService,
        client_factory=None,
        parent=None,
        environments: EnvironmentService | None = None,
        history: HistoryService | None = None,
        console=None,
    ) -> None:
        super().__init__(parent)
        self._orgs, self._auth = orgs, auth
        self._envs, self._history = environments, history
        self._client_factory = client_factory
        self.console = console  # ConsoleLog or None
        self._running: dict = {}
        self._version_override: str | None = None

    @property
    def orgs(self) -> OrgService:
        return self._orgs

    @property
    def version_override(self) -> str | None:
        """Session-wide API version that replaces each org's own (None = use the org's setting)."""
        return self._version_override

    def set_version_override(self, version: str | None) -> None:
        self._version_override = normalize_version(version) if version else None

    def variable_names(self) -> set[str]:
        """Names (never values) of variables that would resolve right now. Does not read the keychain."""
        names: set[str] = set()
        env_id = self._envs.active_id() if self._envs else None
        if env_id is not None:
            names.update(self._envs.variable_names(env_id))
        org = self._orgs.active_org()
        if org is not None:
            names.update({"api_version", "login_url", "org_name"})
            if self._auth.session_for(org.id):
                names.update({"instance_url", "access_token"})
        return names

    def variables(self, org_id: int | None = None, version: str | None = None) -> tuple[dict[str, str], list[str], int | None]:
        """Environment variables overlaid by an org's built-ins (built-ins win). UI thread only.

        ``org_id`` defaults to the active org; ``version`` (if given) beats the session override and the org's setting.
        """
        env = self._envs.active_variables() if self._envs else {}
        org = self._orgs.get(org_id) if org_id is not None else self._orgs.active_org()
        if org is None:
            return dict(env), [], None
        session = self._auth.session_for(org.id)
        api_version = normalize_version(version) if version else (self._version_override or org.api_version or "v62.0")
        v = {**env, "api_version": api_version, "login_url": org.login_url, "org_name": org.name}
        trusted = [org.login_url]
        if session:
            v["instance_url"] = session.instance_url.rstrip("/")
            v["access_token"] = session.access_token
            trusted.append(session.instance_url)
        return v, trusted, org.id

    def send(self, tab: RequestTab) -> None:
        if tab in self._running:
            return
        spec = tab.spec()
        try:
            variables, trusted, org_id = self.variables()
            prepared = prepare(spec, variables, trusted)
        except CredentialStoreError as exc:
            tab.response.show_error(f"Could not read environment secrets: {exc}")
            return
        except RequestError as exc:
            tab.response.show_error(str(exc))
            return
        worker = RequestWorker(prepared, self._client_factory)
        org = self._orgs.get(org_id) if org_id is not None else None
        org_name = org.name if org else ""
        entry = self.console.start(prepared, org_name) if self.console else None
        worker.signals.succeeded.connect(lambda resp, t=tab, o=org_id, sp=spec, n=org_name, en=entry: self._done(t, resp, o, sp, n, en))
        worker.signals.failed.connect(lambda msg, t=tab, sp=spec, n=org_name, en=entry: self._failed(t, msg, sp, n, en))
        self._running[tab] = worker
        tab.set_busy(True)
        tab.response.show_error("Sending…")
        QThreadPool.globalInstance().start(worker)

    @property
    def client_factory(self):
        """The HTTP client factory (None = default, TLS-verifying client)."""
        return self._client_factory

    def run_spec(self, owner, spec, on_success, on_error, content: bytes | None = None,
                 org_id: int | None = None, version: str | None = None, record: bool = True) -> bool:
        """Run ``spec`` for a tool tab (SOQL/REST/Apex). One request per ``owner`` at a time.

        ``content`` replaces the request body after variable resolution. ``org_id`` / ``version`` target a specific org
        or API version instead of the active one (used by org comparison). Callbacks run on the UI thread.
        Returns False if it could not start (``on_error`` was called).
        """
        if owner in self._running:
            return False
        try:
            variables, trusted, org_id = self.variables(org_id, version)
            prepared = prepare(spec, variables, trusted)
            if callable(content):  # built from the resolved variables (e.g. a SOAP header that needs the session)
                prepared.content = content(variables)
            elif content is not None:  # data payload (e.g. bulk CSV): sent verbatim, never variable-expanded
                prepared.content = content
        except CredentialStoreError as exc:
            on_error(f"Could not read environment secrets: {exc}")
            return False
        except (RequestError, ValueError) as exc:
            on_error(str(exc))
            return False
        org = self._orgs.get(org_id) if org_id is not None else None
        org_name = org.name if org else ""
        worker = RequestWorker(prepared, self._client_factory)
        entry = self.console.start(prepared, org_name) if self.console else None

        def done(resp) -> None:
            self._running.pop(owner, None)
            if self.console:
                self.console.succeed(entry, resp)
            if record:
                self._record(spec, org_name, status=resp.status_code, elapsed_ms=resp.elapsed_ms, size=resp.size)
            self._note_usage(resp, org_name)
            if resp.status_code == 401 and org_id is not None and self._auth.session_for(org_id):
                self._auth.invalidate(org_id)
            try:
                on_success(resp)
            except RuntimeError:  # tab closed mid-request
                pass

        def failed(message: str) -> None:
            self._running.pop(owner, None)
            if self.console:
                self.console.fail(entry, message)
            if record:
                self._record(spec, org_name, error=message)
            try:
                on_error(message)
            except RuntimeError:
                pass

        worker.signals.succeeded.connect(done)
        worker.signals.failed.connect(failed)
        self._running[owner] = worker
        QThreadPool.globalInstance().start(worker)
        return True

    def cancel_owner(self, owner) -> None:
        worker = self._running.get(owner)
        if worker:
            worker.cancel_event.set()

    def is_running(self, owner) -> bool:
        return owner in self._running

    def cancel(self, tab: RequestTab) -> None:
        worker = self._running.get(tab)
        if worker:
            worker.cancel_event.set()

    def _release(self, tab: RequestTab) -> None:
        self._running.pop(tab, None)
        try:
            tab.set_busy(False)
        except RuntimeError:  # tab was closed mid-request
            pass

    def _note_usage(self, resp, org_name: str) -> None:
        usage = parse_api_usage(resp.headers)
        if usage:
            self.api_usage.emit(org_name, *usage)

    def _record(self, spec, org_name: str, **result) -> None:
        if self._history is not None:
            try:
                self._history.add(spec, org_name, **result)
            except Exception:  # history must never break sending
                log.exception("Could not record history")

    def _done(self, tab: RequestTab, resp, org_id: int | None, spec=None, org_name: str = "", entry=None) -> None:
        self._release(tab)
        if self.console:
            self.console.succeed(entry, resp)
        if spec is not None:
            self._record(spec, org_name, status=resp.status_code, elapsed_ms=resp.elapsed_ms, size=resp.size)
        self._note_usage(resp, org_name)
        try:
            tab.response.show_response(resp)
            if spec is not None and getattr(spec, "tests", "").strip():
                from services.assertions import run_tests
                tab.response.set_test_results(run_tests(spec.tests, resp))
        except RuntimeError:
            return
        if resp.status_code == 401 and org_id is not None and self._auth.session_for(org_id):
            self._auth.invalidate(org_id)  # token rejected: show "Not authenticated"; user reconnects

    def _failed(self, tab: RequestTab, message: str, spec=None, org_name: str = "", entry=None) -> None:
        self._release(tab)
        if self.console:
            self.console.fail(entry, message)
        if spec is not None:
            self._record(spec, org_name, error=message)
        try:
            tab.response.show_error(message)
        except RuntimeError:
            pass
