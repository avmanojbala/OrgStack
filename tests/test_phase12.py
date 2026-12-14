"""Phase 12 tests: async job monitor and Apex/Flow source viewer."""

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
from services import devtools
from services.auth_service import AuthResult

INSTANCE = "https://acme.my.salesforce.com"
TOKEN = "00D5g000001AbCd!AQEAQsecrettokenvalue123456"
CLS_ID = "01p5g00000ABCDE"
FLOW_VER = "301000000000001AAA"
SEEN: list[httpx.Request] = []


def wait_until(cond, timeout=5.0):
    end = time.time() + timeout
    while time.time() < end:
        QApplication.processEvents()
        if cond():
            return True
        time.sleep(0.01)
    return False


def handler(r: httpx.Request):
    SEEN.append(r)
    p, q = r.url.path, r.url.params.get("q", "")
    if p.endswith("/query") and "AsyncApexJob" in q:
        return httpx.Response(200, json={"totalSize": 2, "done": True, "records": [
            {"attributes": {}, "Id": "707A", "JobType": "BatchApex", "Status": "Processing", "ApexClass": {"Name": "Nightly"},
             "JobItemsProcessed": 1, "TotalJobItems": 5, "NumberOfErrors": 0, "CreatedDate": "2026-01-01"},
            {"attributes": {}, "Id": "707B", "JobType": "Future", "Status": "Failed", "ApexClass": {"Name": "Sync"},
             "NumberOfErrors": 1, "ExtendedStatus": "boom"}]})
    if p.endswith("/jobs/ingest"):
        return httpx.Response(200, json={"records": [{"id": "750A", "operation": "insert", "object": "Account",
                                                      "state": "InProgress", "numberRecordsProcessed": 3}]})
    if p.endswith("/tooling/query") and "FROM ApexClass WHERE Id" in q:
        return httpx.Response(200, json={"records": [{"Name": "Foo", "Body": "public class Foo {\n}\n"}], "done": True})
    if p.endswith("/tooling/query") and "FROM ApexClass" in q:
        return httpx.Response(200, json={"totalSize": 1, "done": True, "records": [{"Id": CLS_ID, "Name": "Foo", "Status": "Active"}]})
    if p.endswith("/tooling/query") and "FlowDefinition" in q:
        return httpx.Response(200, json={"totalSize": 2, "done": True, "records": [
            {"Id": "300A", "DeveloperName": "Active_Flow", "ActiveVersionId": FLOW_VER, "LatestVersionId": FLOW_VER},
            {"Id": "300B", "DeveloperName": "Empty_Flow", "ActiveVersionId": None, "LatestVersionId": None}]})
    if p.endswith(f"/tooling/sobjects/Flow/{FLOW_VER}"):
        return httpx.Response(200, json={"FullName": "Active_Flow-1", "Metadata": {"processType": "Flow", "label": "A"}})
    return httpx.Response(404, json=[{"errorCode": "NOT_FOUND", "message": "nope"}])


@pytest.fixture
def win(qapp):
    SEEN.clear()
    w = MainWindow(Database(":memory:"), MemoryCredentialStore(),
                   lambda: httpx.Client(transport=httpx.MockTransport(handler)))
    org = w.orgs.add(Org(name="Acme", org_type="Production", login_url="https://login.salesforce.com",
                         auth_flow="Client Credentials", client_id="c"))
    w.auth.complete(AuthResult(org.id, TokenSet(TOKEN, INSTANCE, ""), "00D1", "u"))
    yield w
    QThreadPool.globalInstance().waitForDone(3000)
    w.close()


def _open(win, key):
    win.tools_panel.buttons[key].click()
    return win.workspace.current_tool()


def test_specs_are_read_only_and_validated():
    assert devtools.async_apex_spec(10_000).params[0][2].endswith("LIMIT 500")
    assert devtools.bulk_jobs_spec().method == "GET"
    assert "LIKE '%Foo%'" in devtools.list_spec("Apex Class", "Foo").params[0][2]
    for bad in ("a' OR '1'='1", "x%", "a b"):
        with pytest.raises(ValueError):
            devtools.list_spec("Apex Class", bad)
    for bad in ("", "abc'--", "../x"):
        with pytest.raises(ValueError):
            devtools.source_spec("Apex Class", bad)
    with pytest.raises(ValueError):
        devtools.list_spec("Layout")
    assert devtools.source_spec("Flow", FLOW_VER).url.endswith(f"/tooling/sobjects/Flow/{FLOW_VER}")


def test_parsers():
    assert devtools.parse_bulk_jobs(json.dumps({"records": [{"id": "1", "state": "Open"}]}))[0][0] == "1"
    for bad in ("x", "[]", "{}"):
        with pytest.raises(ValueError):
            devtools.parse_bulk_jobs(bad)
    s = devtools.parse_source("Apex Trigger", json.dumps({"records": [{"Name": "T", "Body": "trigger T {}"}]}))
    assert s.text == "trigger T {}" and s.language == "apex"
    with pytest.raises(ValueError):
        devtools.parse_source("Apex Class", json.dumps({"records": []}))
    with pytest.raises(ValueError):
        devtools.parse_source("Apex Class", json.dumps({"records": [{"Name": "M", "Body": None}]}))
    assert devtools.flow_version_id({"ActiveVersionId": "", "LatestVersionId": "L"}) == "L"


def test_jobs_tab(win):
    tab = _open(win, "jobs")
    tab.run()
    assert wait_until(lambda: tab.apex.rowCount() == 2 and tab.bulk.rowCount() == 1)
    assert "2 Apex jobs" in tab.status.text()
    assert "· 2 active" in tab.status.text()  # processing apex + in-progress bulk
    tab.filter.setText("nightly")
    assert tab.apex.rowCount() == 1 and tab.bulk.rowCount() == 0
    assert all(r.method == "GET" for r in SEEN)
    assert all(r.headers.get("authorization") == f"Bearer {TOKEN}" for r in SEEN)


def test_code_viewer_apex_and_flow(win, tmp_path):
    tab = _open(win, "code")
    tab.name_filter.setText("Foo")
    tab.run()
    assert wait_until(lambda: tab.items.count() == 1)
    tab.items.setCurrentRow(0)
    assert wait_until(lambda: tab.viewer.toPlainText().startswith("public class Foo"))
    out = tmp_path / "Foo.cls"
    tab.write_source(out)
    assert out.read_text() == "public class Foo {\n}\n"
    tab.kind.setCurrentText("Flow")
    tab.name_filter.setText("")
    tab.run()
    assert wait_until(lambda: tab.items.count() == 2)
    tab.items.setCurrentRow(1)  # no version -> friendly error, no request for source
    assert "no version" in tab.status.text()
    tab.items.setCurrentRow(0)
    assert wait_until(lambda: '"processType"' in tab.viewer.toPlainText())
