"""Authentication orchestration for the selected Salesforce org.

Threading model: network work runs in an ``AuthJob`` (safe to run on a worker
thread; it touches neither SQLite nor the keychain). Everything that does —
reading secrets, persisting results — happens on the calling (UI) thread in
``create_job`` / ``complete``.

Token policy: the refresh token goes to the OS keychain; access tokens are kept
in memory only and expire after ``SESSION_TTL_S`` (Salesforce default session
timeout is 2h), after which ``session_for`` returns None and callers re-auth.
"""

from __future__ import annotations

import secrets
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from urllib.parse import urlparse

import httpx
from PySide6.QtCore import QObject, Signal

from database.models import SESSION_ID_FLOW, STATUS_CONNECTED, STATUS_NOT_AUTHENTICATED, Org
from integrations import oauth
from integrations.jwt_auth import build_assertion
from integrations.oauth import AuthError, TokenSet
from integrations.oauth_callback import wait_for_code
from security import credential_store as cs
from security.credential_store import CredentialStore
from services.org_service import OrgService

SESSION_TTL_S = 90 * 60
HTTP_TIMEOUT_S = 30

HttpFactory = Callable[[], httpx.Client]

MAX_SESSION_ID_LEN = 1024


def clean_session_id(raw: str) -> str:
    """Normalise a pasted session ID (strip whitespace / 'Bearer ' prefix) or raise AuthError."""
    text = (raw or "").strip()
    if text.lower().startswith("bearer "):
        text = text[7:].strip()
    if not text:
        raise AuthError("Paste a session ID first.")
    if len(text) > MAX_SESSION_ID_LEN or any(ch.isspace() for ch in text):
        raise AuthError("That does not look like a session ID (it must be a single token).")
    return text


def default_http_factory() -> httpx.Client:
    # verify=True is the default; never disabled (security requirement).
    return httpx.Client(timeout=HTTP_TIMEOUT_S, follow_redirects=False)


@dataclass
class Session:
    org_id: int
    access_token: str
    instance_url: str
    obtained_at: float

    def __repr__(self) -> str:
        return f"Session(org_id={self.org_id}, instance_url={self.instance_url!r})"

    def expired(self, now: float | None = None) -> bool:
        return (now or time.time()) - self.obtained_at > SESSION_TTL_S


@dataclass
class AuthResult:
    org_id: int
    tokens: TokenSet
    sf_org_id: str
    username: str


@dataclass
class AuthJob:
    """Self-contained unit of work for a background thread."""

    org: Org
    secrets: dict[str, str]
    http_factory: HttpFactory
    session_id: str = field(default="", repr=False)  # pasted session ID: memory only, never persisted

    def run(
        self, open_url: Callable[[str], None] = lambda _u: None, cancel: threading.Event | None = None
    ) -> AuthResult:
        org = self.org
        if org.auth_flow == SESSION_ID_FLOW:
            return self._run_session_id()
        with self.http_factory() as client:
            tokens = self._obtain(client, org, open_url, cancel)
            if not tokens.instance_url:
                raise AuthError("Salesforce did not return an instance URL.")
            info = oauth.fetch_userinfo(client, tokens.instance_url, tokens.access_token)
        return AuthResult(
            org_id=org.id,
            tokens=tokens,
            sf_org_id=info.get("organization_id", ""),
            username=info.get("preferred_username", "") or info.get("email", ""),
        )

    def _run_session_id(self) -> AuthResult:
        org = self.org
        token = clean_session_id(self.session_id)
        with self.http_factory() as client:
            info = oauth.fetch_org_identity(client, org.login_url, token, org.api_version)
        self.session_id = ""  # the job must not keep the secret around
        return AuthResult(
            org_id=org.id,
            tokens=TokenSet(access_token=token, instance_url=org.login_url.rstrip("/"), issued_at=time.time()),
            sf_org_id=info.get("organization_id", ""),
            username=info.get("preferred_username", ""),
        )

    def _obtain(self, client, org: Org, open_url, cancel) -> TokenSet:
        flow, s = org.auth_flow, self.secrets
        if flow == "Authorization Code + PKCE":
            if s.get(cs.REFRESH_TOKEN):
                try:
                    return oauth.refresh_access_token(
                        client, org.login_url, org.client_id, s[cs.REFRESH_TOKEN], s.get(cs.CLIENT_SECRET, "")
                    )
                except AuthError:
                    pass  # revoked/expired refresh token → interactive login
            return self._pkce(client, org, open_url, cancel)
        if flow == "JWT Bearer":
            if not s.get(cs.PRIVATE_KEY):
                raise AuthError("No private key stored. Add one under Credentials.")
            assertion = build_assertion(
                org.client_id, org.username, org.audience or org.login_url, s[cs.PRIVATE_KEY]
            )
            return oauth.jwt_bearer(client, org.login_url, assertion)
        if flow == "Client Credentials":
            host = urlparse(org.login_url).hostname or ""
            if host in ("login.salesforce.com", "test.salesforce.com"):
                raise AuthError(
                    "Client Credentials needs your My Domain URL as the Login URL "
                    "(e.g. https://mydomain.my.salesforce.com), not login/test.salesforce.com."
                )
            if not s.get(cs.CLIENT_SECRET):
                raise AuthError("No Consumer Secret stored. Add one under Credentials.")
            return oauth.client_credentials(client, org.login_url, org.client_id, s[cs.CLIENT_SECRET])
        if flow == "Username-Password (legacy)":
            if not s.get(cs.PASSWORD) or not s.get(cs.CLIENT_SECRET):
                raise AuthError("Password (+ security token) and Consumer Secret are required.")
            return oauth.username_password(
                client, org.login_url, org.client_id, s[cs.CLIENT_SECRET], org.username, s[cs.PASSWORD]
            )
        raise AuthError(f"Unsupported auth flow: {flow}")

    def _pkce(self, client, org: Org, open_url, cancel) -> TokenSet:
        verifier, challenge = oauth.generate_pkce()
        state = secrets.token_urlsafe(24)
        url = oauth.build_authorize_url(
            org.login_url, org.client_id, org.callback_url, org.scopes or "api refresh_token", state, challenge
        )
        code = wait_for_code(org.callback_url, state, lambda: open_url(url), cancel=cancel)
        return oauth.exchange_code(
            client, org.login_url, org.client_id, org.callback_url, code, verifier,
            self.secrets.get(cs.CLIENT_SECRET, ""),
        )


class AuthService(QObject):
    session_changed = Signal(int)  # org_id

    def __init__(
        self, orgs: OrgService, store: CredentialStore,
        http_factory: HttpFactory = default_http_factory, parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._orgs = orgs
        self._store = store
        self._http_factory = http_factory
        self._sessions: dict[int, Session] = {}
        orgs.reset_statuses()

    # -- credentials (UI thread) ------------------------------------------
    @property
    def store(self) -> CredentialStore:
        return self._store

    def has_credential(self, org_id: int, kind: str) -> bool:
        return bool(self._store.get(org_id, kind))

    # -- session lifecycle (UI thread) ------------------------------------
    def create_job(self, org: Org, session_id: str = "") -> AuthJob:
        if org.auth_flow == SESSION_ID_FLOW:
            # Never touches the keychain: the pasted session ID lives only in this job and the Session.
            return AuthJob(org=org, secrets={}, http_factory=self._http_factory, session_id=session_id)
        kinds = (cs.CLIENT_SECRET, cs.PRIVATE_KEY, cs.PASSWORD, cs.REFRESH_TOKEN)
        found = {k: v for k in kinds if (v := self._store.get(org.id, k))}
        return AuthJob(org=org, secrets=found, http_factory=self._http_factory)

    def _drop(self, org_id: int) -> Session | None:
        """Remove a session and blank its token so no reference keeps the secret alive."""
        session = self._sessions.pop(org_id, None)
        if session:
            session.access_token = ""
        return session

    def _drop_keep_token(self, org_id: int) -> Session | None:
        return self._sessions.pop(org_id, None)

    def wipe_all(self) -> None:
        """Discard every in-memory session (called on quit). Safe if the database is already closed."""
        ids = list(self._sessions)
        for org_id in ids:
            self._drop(org_id)
        for org_id in ids:
            try:
                self._orgs.set_connection(org_id, STATUS_NOT_AUTHENTICATED)
            except Exception:  # noqa: BLE001 - quitting; the DB may be closed already
                pass

    def complete(self, result: AuthResult) -> Session:
        if result.tokens.refresh_token:
            self._store.set(result.org_id, cs.REFRESH_TOKEN, result.tokens.refresh_token)
        session = Session(
            org_id=result.org_id,
            access_token=result.tokens.access_token,
            instance_url=result.tokens.instance_url,
            obtained_at=time.time(),
        )
        self._sessions[result.org_id] = session
        self._orgs.set_connection(
            result.org_id, STATUS_CONNECTED, result.sf_org_id, session.instance_url, result.username
        )
        self.session_changed.emit(result.org_id)
        return session

    def fail(self, org_id: int) -> None:
        self._drop(org_id)
        self._orgs.set_connection(org_id, "error")
        self.session_changed.emit(org_id)

    def session_for(self, org_id: int) -> Session | None:
        """Live session or None (never connected / expired → caller should re-authenticate)."""
        session = self._sessions.get(org_id)
        if session and session.expired():
            self._drop(org_id)
            self._orgs.set_connection(org_id, STATUS_NOT_AUTHENTICATED)
            self.session_changed.emit(org_id)
            return None
        return session

    def invalidate(self, org_id: int) -> None:
        """Drop a session the server rejected (401); the refresh token is kept for silent reconnect."""
        if self._drop(org_id):
            self._orgs.set_connection(org_id, STATUS_NOT_AUTHENTICATED)
            self.session_changed.emit(org_id)

    def disconnect(self, org: Org, forget_refresh_token: bool = True) -> None:
        session = self._drop_keep_token(org.id)
        if session and org.auth_flow != SESSION_ID_FLOW:  # a pasted session is the user's own; don't kill it
            with self._http_factory() as client:
                oauth.revoke(client, org.login_url, session.access_token)
        if session:
            session.access_token = ""
        if forget_refresh_token:
            self._store.delete(org.id, cs.REFRESH_TOKEN)
        self._orgs.set_connection(org.id, STATUS_NOT_AUTHENTICATED)
        self.session_changed.emit(org.id)

    def forget_org(self, org_id: int) -> None:
        """Remove all keychain entries for a deleted org."""
        self._drop(org_id)
        cs.delete_all(self._store, org_id)
