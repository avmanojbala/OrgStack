"""Phase 4 tests: variable resolution, request preparation/execution, UI wiring."""

from __future__ import annotations

import threading
import time

import httpx
import pytest
from PySide6.QtCore import QThreadPool
from PySide6.QtWidgets import QApplication

from app.main_window import MainWindow
from database.db import Database
from database.models import Org
from integrations.oauth import TokenSet
from security.credential_store import MemoryCredentialStore
from services import request_service as rs
from services.auth_service import AuthResult
from services.request_service import PreparedRequest, RequestError, RequestSpec, execute, prepare
from services.variables import find_variables, resolve

INSTANCE = "https://acme.my.salesforce.com"
TOKEN = "00D5g000001AbCd!AQEAQsecrettokenvalue123456"
VARS = {"instance_url": INSTANCE, "api_version": "v62.0", "access_token": TOKEN}
TRUSTED = [INSTANCE, "https://login.salesforce.com"]


# -- variables -------------------------------------------------------------------
def test_resolve_and_missing():
    missing: set[str] = set()
    out = resolve("{{a}}/x/{{ b }}/{{nope}}", {"a": "1", "b": "2"}, missing)
    assert out == "1/x/2/{{nope}}" and missing == {"nope"}
    assert find_variables("{{x}} {{y.z}}") == ["x", "y.z"]


def test_resolve_does_not_reexpand_values():
    assert resolve("{{a}}", {"a": "{{b}}", "b": "oops"}) == "{{b}}"


# -- prepare -----------------------------------------------------------------------
def spec(**kw) -> RequestSpec:
    base = dict(url="{{instance_url}}/services/data/{{api_version}}/limits", auth_type=rs.SF_SESSION)
    base.update(kw)
    return RequestSpec(**base)


def test_prepare_session_auth_sets_bearer_and_url():
    p = prepare(spec(), VARS, TRUSTED)
    assert p.url == f"{INSTANCE}/services/data/v62.0/limits"
    assert p.headers["Authorization"] == f"Bearer {TOKEN}"
    assert TOKEN not in repr(p)


def test_prepare_refuses_token_to_foreign_or_insecure_host():
    for url in ("https://evil.example.com/x", "http://acme.my.salesforce.com/x", "https://acme.my.salesforce.com.evil.com/x"):
        with pytest.raises(RequestError, match="Refusing"):
            prepare(spec(url=url), VARS, TRUSTED)


def test_prepare_undefined_variable_and_no_session():
    with pytest.raises(RequestError, match=r"\{\{foo\}\}"):
        prepare(RequestSpec(url="https://x.com/{{foo}}"), VARS, TRUSTED)
    with pytest.raises(RequestError, match="Connect to an org"):
        prepare(spec(), {"api_version": "v62.0"}, TRUSTED)


def test_prepare_params_headers_disabled_rows_skipped():
    p = prepare(
        RequestSpec(
            url="https://x.com/a",
            params=[(True, "q", "{{api_version}}"), (False, "skip", "1")],
            headers=[(True, "X-A", "b"), (False, "X-Off", "1")],
        ),
        VARS,
    )
    assert p.params == [("q", "v62.0")] and "X-A" in p.headers and "X-Off" not in p.headers


def test_prepare_json_body_validation_and_content_type():
    ok = prepare(RequestSpec(method="POST", url="https://x.com/a", body_type="JSON", body_text='{"Name": "{{api_version}}"}'), VARS)
    assert ok.content == b'{"Name": "v62.0"}' and ok.headers["Content-Type"] == "application/json"
    with pytest.raises(RequestError, match="not valid JSON"):
        prepare(RequestSpec(method="POST", url="https://x.com/a", body_type="JSON", body_text="{bad"), VARS)


def test_prepare_user_content_type_wins_and_forms():
    p = prepare(RequestSpec(url="https://x.com/a", headers=[(True, "content-type", "application/vnd.x+json")],
                            body_type="JSON", body_text="{}"), VARS)
    assert p.headers["content-type"] == "application/vnd.x+json" and "Content-Type" not in p.headers
    f = prepare(RequestSpec(url="https://x.com/a", body_type="Form URL Encoded", form=[(True, "a", "1")]), VARS)
    assert f.data == {"a": "1"}
    m = prepare(RequestSpec(url="https://x.com/a", body_type="Multipart Form", form=[(True, "a", "1")]), VARS)
    assert m.files == {"a": (None, "1")}


def test_prepare_url_validation():
    with pytest.raises(RequestError, match="Enter a URL"):
        prepare(RequestSpec(url=" "), VARS)
    with pytest.raises(RequestError, match="must start"):
        prepare(RequestSpec(url="acme.com/x"), VARS)
    with pytest.raises(RequestError, match="valid http"):
        prepare(RequestSpec(url="ftp://x.com/y"), VARS)


# -- execute ------------------------------------------------------------------------
def factory(handler):
    return lambda: httpx.Client(transport=httpx.MockTransport(handler))


def req(**kw) -> PreparedRequest:
    return PreparedRequest(kw.pop("method", "GET"), kw.pop("url", "https://x.com/a"), kw.pop("headers", {}), kw.pop("params", []), **kw)


def test_execute_success_and_metrics():
    seen = {}

    def handler(r: httpx.Request):
        seen["q"], seen["auth"] = dict(r.url.params), r.headers.get("authorization")
        return httpx.Response(201, json={"id": "001"}, headers={"X-Test": "1"})

    resp = execute(req(headers={"Authorization": "Bearer t"}, params=[("a", "b")]), factory(handler))
    assert (resp.status_code, resp.reason, resp.size) == (201, "Created", len(resp.body))
    assert resp.text() == '{"id":"001"}' and ("x-test", "1") in resp.headers and resp.elapsed_ms >= 0
    assert seen == {"q": {"a": "b"}, "auth": "Bearer t"}


def test_execute_http_error_status_is_a_response_not_exception():
    resp = execute(req(), factory(lambda r: httpx.Response(404, json=[{"errorCode": "NOT_FOUND"}])))
    assert resp.status_code == 404


def test_execute_errors_are_readable():
    def timeout(_r):
        raise httpx.ReadTimeout("slow")

    def tls(_r):
        raise httpx.ConnectError("[SSL: CERTIFICATE_VERIFY_FAILED] bad cert")

    def down(_r):
        raise httpx.ConnectError("refused")

    with pytest.raises(RequestError, match="timed out"):
        execute(req(), factory(timeout))
    with pytest.raises(RequestError, match="certificate"):
        execute(req(), factory(tls))
    with pytest.raises(RequestError, match="Could not connect to x.com"):
        execute(req(), factory(down))


def test_execute_size_cap_and_cancel(monkeypatch):
    monkeypatch.setattr(rs, "MAX_RESPONSE_BYTES", 10)
    with pytest.raises(RequestError, match="larger than"):
        execute(req(), factory(lambda r: httpx.Response(200, content=b"x" * 100)))
    monkeypatch.setattr(rs, "MAX_RESPONSE_BYTES", 10**9)
    ev = threading.Event()
    ev.set()
    with pytest.raises(RequestError, match="Cancelled"):
        execute(req(), factory(lambda r: httpx.Response(200, content=b"data")), cancel=ev)


def test_default_client_verifies_tls():
    import ssl

    with rs.default_client() as c:
        assert c._transport._pool._ssl_context.verify_mode == ssl.CERT_REQUIRED  # noqa: SLF001


def test_execute_logs_without_query_or_token(caplog):
    caplog.set_level("INFO", logger="services.request_service")
    execute(req(url="https://x.com/a?sid=SECRETQ", headers={"Authorization": "Bearer SECRETH"}),
            factory(lambda r: httpx.Response(200)))
    assert "SECRETQ" not in caplog.text and "SECRETH" not in caplog.text and "200" in caplog.text


# -- UI end to end ---------------------------------------------------------------------
def wait_until(cond, timeout=5.0):
    end = time.time() + timeout
    while time.time() < end:
        QApplication.processEvents()
        if cond():
            return True
        time.sleep(0.01)
    return False


@pytest.fixture
def win(qapp):
    seen: list[httpx.Request] = []

    def handler(r: httpx.Request):
        seen.append(r)
        if r.url.path.endswith("/slow"):
            time.sleep(0.5)
        if r.url.path.endswith("/401"):
            return httpx.Response(401, json=[{"errorCode": "INVALID_SESSION_ID"}])
        return httpx.Response(200, json={"ok": True, "n": 1})

    w = MainWindow(Database(":memory:"), MemoryCredentialStore(), factory(handler))
    w.seen = seen
    org = w.orgs.add(Org(name="Acme", org_type="Production", login_url="https://login.salesforce.com",
                         auth_flow="Client Credentials", client_id="c"))
    w.auth.complete(AuthResult(org.id, TokenSet(TOKEN, INSTANCE, ""), "00D1", "u"))
    yield w, org
    QThreadPool.globalInstance().waitForDone(3000)
    w.close()


def finished(tab) -> bool:
    return tab.send_button.text() == "Send"


def test_send_with_session_shows_response(win):
    w, org = win
    tab = w.workspace.current_request()
    tab.url_input.setText("{{instance_url}}/services/data/{{api_version}}/limits")
    tab.config_tabs.auth.type_combo.setCurrentText(rs.SF_SESSION)
    tab.send_button.click()
    assert tab.send_button.text() == "Cancel"
    assert wait_until(lambda: finished(tab) and tab.response.status_value.text().startswith("200"))
    assert '"ok": true' in tab.response.body_view.toPlainText()
    assert w.seen[0].headers["authorization"] == f"Bearer {TOKEN}"
    # the access token is never rendered anywhere in the response pane / auth panel
    assert TOKEN not in tab.response.body_view.toPlainText()
    assert TOKEN not in tab.config_tabs.auth.token_input.text()
    hdr_rows = [tab.response.headers_table.item(r, 2).text() for r in range(tab.response.headers_table.rowCount())]
    assert TOKEN not in " ".join(hdr_rows)


def test_send_records_scrubbed_history_and_uses_env(win):
    w, org = win
    from services.environment_service import EnvVar

    env = w.environments.create("Dev")
    w.environments.set_variables(env, [EnvVar("path", "limits", False)])
    w.environments.set_active(env)
    tab = w.workspace.current_request()
    tab.url_input.setText("{{instance_url}}/services/data/{{api_version}}/{{path}}?access_token=LITERALSECRET")
    tab.config_tabs.auth.type_combo.setCurrentText(rs.SF_SESSION)
    tab.send_button.click()
    assert wait_until(lambda: finished(tab) and tab.response.status_value.text().startswith("200"))
    assert wait_until(lambda: len(w.history.list()) == 1)
    entry = w.history.list()[0]
    assert entry.status == 200 and "{{path}}" in entry.url  # stored unresolved
    assert "LITERALSECRET" not in entry.url and TOKEN not in entry.url
    assert w.seen[0].url.path.endswith("/limits")  # env variable was applied


def test_401_invalidates_session(win):
    w, org = win
    tab = w.workspace.current_request()
    tab.url_input.setText("{{instance_url}}/401")
    tab.config_tabs.auth.type_combo.setCurrentText(rs.SF_SESSION)
    tab.send_button.click()
    assert wait_until(lambda: finished(tab) and tab.response.status_value.text().startswith("401"))
    assert w.auth.session_for(org.id) is None and w.orgs.get(org.id).status == "not_authenticated"


def test_cancel_inflight_request(win):
    w, _ = win
    tab = w.workspace.current_request()
    tab.url_input.setText("https://example.com/slow")
    tab.send_button.click()
    tab.send_button.click()  # now "Cancel"
    assert wait_until(lambda: finished(tab))
    assert "Cancelled" in tab.response.placeholder.text()


def test_validation_error_does_not_start_worker(win):
    w, _ = win
    tab = w.workspace.current_request()
    tab.url_input.setText("{{instance_url}}/a/{{nope}}")
    tab.send_button.click()
    assert finished(tab) and "{{nope}}" in tab.response.placeholder.text() and w.seen == []
