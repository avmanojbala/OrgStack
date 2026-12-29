"""Phase 11 tests: org limits, API usage monitor, metadata explorer."""

from __future__ import annotations

import csv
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
from services import limits, metadata
from services.auth_service import AuthResult

INSTANCE = "https://acme.my.salesforce.com"
TOKEN = "00D5g000001AbCd!AQEAQsecrettokenvalue123456"

LIMITS = {"DailyApiRequests": {"Max": 15000, "Remaining": 600}, "DataStorageMB": {"Max": 100, "Remaining": 90},
          "Zero": {"Max": 0, "Remaining": 0}, "Odd": "x"}
DESCRIBE = {
    "name": "Account", "label": "Account", "custom": False, "keyPrefix": "001",
    "fields": [
        {"name": "Id", "label": "Account ID", "type": "id", "length": 18, "nillable": False, "createable": False},
        {"name": "Name", "label": "Account Name", "type": "string", "length": 255, "nillable": False, "createable": True,
         "updateable": True},
        {"name": "Rating", "label": "Rating", "type": "picklist", "nillable": True, "updateable": True,
         "picklistValues": [{"value": "Hot", "active": True}, {"value": "Old", "active": False}, {"value": "Cold"}]},
        {"name": "OwnerId", "label": "Owner", "type": "reference", "referenceTo": ["User"], "nillable": False,
         "createable": True, "defaultedOnCreate": True},
        {"name": "Score__c", "label": "Score", "type": "double", "custom": True, "calculated": True},
    ],
    "childRelationships": [{"relationshipName": "Contacts", "childSObject": "Contact", "field": "AccountId"},
                           {"relationshipName": None, "childSObject": "Note", "field": "ParentId"}],
}


def wait_until(cond, timeout=5.0):
    end = time.time() + timeout
    while time.time() < end:
        QApplication.processEvents()
        if cond():
            return True
        time.sleep(0.01)
    return False


def test_parse_limits_sorts_and_levels():
    out = limits.parse_limits(json.dumps(LIMITS))
    assert [x.name for x in out] == ["DailyApiRequests", "DataStorageMB", "Zero"]
    api = out[0]
    assert api.used == 14400 and api.level == "warning" and round(api.percent, 1) == 96.0 or api.level == "critical"
    assert out[2].percent == 0 and out[2].level == "ok"
    for bad in ("nope", "[]", "{}"):
        with pytest.raises(ValueError):
            limits.parse_limits(bad)


def test_parse_api_usage():
    assert limits.parse_api_usage([("Sforce-Limit-Info", "api-usage=25/15000")]) == (25, 15000)
    assert limits.parse_api_usage([("sforce-limit-info", "per-app-api-usage=1/2; api-usage=3/4")]) == (3, 4)
    assert limits.parse_api_usage([("Sforce-Limit-Info", "api-usage=1/0")]) is None
    assert limits.parse_api_usage([]) is None


def test_parse_describe():
    d = metadata.parse_describe(json.dumps(DESCRIBE))
    by = {f.name: f for f in d.fields}
    assert by["Name"].required and not by["Id"].required and not by["OwnerId"].required
    assert by["Rating"].picklist == ["Hot", "Cold"]  # inactive values dropped
    assert by["OwnerId"].references == ["User"] and by["Score__c"].formula and by["Score__c"].custom
    assert d.children[1] == ("", "Note", "ParentId")
    assert metadata.select_all(d).startswith("SELECT Id, Name, Rating") and metadata.select_all(d).endswith("FROM Account")
    for bad in ("x", "[]", "{}"):
        with pytest.raises(ValueError):
            metadata.parse_describe(bad)
    with pytest.raises(ValueError):
        metadata.parse_objects("{}")


@pytest.fixture
def win(qapp):
    def handler(r: httpx.Request):
        p = r.url.path
        hdr = {"Sforce-Limit-Info": "api-usage=14400/15000"}
        if p.endswith("/limits"):
            return httpx.Response(200, json=LIMITS, headers=hdr)
        if p.endswith("/sobjects"):
            return httpx.Response(200, json={"sobjects": [
                {"name": "Zed__c", "label": "Zed", "custom": True, "queryable": True},
                {"name": "Account", "label": "Account", "custom": False, "queryable": True}]})
        if p.endswith("/sobjects/Account/describe"):
            return httpx.Response(200, json=DESCRIBE)
        return httpx.Response(404, json=[{"errorCode": "NOT_FOUND", "message": "nope"}])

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


def test_limits_tab_and_usage_monitor(win):
    tab = _open(win, "limits")
    tab.run()
    assert wait_until(lambda: tab.table.rowCount() == 3)
    assert tab.table.item(0, 0).text() == "DailyApiRequests" and tab.table.item(0, 4).text() == "96.0%"
    tab.filter.setText("storage")
    assert tab.table.rowCount() == 1
    usage = win.topbar.detail_values["API usage"].text()
    assert "14,400 / 15,000" in usage and "Acme" in usage
    assert TOKEN not in usage


def test_limits_error_is_shown(win):
    win.auth.invalidate(win.orgs.active_org().id)
    tab = _open(win, "limits")
    tab.run()
    assert wait_until(lambda: tab.status.text() != "Press Refresh to load the active org's limits.")
    assert tab.table.rowCount() == 0


def test_metadata_explorer_flow(win, tmp_path, qapp):
    tab = _open(win, "metadata")
    tab.run()
    assert wait_until(lambda: tab.object_list.count() == 2)
    assert tab.object_list.item(0).text() == "Account"
    tab.custom_only.setChecked(True)
    assert tab.object_list.count() == 1
    tab.custom_only.setChecked(False)
    tab.object_filter.setText("acc")
    assert tab.object_list.count() == 1
    tab.object_list.setCurrentRow(0)
    assert wait_until(lambda: tab.fields.rowCount() == 5)
    assert tab.children.rowCount() == 2
    tab.field_filter.setText("rat")
    assert tab.fields.rowCount() == 1
    tab.fields.selectRow(0)
    assert tab.picklist.toPlainText() == "Hot\nCold"
    tab.copy_select_statement()
    assert "FROM Account" in QApplication.clipboard().text()
    out = tmp_path / "f.csv"
    tab.field_filter.setText("")
    tab.write_csv(out)
    rows = list(csv.reader(out.open()))
    assert rows[0][0] == "API name" and len(rows) == 6
