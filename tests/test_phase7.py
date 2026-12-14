"""Phase 7 tests: SOQL/REST/Apex request building, result parsing, CSV safety and tool tabs."""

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
from services import salesforce_api as sf
from services.auth_service import AuthResult
from services.request_service import SF_SESSION, RequestError, prepare

INSTANCE = "https://acme.my.salesforce.com"
TOKEN = "00D5g000001AbCd!AQEAQsecrettokenvalue123456"
VARS = {"instance_url": INSTANCE, "api_version": "v62.0", "access_token": TOKEN}


# -- service layer -------------------------------------------------------------------
def test_soql_spec_and_validation():
    s = sf.soql_spec("SELECT Id FROM Account;", tooling=True)
    assert s.auth_type == SF_SESSION and s.url.endswith("/tooling/query") and s.params == [(True, "q", "SELECT Id FROM Account")]
    assert sf.soql_spec("select 1 from x", include_deleted=True).url.endswith("/queryAll")
    for bad in ("", "  ", "DELETE FROM Account", "update x"):
        with pytest.raises(ValueError):
            sf.soql_spec(bad)
    p = prepare(sf.soql_spec("SELECT Id FROM Account WHERE Name = 'A&B'"), VARS, [INSTANCE])
    assert p.url == f"{INSTANCE}/services/data/v62.0/query" and p.params[0][1].endswith("'A&B'")
    assert p.headers["Authorization"] == f"Bearer {TOKEN}"


def test_next_page_only_follows_data_paths():
    ok = sf.next_page_spec("/services/data/v62.0/query/01gABC-2000")
    assert ok.url == "{{instance_url}}/services/data/v62.0/query/01gABC-2000"
    for bad in ("https://evil.com/services/data/v62.0/query/01g-1", "/other/path", "//evil.com/x",
                "/services/data/v62.0/query/01g?x={{access_token}}"):
        with pytest.raises(ValueError):
            sf.next_page_spec(bad)


def test_session_never_sent_off_instance():
    spec = sf.endpoint_spec("GET", "/x")
    spec.url = "https://evil.example.com/x"
    with pytest.raises(RequestError, match="Refusing"):
        prepare(spec, VARS, [INSTANCE])


def test_apex_path_and_endpoint_spec():
    assert sf.apex_rest_path("Foo/v1?x=1") == "/services/apexrest/Foo/v1?x=1"
    assert sf.apex_rest_path("/services/apexrest/Foo") == "/services/apexrest/Foo"
    s = sf.endpoint_spec("POST", "services/apexrest/Foo", '{"a":1}')
    assert s.url == "{{instance_url}}/services/apexrest/Foo" and s.body_type == "JSON"
    with pytest.raises(ValueError):
        sf.describe_spec("Account/../x")


def test_parse_query_flatten_and_extend():
    page1 = sf.parse_query(json.dumps({
        "totalSize": 3, "done": False, "nextRecordsUrl": "/services/data/v62.0/query/01g-2",
        "records": [{"attributes": {}, "Id": "1", "Owner": {"attributes": {}, "Name": "Bob"},
                     "Contacts": {"totalSize": 2, "records": []}, "Active": True, "Amt": None}],
    }))
    assert page1.columns == ["Id", "Owner.Name", "Contacts", "Active", "Amt"]
    assert page1.rows == [["1", "Bob", "[2 records]", "true", ""]]
    page2 = sf.parse_query(json.dumps({"totalSize": 3, "done": True, "records": [{"Id": "2", "New": 5}, {"Id": "3"}]}))
    page1.extend(page2)
    assert page1.columns[-1] == "New" and page1.rows[0][-1] == "" and page1.rows[1][0] == "2" and page1.rows[1][-1] == "5"
    assert page1.done and not page1.next_url and len(page1.rows) == 3
    for bad in ("nope", "[]", '{"x":1}'):
        with pytest.raises(ValueError):
            sf.parse_query(bad)


def test_error_message_and_csv_formula_guard():
    assert sf.api_error_message('[{"message":"bad field","errorCode":"INVALID_FIELD"}]', 400) == "INVALID_FIELD: bad field"
    assert sf.api_error_message("<html>", 502) == "HTTP 502"
    out = sf.to_csv(["a", "b"], [["=HYPERLINK(\"x\")", "ok"], ["@x", "-1+1"], ["a,b", 'q"']])
    lines = out.splitlines()
    assert lines[1].startswith("\"'=HYPERLINK") and lines[2] == "'@x,'-1+1"
    assert '"a,b"' in lines[3]


# -- UI ------------------------------------------------------------------------------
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
        path = r.url.path
        if path.endswith("/query") and "BAD" in r.url.params.get("q", ""):
            return httpx.Response(400, json=[{"errorCode": "MALFORMED_QUERY", "message": "unexpected token"}])
        if path.endswith("/query"):
            return httpx.Response(200, json={
                "totalSize": 3, "done": False, "nextRecordsUrl": "/services/data/v62.0/query/01gX-2",
                "records": [{"attributes": {}, "Id": "1", "Name": "A"}, {"attributes": {}, "Id": "2", "Name": "B"}]})
        if "/query/01gX-2" in path:
            return httpx.Response(200, json={"totalSize": 3, "done": True, "records": [{"Id": "3", "Name": "C"}]})
        if path.endswith("/sobjects"):
            return httpx.Response(200, json={"sobjects": [{"name": "Contact"}, {"name": "Account"}]})
        return httpx.Response(200, json={"ok": True})

    w = MainWindow(Database(":memory:"), MemoryCredentialStore(),
                   lambda: httpx.Client(transport=httpx.MockTransport(handler)))
    w.seen = seen
    org = w.orgs.add(Org(name="Acme", org_type="Production", login_url="https://login.salesforce.com",
                         auth_flow="Client Credentials", client_id="c"))
    w.auth.complete(AuthResult(org.id, TokenSet(TOKEN, INSTANCE, ""), "00D1", "u"))
    yield w
    QThreadPool.globalInstance().waitForDone(3000)
    w.close()


def test_soql_tab_runs_paginates_and_exports(win, tmp_path):
    win.tools_panel.buttons["soql"].click()
    tab = win.workspace.current_tool()
    tab.editor.setPlainText("SELECT Id, Name FROM Account")
    win._send_current()  # Ctrl+Enter path
    assert wait_until(lambda: tab.table.rowCount() == 2)
    assert [tab.table.horizontalHeaderItem(i).text() for i in range(2)] == ["Id", "Name"]
    assert tab.more_button.isEnabled() and "2 of 3" in tab.status.text()
    tab.more_button.click()
    assert wait_until(lambda: tab.table.rowCount() == 3)
    assert not tab.more_button.isEnabled()
    csv_path = tmp_path / "r.csv"
    tab.write_csv(csv_path)
    assert csv_path.read_text().splitlines() == ["Id,Name", "1,A", "2,B", "3,C"]
    assert all(r.headers["authorization"] == f"Bearer {TOKEN}" for r in win.seen)
    assert len(win.history.list()) == 2  # both pages recorded
    assert TOKEN not in tab.status.text()


def test_soql_error_and_validation(win):
    win.open_tool("soql")
    tab = win.workspace.current_tool()
    tab.editor.setPlainText("SELECT BAD FROM Account")
    tab.run()
    assert wait_until(lambda: "MALFORMED_QUERY" in tab.status.text())
    assert tab.run_button.text() == "Run"
    tab.editor.setPlainText("DROP TABLE x")
    tab.run()
    assert "Only SELECT" in tab.status.text()


def test_rest_explorer_presets_objects_and_open_as_request(win):
    win.open_tool("rest")
    tab = win.workspace.current_tool()
    tab.load_objects.click()
    assert wait_until(lambda: tab.objects.count() == 2)
    assert tab.objects.item(0).text() == "Account"  # sorted
    tab.object_filter.setText("con")
    assert tab.objects.count() == 1
    tab.objects.setCurrentRow(0)
    tab._pick_object(tab.objects.item(0))
    assert wait_until(lambda: tab.send_button.text() == "Send" and tab.response.status_value.text().startswith("200"))
    assert win.seen[-1].url.path == "/services/data/v62.0/sobjects/Contact/describe"
    tab.open_as_request.emit(tab.spec(), "x")
    assert win.workspace.current_request().url_input.text().endswith("/sobjects/Contact/describe")


def test_apex_explorer_builds_apexrest_url_and_validates_body(win):
    win.open_tool("apex")
    tab = win.workspace.current_tool()
    tab.method_combo.setCurrentText("POST")
    tab.path_input.setText("MyService/v1/items?limit=5")
    tab.body.setPlainText("{not json")
    tab.run()
    assert "valid JSON" in tab.status.text() or "valid JSON" in tab.response.placeholder.text()
    tab.body.setPlainText('{"a": 1}')
    tab.run()
    assert wait_until(lambda: tab.send_button.text() == "Send" and win.seen)
    req = win.seen[-1]
    assert req.method == "POST" and req.url.path == "/services/apexrest/MyService/v1/items" and req.url.params["limit"] == "5"
    assert json.loads(req.content) == {"a": 1}
    assert tab.tab_title() == "Apex REST: items"
