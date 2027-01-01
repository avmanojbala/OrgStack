"""Phase 3 tests: OAuth helpers, JWT, callback server, AuthService, redaction.

No real network, keychain or Salesforce org is touched: HTTP uses
httpx.MockTransport, secrets use MemoryCredentialStore, DB is in-memory.
"""

from __future__ import annotations

import json
import logging
import socket
import threading
import time
import urllib.request
from urllib.parse import parse_qs, urlparse

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from database.db import Database
from database.models import Org
from integrations import oauth
from integrations.jwt_auth import build_assertion
from integrations.oauth import AuthError
from integrations.oauth_callback import validate_redirect_uri, wait_for_code
from security import credential_store as cs
from security.credential_store import MemoryCredentialStore
from security.redact import RedactingFilter, redact
from services import auth_service
from services.auth_service import AuthService
from services.org_service import OrgService

LOGIN = "https://login.salesforce.com"
INSTANCE = "https://acme.my.salesforce.com"
SECRET_AT = "00D5g000001AbCd!AQEAQsecretaccesstokenvalue123456"


# -- helpers ------------------------------------------------------------------
def make_pem() -> tuple[str, bytes]:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    priv = key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    ).decode()
    pub = key.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
    )
    return priv, pub


class Recorder:
    """MockTransport handler that records requests and serves Salesforce-like responses."""

    def __init__(self, token_status=200, token_body=None):
        self.requests: list[httpx.Request] = []
        self.token_status = token_status
        self.token_body = token_body or {
            "access_token": SECRET_AT, "refresh_token": "5Aep861refresh", "instance_url": INSTANCE,
            "scope": "api refresh_token", "token_type": "Bearer",
        }

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        path = request.url.path
        if path.endswith("/token"):
            return httpx.Response(self.token_status, json=self.token_body)
        if path.endswith("/userinfo"):
            return httpx.Response(200, json={"organization_id": "00D000000000001", "preferred_username": "a@b.com"})
        return httpx.Response(200)

    def form(self, index=0) -> dict[str, str]:
        return {k: v[0] for k, v in parse_qs(self.requests[index].content.decode()).items()}

    def factory(self):
        return lambda: httpx.Client(transport=httpx.MockTransport(self))


def client_for(rec: Recorder) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(rec))


@pytest.fixture
def env():
    db = Database(":memory:")
    orgs = OrgService(db)
    store = MemoryCredentialStore()
    rec = Recorder()
    auth = AuthService(orgs, store, rec.factory())
    yield orgs, store, rec, auth, db
    db.close()


def add_org(orgs: OrgService, flow: str, **kw) -> Org:
    base = dict(name=f"org-{flow[:3]}", org_type="Production", login_url=LOGIN, auth_flow=flow, client_id="CID")
    base.update(kw)
    return orgs.add(Org(**base))


# -- PKCE ---------------------------------------------------------------------
def test_pkce_rfc7636_vector():
    verifier = "dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk"
    assert oauth.pkce_challenge(verifier) == "E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM"


def test_generate_pkce_is_valid_and_random():
    v1, c1 = oauth.generate_pkce()
    v2, _ = oauth.generate_pkce()
    assert 43 <= len(v1) <= 128 and v1 != v2
    assert oauth.pkce_challenge(v1) == c1


def test_authorize_url_has_pkce_and_state():
    url = oauth.build_authorize_url(LOGIN, "CID", "http://localhost:8080/callback", "api", "st", "chal")
    q = {k: v[0] for k, v in parse_qs(urlparse(url).query).items()}
    assert q["code_challenge_method"] == "S256" and q["state"] == "st" and q["code_challenge"] == "chal"
    assert "client_secret" not in q and "code_verifier" not in q


# -- token endpoint helpers ----------------------------------------------------
def test_refresh_keeps_old_refresh_token_when_not_returned():
    rec = Recorder(token_body={"access_token": "newAT", "instance_url": INSTANCE})
    t = oauth.refresh_access_token(client_for(rec), LOGIN, "CID", "old-refresh")
    assert t.access_token == "newAT" and t.refresh_token == "old-refresh"
    assert rec.form()["grant_type"] == "refresh_token"


def test_exchange_code_sends_verifier():
    rec = Recorder()
    oauth.exchange_code(client_for(rec), LOGIN, "CID", "http://localhost:8080/callback", "CODE", "VER")
    f = rec.form()
    assert f["grant_type"] == "authorization_code" and f["code_verifier"] == "VER" and "client_secret" not in f


def test_error_messages_are_redacted_and_hinted():
    rec = Recorder(
        token_status=400,
        token_body={"error": "invalid_grant", "error_description": f"bad assertion access_token={SECRET_AT}"},
    )
    with pytest.raises(AuthError) as ei:
        oauth.jwt_bearer(client_for(rec), LOGIN, "assertion")
    assert SECRET_AT not in str(ei.value) and "pre-authorized" in str(ei.value)


def test_tokenset_repr_hides_tokens():
    t = oauth.TokenSet(access_token=SECRET_AT, instance_url=INSTANCE, refresh_token="RT123456")
    assert SECRET_AT not in repr(t) and "RT123456" not in repr(t)


def test_network_error_becomes_auth_error():
    def boom(_req):
        raise httpx.ConnectError("down")
    client = httpx.Client(transport=httpx.MockTransport(boom))
    with pytest.raises(AuthError):
        oauth.client_credentials(client, INSTANCE, "CID", "sec")


def test_default_http_client_verifies_tls():
    with auth_service.default_http_factory() as c:
        assert c.follow_redirects is False
        # httpx exposes the SSL context on the transport pool; verification must be on.
        ctx = c._transport._pool._ssl_context  # noqa: SLF001
        import ssl
        assert ctx.verify_mode == ssl.CERT_REQUIRED


# -- JWT ----------------------------------------------------------------------
def test_jwt_assertion_claims_and_signature():
    priv, pub = make_pem()
    token = build_assertion("CID", "user@acme.com", LOGIN, priv)
    claims = jwt.decode(token, pub, algorithms=["RS256"], audience=LOGIN)
    assert claims["iss"] == "CID" and claims["sub"] == "user@acme.com"
    assert 0 < claims["exp"] - time.time() <= 300


def test_jwt_bad_key_is_auth_error_without_key_leak():
    with pytest.raises(AuthError) as ei:
        build_assertion("CID", "u", LOGIN, "-----BEGIN PRIVATE KEY-----\nnotakey\n-----END PRIVATE KEY-----")
    assert "notakey" not in str(ei.value)


# -- callback server -----------------------------------------------------------
def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def hit(url: str) -> None:
    try:
        urllib.request.urlopen(url, timeout=3).read()
    except Exception:  # noqa: BLE001 - 400 responses raise; irrelevant here
        pass


def test_validate_redirect_uri():
    assert validate_redirect_uri("http://localhost:8080/callback")[1] == 8080
    for bad in ("https://localhost:8080/cb", "http://example.com:8080/cb", "http://localhost/cb"):
        with pytest.raises(AuthError):
            validate_redirect_uri(bad)


def test_callback_ignores_forged_state_then_accepts_valid():
    port = free_port()
    base = f"http://127.0.0.1:{port}/callback"

    def browser():
        hit(f"{base}?code=EVIL&state=wrong")
        hit(f"{base}?code=GOOD&state=right")

    code = wait_for_code(base, "right", lambda: threading.Thread(target=browser, daemon=True).start(), timeout_s=10)
    assert code == "GOOD"


def test_callback_reports_provider_error():
    port = free_port()
    base = f"http://127.0.0.1:{port}/callback"
    with pytest.raises(AuthError, match="access_denied"):
        wait_for_code(
            base, "s",
            lambda: threading.Thread(target=hit, args=(f"{base}?error=access_denied&error_description=no&state=s",), daemon=True).start(),
            timeout_s=10,
        )


def test_callback_timeout_and_cancel():
    port = free_port()
    with pytest.raises(AuthError, match="Timed out"):
        wait_for_code(f"http://127.0.0.1:{port}/cb", "s", lambda: None, timeout_s=0.5)
    cancel = threading.Event()
    cancel.set()
    with pytest.raises(AuthError, match="Cancelled"):
        wait_for_code(f"http://127.0.0.1:{port}/cb", "s", lambda: None, timeout_s=5, cancel=cancel)


# -- AuthService flows ----------------------------------------------------------
def test_client_credentials_requires_my_domain(env):
    orgs, store, rec, auth, _ = env
    org = add_org(orgs, "Client Credentials")
    store.set(org.id, cs.CLIENT_SECRET, "sec")
    with pytest.raises(AuthError, match="My Domain"):
        auth.create_job(org).run()
    assert rec.requests == []


def test_client_credentials_success_and_session(env):
    orgs, store, rec, auth, _ = env
    org = add_org(orgs, "Client Credentials", login_url=INSTANCE)
    store.set(org.id, cs.CLIENT_SECRET, "sec")
    result = auth.create_job(orgs.get(org.id)).run()
    assert rec.form()["grant_type"] == "client_credentials"
    auth.complete(result)
    assert orgs.get(org.id).status == "connected"
    assert orgs.get(org.id).instance_url == INSTANCE
    assert auth.session_for(org.id).access_token == SECRET_AT


def test_missing_credentials_give_clear_errors(env):
    orgs, _, _, auth, _ = env
    jwt_org = add_org(orgs, "JWT Bearer", name="j", username="u@x.com", audience=LOGIN)
    with pytest.raises(AuthError, match="private key"):
        auth.create_job(jwt_org).run()


def test_jwt_flow_end_to_end(env):
    orgs, store, rec, auth, _ = env
    priv, pub = make_pem()
    org = add_org(orgs, "JWT Bearer", username="u@x.com", audience=LOGIN)
    store.set(org.id, cs.PRIVATE_KEY, priv)
    auth.complete(auth.create_job(orgs.get(org.id)).run())
    f = rec.form()
    assert f["grant_type"].endswith("jwt-bearer")
    assert jwt.decode(f["assertion"], pub, algorithms=["RS256"], audience=LOGIN)["sub"] == "u@x.com"


def test_pkce_uses_stored_refresh_token_without_browser(env):
    orgs, store, rec, auth, _ = env
    org = add_org(orgs, "Authorization Code + PKCE", callback_url="http://localhost:8080/callback")
    store.set(org.id, cs.REFRESH_TOKEN, "stored-rt")
    opened: list[str] = []
    auth.complete(auth.create_job(orgs.get(org.id)).run(open_url=opened.append))
    assert opened == [] and rec.form()["grant_type"] == "refresh_token"
    assert store.get(org.id, cs.REFRESH_TOKEN) == "5Aep861refresh"  # rotated value saved


def test_pkce_full_browser_flow(env):
    orgs, store, rec, auth, _ = env
    port = free_port()
    cb = f"http://localhost:{port}/callback"
    org = add_org(orgs, "Authorization Code + PKCE", callback_url=cb)

    def open_url(url: str) -> None:
        q = {k: v[0] for k, v in parse_qs(urlparse(url).query).items()}
        assert q["code_challenge_method"] == "S256"
        threading.Thread(target=hit, args=(f"http://127.0.0.1:{port}/callback?code=AUTHCODE&state={q['state']}",), daemon=True).start()

    result = auth.create_job(orgs.get(org.id)).run(open_url=open_url)
    f = rec.form(0)
    assert f["code"] == "AUTHCODE" and f["code_verifier"]
    auth.complete(result)
    assert store.get(org.id, cs.REFRESH_TOKEN) == "5Aep861refresh"


def test_session_expiry_resets_status(env, monkeypatch):
    orgs, store, rec, auth, _ = env
    org = add_org(orgs, "Client Credentials", login_url=INSTANCE)
    store.set(org.id, cs.CLIENT_SECRET, "sec")
    auth.complete(auth.create_job(orgs.get(org.id)).run())
    real = time.time
    monkeypatch.setattr(time, "time", lambda: real() + auth_service.SESSION_TTL_S + 5)
    assert auth.session_for(org.id) is None
    assert orgs.get(org.id).status == "not_authenticated"


def test_disconnect_revokes_and_forgets_refresh_token(env):
    orgs, store, rec, auth, _ = env
    org = add_org(orgs, "Authorization Code + PKCE", callback_url="http://localhost:8080/callback")
    store.set(org.id, cs.REFRESH_TOKEN, "rt")
    auth.complete(auth.create_job(orgs.get(org.id)).run())
    auth.disconnect(orgs.get(org.id))
    assert rec.requests[-1].url.path.endswith("/revoke")
    assert store.get(org.id, cs.REFRESH_TOKEN) is None
    assert auth.session_for(org.id) is None and orgs.get(org.id).status == "not_authenticated"


def test_forget_org_clears_all_keychain_entries(env):
    orgs, store, _, auth, _ = env
    org = add_org(orgs, "JWT Bearer", username="u", audience=LOGIN)
    for kind in cs.ALL_KINDS:
        store.set(org.id, kind, "x")
    auth.forget_org(org.id)
    assert all(store.get(org.id, k) is None for k in cs.ALL_KINDS)


def test_startup_resets_stale_connected_status():
    db = Database(":memory:")
    orgs = OrgService(db)
    org = add_org(orgs, "Client Credentials", login_url=INSTANCE)
    orgs.set_connection(org.id, "connected", "00D1", INSTANCE, "u")
    AuthService(orgs, MemoryCredentialStore())
    assert orgs.get(org.id).status == "not_authenticated"
    db.close()


def test_secrets_never_reach_sqlite(env):
    orgs, store, rec, auth, db = env
    org = add_org(orgs, "Client Credentials", login_url=INSTANCE)
    store.set(org.id, cs.CLIENT_SECRET, "TOPSECRETVALUE")
    auth.complete(auth.create_job(orgs.get(org.id)).run())
    dump = "\n".join(db.conn.iterdump())
    for needle in ("TOPSECRETVALUE", SECRET_AT, "5Aep861refresh"):
        assert needle not in dump


# -- redaction -----------------------------------------------------------------
@pytest.mark.parametrize(
    "text,secret",
    [
        (f"access_token={SECRET_AT}&x=1", SECRET_AT),
        (f"Authorization: Bearer {SECRET_AT}", SECRET_AT),
        ('{"refresh_token": "5Aep861verysecretrefresh"}', "5Aep861verysecretrefresh"),
        ("client_secret=abc123SECRET", "abc123SECRET"),
        ("eyJhbGciOiJSUzI1NiJ9.eyJpc3MiOiJ4In0.c2lnbmF0dXJl", "eyJhbGciOiJSUzI1NiJ9"),
        ("-----BEGIN PRIVATE KEY-----\nMIIEvQIBADAN\n-----END PRIVATE KEY-----", "MIIEvQIBADAN"),
        (f"raw token {SECRET_AT} in text", SECRET_AT),
    ],
)
def test_redact_masks_secrets(text, secret):
    assert secret not in redact(text)


def test_redact_leaves_normal_text():
    assert redact("Connected to Acme Production") == "Connected to Acme Production"


def test_logging_filter_redacts_formatted_args(caplog):
    logger = logging.getLogger("test.redact")
    logger.addFilter(RedactingFilter())
    stream_records: list[str] = []

    class H(logging.Handler):
        def emit(self, record):
            stream_records.append(record.getMessage())

    h = H()
    h.addFilter(RedactingFilter())
    logger.addHandler(h)
    logger.warning("token is %s", f"access_token={SECRET_AT}")
    assert stream_records and SECRET_AT not in stream_records[0]
    logger.removeHandler(h)


# -- credential store ------------------------------------------------------------
def test_memory_store_roundtrip_and_delete_all():
    s = MemoryCredentialStore()
    s.set(1, cs.CLIENT_SECRET, "v")
    assert s.get(1, cs.CLIENT_SECRET) == "v" and s.get(2, cs.CLIENT_SECRET) is None
    cs.delete_all(s, 1)
    assert s.get(1, cs.CLIENT_SECRET) is None


# -- Session ID (paste) flow -------------------------------------------------
SID = "00D5g000001AbCd!AQEAQpastedsessionidvalue987654"


def sid_org(orgs):
    existing = [o for o in orgs.list_orgs() if o.name == "sid-org"]
    if existing:
        return existing[0]
    return orgs.add(Org(name="sid-org", org_type="Custom Domain", login_url=INSTANCE,
                        auth_flow="Session ID (paste)", client_id=""))


def sid_handler(status=200):
    seen = []

    def handler(request):
        seen.append(request)
        if request.url.path.endswith("/query"):
            if status != 200:
                return httpx.Response(status, json=[{"errorCode": "X"}])
            return httpx.Response(200, json={"records": [{"Id": "00D000000000009"}]})
        if request.url.path.endswith("/userinfo"):
            return httpx.Response(200, json={"preferred_username": "u@example.com"})
        return httpx.Response(404)

    return handler, seen


def run_sid(env_, handler, text=SID):
    orgs, store, _rec, _auth, _db = env_
    auth = AuthService(orgs, store, lambda: httpx.Client(transport=httpx.MockTransport(handler)))
    org = sid_org(orgs)
    return orgs, store, auth, org, auth.create_job(org, text)


def test_session_id_connects_in_memory_only(env):
    handler, seen = sid_handler()
    orgs, store, auth, org, job = run_sid(env, handler, "  Bearer " + SID + "  ")
    session = auth.complete(job.run())
    assert session.access_token == SID and session.instance_url == INSTANCE
    got = orgs.get(org.id)
    assert got.status == "connected" and got.org_id == "00D000000000009" and got.auth_username == "u@example.com"
    assert seen[0].headers["authorization"] == f"Bearer {SID}"
    assert SID not in repr(session) and SID not in repr(job)
    assert job.session_id == ""  # the job drops it after use
    # nothing persisted: no keychain entries, no secret in the org row
    assert all(store.get(org.id, k) is None for k in (cs.CLIENT_SECRET, cs.PRIVATE_KEY, cs.PASSWORD, cs.REFRESH_TOKEN))
    row = orgs._db.conn.execute("SELECT * FROM orgs WHERE id = ?", (org.id,)).fetchone()
    assert SID not in " ".join(str(v) for v in tuple(row))


@pytest.mark.parametrize("status,needle", [(401, "rejected"), (403, "not allowed")])
def test_session_id_rejections_are_clear_and_leak_nothing(env, status, needle):
    handler, _ = sid_handler(status)
    *_, job = run_sid(env, handler)
    with pytest.raises(AuthError) as exc:
        job.run()
    assert needle in str(exc.value) and SID not in str(exc.value)


@pytest.mark.parametrize("bad", ["", "   ", "two words", "x" * 2000])
def test_session_id_input_validation(env, bad):
    handler, _ = sid_handler()
    *_, job = run_sid(env, handler, bad)
    with pytest.raises(AuthError):
        job.run()


def test_session_id_wiped_on_disconnect_invalidate_expiry_and_quit(env):
    handler, seen = sid_handler()
    orgs, store, auth, org, job = run_sid(env, handler)
    session = auth.complete(job.run())
    n = len(seen)
    auth.disconnect(org)
    assert auth.session_for(org.id) is None and session.access_token == ""
    assert len(seen) == n  # no revoke call: a pasted session is the user's own

    session = auth.complete(run_sid(env, handler)[4].run())
    auth.invalidate(org.id)  # server said 401
    assert auth.session_for(org.id) is None and session.access_token == ""

    session = auth.complete(run_sid(env, handler)[4].run())
    session.obtained_at -= auth_service.SESSION_TTL_S + 5
    assert auth.session_for(org.id) is None and session.access_token == ""

    session = auth.complete(run_sid(env, handler)[4].run())
    auth.wipe_all()  # app quitting
    assert session.access_token == "" and auth.session_for(org.id) is None
    assert orgs.get(org.id).status == "not_authenticated"


def test_session_id_org_validation(env):
    orgs = env[0]
    with pytest.raises(Exception):
        orgs.add(Org(name="bad", login_url="https://login.salesforce.com", auth_flow="Session ID (paste)"))


def test_session_id_ui_flow(env, qtbot=None):
    import os
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtCore import QThreadPool
    from PySide6.QtWidgets import QApplication
    from ui import org_manager
    from ui.org_dialog import OrgDialog

    app = QApplication.instance() or QApplication([])
    orgs, store, _rec, _auth, _db = env
    handler, _ = sid_handler()
    auth = AuthService(orgs, store, lambda: httpx.Client(transport=httpx.MockTransport(handler)))

    dlg = OrgDialog()
    dlg.name.setText("ui-sid")
    dlg.org_type.setCurrentText("Custom Domain")
    dlg.auth_flow.setCurrentText("Session ID (paste)")
    dlg.login_url.setText(INSTANCE)
    assert not dlg.login_url.isReadOnly()
    dlg._on_save()
    org = orgs.add(dlg.result_org())

    class FakeDialog:
        def __init__(self, *a, **k): pass
        def exec(self): return 1
        def take_session_id(self): return SID
        def deleteLater(self): pass

    org_manager.SessionIdDialog = FakeDialog
    panel = org_manager.OrgManagerPanel(orgs, auth)
    assert not panel.creds_btn.isEnabled()
    panel.connect_btn.click()
    QThreadPool.globalInstance().waitForDone(5000)
    app.processEvents()
    assert auth.session_for(org.id).access_token == SID
    assert SID not in panel.details.text()
