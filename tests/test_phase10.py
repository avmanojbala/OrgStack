"""Phase 10 tests: API version picker, org comparison."""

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
from services import compare, versions
from services.auth_service import AuthResult
from services.salesforce_api import QueryResult, parse_query

INST_A, INST_B = "https://a.my.salesforce.com", "https://b.my.salesforce.com"
TOK_A, TOK_B = "00DA!tokenAAAAAAAAAAAAAAAAAAAA", "00DB!tokenBBBBBBBBBBBBBBBBBBBB"


def wait_until(cond, timeout=5.0):
    end = time.time() + timeout
    while time.time() < end:
        QApplication.processEvents()
        if cond():
            return True
        time.sleep(0.01)
    return False


def q(rows):
    return json.dumps({"totalSize": len(rows), "done": True, "records": [{"attributes": {"type": "Account"}, **r} for r in rows]})


# -- versions ---------------------------------------------------------------------------
def test_normalize_version():
    assert versions.normalize_version("62") == "v62.0"
    assert versions.normalize_version(" V62.0 ") == "v62.0"
    for bad in ("", "abc", "v62.5", "v1.0", "v9999.0", "62.0.1", "../x"):
        with pytest.raises(ValueError):
            versions.normalize_version(bad)


def test_parse_versions():
    text = json.dumps([{"version": "60.0"}, {"version": "62.0"}, {"version": "61.0"}, {"version": "bad"}, "x"])
    assert versions.parse_versions(text) == ["v60.0", "v61.0", "v62.0"]
    for bad in ("nope", "{}", "[]"):
        with pytest.raises(ValueError):
            versions.parse_versions(bad)
    assert versions.fallback_versions("v42.0")[-1] == "v42.0"


# -- compare service ---------------------------------------------------------------------
def test_diff_ignores_key_order_and_formatting():
    assert compare.diff_text('{"a":1,"b":2}', '{\n "b": 2, "a": 1}') == "No differences."
    assert "-  \"a\": 1" in compare.diff_text('{"a":1}', '{"a":2}')


def test_compare_query_by_id():
    a = parse_query(q([{"Id": "1", "Name": "X"}, {"Id": "2", "Name": "Y"}, {"Id": "3", "Name": "Z"}]))
    b = parse_query(q([{"Id": "2", "Name": "Y"}, {"Id": "1", "Name": "X2"}, {"Id": "4", "Name": "W"}]))
    c = compare.compare_query(a, b)
    assert c.key_column == "Id" and c.same == 1
    assert c.changed == [("1", "Name", "X", "X2")]
    assert c.only_a == ["3"] and c.only_b == ["4"] and not c.identical


def test_compare_query_by_position_and_columns():
    a = QueryResult(columns=["Name", "Extra"], rows=[["a", "1"], ["b", "2"]])
    b = QueryResult(columns=["Name"], rows=[["a"]])
    c = compare.compare_query(a, b)
    assert c.key_column == "" and c.same == 1 and c.only_a == ["row 2"] and c.columns_only_a == ["Extra"]
    assert compare.compare_query(b, b).identical


# -- UI ---------------------------------------------------------------------------------
@pytest.fixture
def win(qapp):
    seen: list[httpx.Request] = []

    def handler(r: httpx.Request):
        seen.append(r)
        host = r.url.host
        if r.url.path == "/services/data/":
            return httpx.Response(200, json=[{"version": "58.0"}, {"version": "63.0"}])
        if r.url.path.endswith("/query"):
            if host.startswith("a."):
                return httpx.Response(200, text=q([{"Id": "1", "Name": "Same"}, {"Id": "2", "Name": "Old"}]))
            return httpx.Response(200, text=q([{"Id": "1", "Name": "Same"}, {"Id": "2", "Name": "New"}]))
        if r.url.path.endswith("/limits"):
            return httpx.Response(200, json={"DailyApiRequests": {"Max": 100 if host.startswith("a.") else 200}})
        return httpx.Response(404, json=[{"errorCode": "NOT_FOUND", "message": "nope"}])

    w = MainWindow(Database(":memory:"), MemoryCredentialStore(),
                   lambda: httpx.Client(transport=httpx.MockTransport(handler)))
    w.seen = seen
    for name, inst, tok in (("OrgA", INST_A, TOK_A), ("OrgB", INST_B, TOK_B)):
        o = w.orgs.add(Org(name=name, org_type="Production", login_url="https://login.salesforce.com",
                           auth_flow="Client Credentials", client_id="c", api_version="v60.0"))
        w.auth.complete(AuthResult(o.id, TokenSet(tok, inst, ""), "00D1", "u"))
    w.orgs_by_name = {o.name: o for o in w.orgs.list_orgs()}
    yield w
    QThreadPool.globalInstance().waitForDone(3000)
    w.close()


def _compare_tab(win):
    win.tools_panel.buttons["compare"].click()
    tab = win.workspace.current_tool()
    tab.org_box["a"].setCurrentIndex(tab.org_box["a"].findText("OrgA"))
    tab.org_box["b"].setCurrentIndex(tab.org_box["b"].findText("OrgB"))
    return tab


def _done(tab):
    return wait_until(lambda: tab.run_button.text() == "Compare" and tab.status.text() in ("Done.", "One or both requests failed."))


def test_each_side_uses_its_own_org_token_and_host(win):
    tab = _compare_tab(win)
    tab.editor.setPlainText("SELECT Id, Name FROM Account")
    tab.run()
    assert _done(tab)
    by_host = {r.url.host: r for r in win.seen}
    assert by_host["a.my.salesforce.com"].headers["authorization"] == f"Bearer {TOK_A}"
    assert by_host["b.my.salesforce.com"].headers["authorization"] == f"Bearer {TOK_B}"
    assert "1 identical" in tab.summary.toPlainText() and "'Old' → 'New'" in tab.summary.toPlainText()
    assert TOK_A not in tab.summary.toPlainText() + tab.diff.toPlainText()
    assert "Old" in tab.pane["a"].toPlainText() and "New" in tab.pane["b"].toPlainText()


def test_rest_compare_with_per_side_versions(win):
    tab = _compare_tab(win)
    tab.mode.setCurrentIndex(tab.mode.findData("rest"))
    tab.editor.setPlainText("/services/data/{{api_version}}/limits")
    tab.version_edit["a"].setText("58")
    tab.version_edit["b"].setText("v63.0")
    tab.run()
    assert _done(tab)
    paths = sorted(r.url.path for r in win.seen)
    assert paths == ["/services/data/v58.0/limits", "/services/data/v63.0/limits"]
    assert "differ" in tab.summary.toPlainText() and '"Max": 200' in tab.diff.toPlainText()


def test_compare_rejects_bad_input_and_non_select(win):
    tab = _compare_tab(win)
    tab.editor.setPlainText("DELETE FROM Account")
    tab.run()
    assert "SELECT" in tab.status.text() and not win.seen
    tab.editor.setPlainText("SELECT Id FROM Account")
    tab.version_edit["a"].setText("banana")
    tab.run()
    assert "API version" in tab.status.text() and not win.seen
    tab.mode.setCurrentIndex(tab.mode.findData("rest"))
    tab.version_edit["a"].setText("")
    tab.editor.setPlainText("https://evil.example/x")
    tab.run()
    assert "not a full URL" in tab.status.text() and not win.seen


def test_compare_reports_failing_side(win):
    tab = _compare_tab(win)
    win.auth.invalidate(win.orgs_by_name["OrgB"].id)  # B loses its session
    tab.editor.setPlainText("SELECT Id FROM Account")
    tab.run()
    assert _done(tab)
    assert "OrgB" in tab.summary.toPlainText() and "failed" in tab.status.text()
    assert not any(r.url.host.startswith("b.") for r in win.seen)


def test_version_override_applies_to_requests_and_validates(win):
    win.apply_version("61")
    assert win.requests.version_override == "v61.0"
    v, _, _ = win.requests.variables(win.orgs_by_name["OrgA"].id)
    assert v["api_version"] == "v61.0"
    v, _, _ = win.requests.variables(win.orgs_by_name["OrgA"].id, "v50.0")  # explicit beats override
    assert v["api_version"] == "v50.0"
    win.apply_version("junk")
    assert win.requests.version_override == "v61.0"
    win.apply_version("Org default")
    assert win.requests.version_override is None
    v, _, _ = win.requests.variables(win.orgs_by_name["OrgA"].id)
    assert v["api_version"] == "v60.0"


def test_refresh_versions_populates_picker(win):
    win.orgs.set_active(win.orgs_by_name["OrgA"].id)
    win.refresh_versions()
    assert wait_until(lambda: win.version_combo.findText("v63.0") >= 0)
    assert win.version_combo.findText("v62.0") < 0 and win.version_combo.itemText(0) == "Org default"
