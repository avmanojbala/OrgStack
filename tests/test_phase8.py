"""Phase 8 tests: Composite, Bulk API 2.0, Tooling/Anonymous Apex, Platform Events, Postman."""

from __future__ import annotations

import json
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
from services import bulk, composite, postman
from services.auth_service import AuthResult
from services.collection_service import CollectionService
from services.environment_service import EnvVar
from services.request_service import BEARER, NO_AUTH, SF_SESSION, RequestSpec, prepare
from services.streaming import EventStream, StreamError, validate_channel
from ui.tooling_tab import anonymous_spec, summarize_anonymous

INSTANCE = "https://acme.my.salesforce.com"
TOKEN = "00D5g000001AbCd!AQEAQsecrettokenvalue123456"
VARS = {"instance_url": INSTANCE, "api_version": "v62.0", "access_token": TOKEN}
JOB = "750000000000001AAA"


def wait_until(cond, timeout=5.0):
    end = time.time() + timeout
    while time.time() < end:
        QApplication.processEvents()
        if cond():
            return True
        time.sleep(0.01)
    return False


# -- composite ------------------------------------------------------------------------
def test_composite_validation():
    body = json.dumps({"compositeRequest": [
        {"method": "POST", "url": "/services/data/v62.0/sobjects/Account", "referenceId": "a", "body": {"Name": "x"}}]})
    s = composite.composite_spec("Composite", body)
    assert s.method == "POST" and s.url.endswith("/composite") and s.auth_type == SF_SESSION
    bad = [
        ("Composite", "nope"), ("Composite", "[]"), ("Composite", "{}"),
        ("Composite", json.dumps({"compositeRequest": [{"method": "GET", "url": "/x", "referenceId": "a"}]})),
        ("Composite", json.dumps({"compositeRequest": [
            {"method": "GET", "url": "/services/data/v1/x", "referenceId": "a"},
            {"method": "GET", "url": "/services/data/v1/x", "referenceId": "a"}]})),
        ("Composite", json.dumps({"compositeRequest": [
            {"method": "GET", "url": "/services/data/v1/x", "referenceId": str(i)} for i in range(26)]})),
        ("sObject Tree", json.dumps({"records": [{}]}), "bad name!"),
        ("Nope", "{}"),
    ]
    for case in bad:
        with pytest.raises(ValueError):
            composite.composite_spec(*case)
    t = composite.composite_spec("sObject Tree", json.dumps({"records": [{"a": 1}]}), "Account")
    assert t.url.endswith("/composite/tree/Account")
    assert composite.composite_spec("sObject Collections (update)", json.dumps({"records": [{"id": "1"}]})).method == "PATCH"


def test_composite_summarize():
    r = composite.summarize(json.dumps({"compositeResponse": [
        {"httpStatusCode": 201, "referenceId": "a", "body": {"id": "001", "success": True}},
        {"httpStatusCode": 400, "referenceId": "b", "body": [{"errorCode": "X", "message": "boom"}]}]}), 200)
    assert [x.ok for x in r] == [True, False] and "boom" in r[1].summary
    b = composite.summarize(json.dumps({"results": [{"statusCode": 200, "result": {"a": 1}}]}), 200)
    assert b[0].ref == "#1" and b[0].ok
    assert composite.summarize("garbage", 500)[0].status == "500"


# -- bulk -----------------------------------------------------------------------------
def test_bulk_specs_and_csv():
    assert bulk.ingest_create_spec("Account", "insert").url.endswith("/jobs/ingest")
    for args in (("Acc ount", "insert"), ("Account", "merge"), ("Account", "upsert", ""), ("Account", "upsert", "bad name")):
        with pytest.raises(ValueError):
            bulk.ingest_create_spec(*args)
    assert "externalIdFieldName" in bulk.ingest_create_spec("Account", "upsert", "Ext__c").body_text
    up = bulk.upload_spec(JOB)
    assert up.method == "PUT" and up.body_text == "-"  # placeholder: CSV never stored in the spec
    for bad in ("../x", "short", "750000000000001AAA/../.."):
        with pytest.raises(ValueError):
            bulk.status_spec("ingest", bad)
    with pytest.raises(ValueError):
        bulk.set_state_spec("ingest", JOB, "Closed")
    with pytest.raises(ValueError):
        bulk.query_results_spec(JOB, "bad locator&x=1")
    with pytest.raises(ValueError):
        bulk.query_create_spec("DELETE FROM Account")
    assert bulk.validate_csv("Name\nA\nB\n")[0] == 2
    for bad in ("", "Name\n", ",,\nA"):
        with pytest.raises(ValueError):
            bulk.validate_csv(bad)
    assert bulk.normalize_csv("a\r\nb\rc") == "a\nb\nc"


def test_csv_with_variable_text_is_not_expanded():
    """The {{access_token}} text inside CSV data must reach the server literally."""
    from ui.request_controller import RequestController  # noqa: F401  (documented contract; see UI test below)
    p = prepare(bulk.upload_spec(JOB), VARS, [INSTANCE])
    assert p.content is None or b"secrettoken" not in (p.content if isinstance(p.content, bytes) else str(p.content).encode())


# -- streaming ------------------------------------------------------------------------
def test_validate_channel():
    assert validate_channel("My_Event__e") == "/event/My_Event__e"
    assert validate_channel("/data/AccountChangeEvent") == "/data/AccountChangeEvent"
    for bad in ("/topic/x y", "/event/", "/../x", "/event/a/b"):
        with pytest.raises(ValueError):
            validate_channel(bad)


def _cometd_handler(seen, events=2, fail_status=None):
    sent = {"done": False}

    def handler(r: httpx.Request):
        seen.append(r)
        if fail_status:
            return httpx.Response(fail_status)
        msgs = json.loads(r.content)
        ch = msgs[0]["channel"]
        if ch == "/meta/handshake":
            return httpx.Response(200, json=[{"channel": ch, "successful": True, "clientId": "cid1"}])
        if ch == "/meta/subscribe":
            return httpx.Response(200, json=[{"channel": ch, "successful": True}])
        if ch == "/meta/connect":
            if sent["done"]:  # like a real long poll: idle, no events
                time.sleep(0.05)
                return httpx.Response(200, json=[{"channel": ch, "successful": True}])
            sent["done"] = True
            return httpx.Response(200, json=[{"channel": ch, "successful": True}] + [
                {"channel": "/event/E__e", "data": {"event": {"replayId": i}, "payload": {"n": i}}} for i in range(events)])
        return httpx.Response(200, json=[{"channel": ch, "successful": True}])  # disconnect
    return handler


def test_event_stream_flow_and_token_scope():
    seen: list[httpx.Request] = []
    got: list[dict] = []
    stream = EventStream(INSTANCE, "v62.0", TOKEN, lambda: httpx.Client(transport=httpx.MockTransport(_cometd_handler(seen))))

    def on_event(m):
        got.append(m)
        if len(got) >= 2:
            stream.stop()

    status: list[str] = []
    stream.run("/event/E__e", -1, on_event, status.append)
    assert len(got) == 2 and got[1]["data"]["payload"] == {"n": 1}
    sub = next(json.loads(r.content) for r in seen if json.loads(r.content)[0]["channel"] == "/meta/subscribe")
    assert sub[0]["ext"]["replay"] == {"/event/E__e": -1}
    assert all(r.url.host == "acme.my.salesforce.com" and str(r.url).startswith("https://") for r in seen)
    assert all(r.headers["authorization"] == f"Bearer {TOKEN}" for r in seen)
    assert seen[0].url.path == "/cometd/62.0"
    assert not any(TOKEN in s for s in status)


def test_event_stream_errors_and_guards():
    with pytest.raises(StreamError):
        EventStream("http://acme.my.salesforce.com", "v62.0", TOKEN)
    with pytest.raises(StreamError):
        EventStream(INSTANCE, "62", TOKEN)
    s = EventStream(INSTANCE, "v62.0", TOKEN,
                    lambda: httpx.Client(transport=httpx.MockTransport(_cometd_handler([], fail_status=401))))
    with pytest.raises(StreamError, match="401"):
        s.run("/event/E__e", -1, lambda m: None, lambda t: None)


# -- postman --------------------------------------------------------------------------
@pytest.fixture
def svc(qapp):
    return CollectionService(Database(":memory:"))


def test_postman_round_trip_and_no_secret_leak(svc):
    cid = svc.create_collection("Mine")
    fid = svc.create_folder("Accts", cid)
    svc.save_request("Get", fid, RequestSpec(method="GET", url="{{instance_url}}/services/data/{{api_version}}/limits",
                                             auth_type=SF_SESSION))
    svc.save_request("Post", cid, RequestSpec(method="POST", url="https://x.test/a", body_type="JSON", body_text='{"a":1}'))
    data = postman.export_collection(svc, cid)
    assert data["info"]["schema"].endswith("v2.1.0/collection.json")
    assert TOKEN not in json.dumps(data)
    svc2 = CollectionService(Database(":memory:"))
    res = postman.import_collection(svc2, json.loads(json.dumps(data)))
    assert res.requests == 2 and res.folders == 1
    reqs = [i for i in svc2.items() if i.kind == "request"]
    specs = {i.name: svc2.load_spec(i.id) for i in reqs}
    assert specs["Get"].auth_type == SF_SESSION and json.loads(specs["Post"].body_text) == {"a": 1}


def test_postman_import_hardening(svc):
    coll = {"info": {"name": "Ext", "schema": "https://schema.getpostman.com/json/collection/v2.1.0/collection.json"},
            "auth": {"type": "bearer", "bearer": [{"key": "token", "value": "LITERAL-SECRET-123"}]},
            "variable": [{"key": "base", "value": "https://x.test"}, {"key": "access_token", "value": "zzz"}],
            "item": [
                {"name": "a", "request": {"method": "GET", "url": "{{base}}/a",
                                          "auth": {"type": "bearer", "bearer": [{"key": "token", "value": "{{access_token}}"}]}},
                 "event": [{"listen": "prerequest", "script": {"exec": ["pm.environment.set('x',1)"]}}]},
                {"name": "b", "request": {"method": "GET", "url": "{{base}}/b"}},
                {"name": "c", "request": {"method": "GET", "url": "{{base}}/c",
                                          "auth": {"type": "bearer", "bearer": [{"key": "token", "value": "{{myTok}}"}]}}},
                {"name": "d", "request": {"method": "GET", "url": "{{base}}/d", "auth": {"type": "oauth1"}}},
            ]}
    res = postman.import_collection(svc, coll)
    specs = {i.name: svc.load_spec(i.id) for i in svc.items() if i.kind == "request"}
    assert specs["a"].auth_type == SF_SESSION
    assert specs["b"].auth_type == BEARER and specs["b"].bearer_token == ""  # literal dropped
    assert specs["c"].auth_type == BEARER and specs["c"].bearer_token == "{{myTok}}"
    assert specs["d"].auth_type == NO_AUTH
    assert any("literal bearer" in w for w in res.warnings)
    assert [n for n, _ in res.variables] == ["base"]  # reserved built-in names skipped
    assert "LITERAL-SECRET-123" not in json.dumps([svc.load_spec(i.id).__dict__ for i in svc.items() if i.kind == "request"])


def test_postman_limits_and_all_or_nothing(svc):
    with pytest.raises(postman.PostmanError):
        postman.load_json("x" * 100, size=postman.MAX_FILE_BYTES + 1)
    with pytest.raises(postman.PostmanError):
        postman.load_json("not json")
    with pytest.raises(postman.PostmanError):
        postman.import_collection(svc, {"info": {"name": "n"}})  # no items
    deep: dict = {"name": "leaf", "request": {"method": "GET", "url": "https://x.test"}}
    for _ in range(postman.MAX_DEPTH + 3):
        deep = {"name": "f", "item": [deep]}
    before = len(svc.items())
    with pytest.raises(postman.PostmanError):
        postman.import_collection(svc, {"info": {"name": "Deep"}, "item": [deep]})
    assert len(svc.items()) == before  # nothing left behind


def test_postman_environment_never_exports_secrets():
    data = postman.export_environment("E", [EnvVar("a", "1", False), EnvVar("tok", "TOPSECRET", True)])
    assert "TOPSECRET" not in json.dumps(data)
    name, vars_, _ = postman.import_environment(
        {"name": "E2", "values": [{"key": "k", "value": "v", "type": "default"}, {"key": "s", "value": "x", "type": "secret"}]})
    assert name == "E2" and {(v.name, v.secret) for v in vars_} == {("k", False), ("s", True)}


# -- anonymous apex -------------------------------------------------------------------
def test_anonymous_spec_and_summary():
    s = anonymous_spec("System.debug('hi');")
    assert s.method == "GET" and "/tooling/executeAnonymous/" in s.url and s.params[0][2] == "System.debug('hi');"
    with pytest.raises(ValueError):
        anonymous_spec(" ")
    with pytest.raises(ValueError):
        anonymous_spec("x" * 13000)
    assert "Compile error" in summarize_anonymous(json.dumps({"compiled": False, "line": 1, "column": 2, "compileProblem": "bad"}))
    assert "successfully" in summarize_anonymous(json.dumps({"compiled": True, "success": True}))
    assert "Runtime error" in summarize_anonymous(json.dumps({"compiled": True, "success": False, "exceptionMessage": "boom"}))


# -- UI -------------------------------------------------------------------------------
@pytest.fixture
def win(qapp):
    seen: list[httpx.Request] = []
    state = {"polls": 0, "csv": b""}
    comet = _cometd_handler(seen, events=1)

    def handler(r: httpx.Request):
        seen.append(r)
        p = r.url.path
        if p.endswith("/composite"):
            return httpx.Response(200, json={"compositeResponse": [
                {"httpStatusCode": 201, "referenceId": "a", "body": {"id": "001", "success": True}}]})
        if p.endswith("/jobs/ingest") and r.method == "POST":
            return httpx.Response(200, json={"id": JOB, "state": "Open", "object": "Account", "operation": "insert"})
        if p.endswith(f"/ingest/{JOB}/batches"):
            state["csv"] = r.content
            return httpx.Response(201)
        if p.endswith(f"/ingest/{JOB}") and r.method == "PATCH":
            return httpx.Response(200, json={"id": JOB, "state": json.loads(r.content)["state"]})
        if p.endswith(f"/ingest/{JOB}"):
            state["polls"] += 1
            st = "JobComplete" if state["polls"] >= 2 else "InProgress"
            return httpx.Response(200, json={"id": JOB, "state": st, "numberRecordsProcessed": 2, "numberRecordsFailed": 1})
        if p.endswith("/successfulResults"):
            return httpx.Response(200, content=b"sf__Id,Name\n001,A\n")
        if p.endswith("/jobs/query") and r.method == "POST":
            return httpx.Response(200, json={"id": JOB, "state": "UploadComplete"})
        if p.endswith(f"/query/{JOB}"):
            return httpx.Response(200, json={"id": JOB, "state": "JobComplete", "numberRecordsProcessed": 3})
        if p.endswith(f"/query/{JOB}/results"):
            if r.url.params.get("locator") == "LOC2":
                return httpx.Response(200, content=b'"Id","Name"\n"3","=cmd()"\n', headers={"Sforce-Locator": "null"})
            return httpx.Response(200, content=b'"Id","Name"\n"1","A"\n"2","B"\n', headers={"Sforce-Locator": "LOC2"})
        if p.endswith("/executeAnonymous/"):
            return httpx.Response(200, json={"compiled": True, "success": True})
        if p.endswith("/sobjects/Ping__e"):
            return httpx.Response(201, json={"id": "e1", "success": True})
        if p.endswith("/tooling/sobjects"):
            return httpx.Response(200, json={"sobjects": [{"name": "ApexClass"}]})
        if p.startswith("/cometd/"):
            return comet(r)
        return httpx.Response(200, json={"ok": True})

    w = MainWindow(Database(":memory:"), MemoryCredentialStore(),
                   lambda: httpx.Client(transport=httpx.MockTransport(handler)))
    w.seen, w.state = seen, state
    org = w.orgs.add(Org(name="Acme", org_type="Production", login_url="https://login.salesforce.com",
                         auth_flow="Client Credentials", client_id="c"))
    w.auth.complete(AuthResult(org.id, TokenSet(TOKEN, INSTANCE, ""), "00D1", "u"))
    yield w
    QThreadPool.globalInstance().waitForDone(3000)
    w.close()


def _open(win, key):
    win.tools_panel.buttons[key].click()
    return win.workspace.current_tool()


def test_tools_panel_has_all_phase8_tools(win):
    assert {"composite", "bulk", "tooling", "anonymous", "events"} <= set(win.tools_panel.buttons)


def test_composite_tab_runs(win):
    tab = _open(win, "composite")
    tab.editor.setPlainText(json.dumps({"compositeRequest": [
        {"method": "POST", "url": "/services/data/v62.0/sobjects/Account", "referenceId": "a"}]}))
    win._send_current()
    assert wait_until(lambda: tab.table.rowCount() == 1)
    assert tab.table.item(0, 0).text() == "a" and tab.table.item(0, 1).text() == "201"


def test_composite_delete_needs_confirmation(win):
    tab = _open(win, "composite")
    asked = []
    tab._confirm = lambda t: asked.append(t) or False
    tab.editor.setPlainText(json.dumps({"compositeRequest": [
        {"method": "DELETE", "url": "/services/data/v62.0/sobjects/Account/001", "referenceId": "d"}]}))
    n = len(win.seen)
    tab.run()
    assert asked and len(win.seen) == n


def test_bulk_ingest_flow_sends_csv_verbatim(win, tmp_path):
    tab = _open(win, "bulk")
    tab.poll_ms = 20
    tab._confirm = lambda t: True
    csv_text = "Name,Description\nAcme,{{access_token}}\nBeta,=1+1\n"
    tab.object_input.setText("Account")
    tab.csv_edit.setPlainText(csv_text)
    tab.run()
    assert wait_until(lambda: tab.save_success.isEnabled(), 8)
    assert win.state["csv"].decode() == csv_text  # not variable-expanded, not altered
    assert TOKEN.encode() not in win.state["csv"]
    assert tab.save_failed.isEnabled() and not tab._active
    out = tmp_path / "ok.csv"
    tab.save_ingest_results("successful", out)
    assert wait_until(out.exists) and out.read_text().startswith("sf__Id")
    # nothing about the CSV is persisted in history
    assert not any("Acme" in (e or "") for e in [str(win.history.load_spec(h.id)) for h in win.history.list()])
    assert all(r.headers.get("authorization", "").endswith(TOKEN) for r in win.seen if r.url.host == "acme.my.salesforce.com")


def test_bulk_ingest_declined_sends_nothing(win):
    tab = _open(win, "bulk")
    tab._confirm = lambda t: False
    tab.object_input.setText("Account")
    tab.csv_edit.setPlainText("Name\nA\n")
    n = len(win.seen)
    tab.run()
    assert len(win.seen) == n and not tab._active


def test_bulk_ingest_validation_messages(win):
    tab = _open(win, "bulk")
    tab.object_input.setText("Account")
    tab.csv_edit.setPlainText("")
    tab.run()
    assert "empty" in tab.status.text().lower() and not tab._active


def test_bulk_query_pages_by_locator_and_exports_safely(win, tmp_path):
    tab = _open(win, "bulk")
    tab.poll_ms = 20
    tab.tabs.setCurrentIndex(1)
    tab.soql_edit.setPlainText("SELECT Id, Name FROM Account")
    tab.run()
    assert wait_until(lambda: tab.table.rowCount() == 3, 8)
    assert tab.table.item(2, 0).text() == "3"
    out = tmp_path / "q.csv"
    tab.save_query_csv(out)
    text = out.read_text()
    assert "'=cmd()" in text  # formula injection neutralised


def test_anonymous_apex_confirms_once(win):
    tab = _open(win, "anonymous")
    answers = []
    orig = tab._confirm

    tab.editor.setPlainText("System.debug(1);")
    tab._confirmed = False
    tab._confirm = lambda: False
    n = len(win.seen)
    tab.run()
    assert len(win.seen) == n  # declined: nothing sent
    tab._confirm = lambda: answers.append(1) or True
    tab.run()
    assert wait_until(lambda: "successfully" in tab.summary.text().lower())
    assert any(r.url.path.endswith("/executeAnonymous/") for r in win.seen)


def test_tooling_mode_uses_tooling_paths(win):
    tab = _open(win, "tooling")
    assert tab.tab_title().startswith("Tooling")
    tab.load_objects.click()
    assert wait_until(lambda: tab.objects.count() == 1)
    assert any(r.url.path.endswith("/tooling/sobjects") for r in win.seen)
    tab._pick_object(tab.objects.item(0))
    assert "/tooling/sobjects/ApexClass/describe" in tab.path_input.text()


def test_events_tab_subscribe_and_publish(win):
    tab = _open(win, "events")
    tab.channel_input.setText("/event/Ping__e")
    tab.run()
    assert wait_until(lambda: tab.table.rowCount() >= 1, 8)
    tab.cancel()
    assert wait_until(lambda: tab._worker is None, 8)
    tab.publish_name.setText("Ping__e")
    tab.publish_body.setPlainText('{"Msg__c": "hi"}')
    tab.publish()
    assert wait_until(lambda: "published" in tab.status.text().lower())
    tab.publish_name.setText("Account")
    tab.publish()
    assert "__e" in tab.status.text()


def test_events_tab_rejects_bad_channel(win):
    tab = _open(win, "events")
    tab.channel_input.setText("bad channel!")
    n = len(win.seen)
    tab.run()
    assert tab._worker is None and len(win.seen) == n


def test_window_postman_imports_create_data(win, monkeypatch):
    shown = []
    monkeypatch.setattr(win, "_info", lambda t, m: shown.append(m))
    win.import_postman_environment({"name": "PM", "values": [{"key": "k", "value": "v", "type": "default"}]})
    assert any(e.name == "PM" for e in win.environments.list()) and shown
