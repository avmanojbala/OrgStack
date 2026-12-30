"""SOQL query builder: pure generation/escaping plus the UI wired to the (mocked) org."""

from __future__ import annotations

import time

import httpx
import pytest
from PySide6.QtCore import QThreadPool, Qt
from PySide6.QtWidgets import QApplication

from app.main_window import MainWindow
from database.db import Database
from database.models import Org
from integrations.oauth import TokenSet
from security.credential_store import MemoryCredentialStore
from services import soql_builder as sb
from services.auth_service import AuthResult

INSTANCE = "https://acme.my.salesforce.com"
TOKEN = "00D5g000001AbCd!AQEAQsecrettokenvalue123456"


def test_build_full_query():
    q = sb.build(sb.QuerySpec("Account", ["Id", "Name"], [sb.Filter("Name", "LIKE", "Acme%"),
                 sb.Filter("AnnualRevenue", ">=", "100", "currency")], order_by="Name",
                 descending=True, nulls_first=False, limit=50))
    assert q == ("SELECT Id, Name FROM Account WHERE Name LIKE 'Acme%' AND AnnualRevenue >= 100 "
                 "ORDER BY Name DESC NULLS LAST LIMIT 50")


def test_defaults_or_in_and_null():
    q = sb.build(sb.QuerySpec("Contact", [], [sb.Filter("Email", "IS NULL"), sb.Filter("Title", "IN", "A, B")],
                              match_any=True))
    assert q == "SELECT Id FROM Contact WHERE Email = NULL OR Title IN ('A', 'B')"
    assert sb.condition(sb.Filter("Email", "IS NOT NULL")) == "Email != NULL"


def test_values_cannot_break_out():
    c = sb.condition(sb.Filter("Name", "=", "x' OR Name != '"))
    assert c == "Name = 'x\\' OR Name != \\''"
    for bad in ("Name; DROP", "a b", "1x"):
        with pytest.raises(ValueError):
            sb.build(sb.QuerySpec(bad))
    with pytest.raises(ValueError):
        sb.build(sb.QuerySpec("Account", ["Id FROM User --"]))
    with pytest.raises(ValueError):
        sb.condition(sb.Filter("Amount", "=", "1 OR 1=1", "double"))
    with pytest.raises(ValueError):
        sb.condition(sb.Filter("CreatedDate", "=", "tomorrow'", "datetime"))
    assert sb.condition(sb.Filter("CreatedDate", ">", "LAST_N_DAYS:7", "datetime")) == "CreatedDate > LAST_N_DAYS:7"
    assert sb.condition(sb.Filter("IsDeleted", "=", "TRUE", "boolean")) == "IsDeleted = true"
    with pytest.raises(ValueError):
        sb.build(sb.QuerySpec("Account", limit=0))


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
    def handler(r: httpx.Request):
        p = r.url.path
        if p.endswith("/sobjects"):
            return httpx.Response(200, json={"sobjects": [
                {"name": "Contact", "queryable": True}, {"name": "Account", "queryable": True},
                {"name": "FooEvent", "queryable": False}]})
        if p.endswith("/Account/describe"):
            return httpx.Response(200, json={"fields": [
                {"name": "Name", "type": "string"}, {"name": "Id", "type": "id"},
                {"name": "AnnualRevenue", "type": "currency"}, {"name": "Blob", "type": "base64"}]})
        return httpx.Response(200, json={"totalSize": 0, "done": True, "records": []})

    w = MainWindow(Database(":memory:"), MemoryCredentialStore(),
                   lambda: httpx.Client(transport=httpx.MockTransport(handler)))
    org = w.orgs.add(Org(name="Acme", org_type="Production", login_url="https://login.salesforce.com",
                         auth_flow="Client Credentials", client_id="c"))
    w.auth.complete(AuthResult(org.id, TokenSet(TOKEN, INSTANCE, ""), "00D1", "u"))
    yield w
    QThreadPool.globalInstance().waitForDone(3000)
    w.close()


def test_builder_ui_generates_query_into_editor(win):
    win.show()
    win.open_tool("soql")
    tab = win.workspace.current_tool()
    b = tab.builder
    assert wait_until(lambda: b.badge.text() == "2 objects")  # non-queryable object hidden
    assert [b.object_box.itemText(i) for i in range(b.object_box.count())] == ["Account", "Contact"]
    b.object_box.setEditText("Account")
    b._object_picked()
    assert wait_until(lambda: b.fields.list.count() == 4)
    assert b.fields.checked() == ["Id"]
    assert tab.editor.toPlainText() == "SELECT Id FROM Account"
    # tick Name through the popup list
    for i in range(b.fields.list.count()):
        if b.fields.list.item(i).text() == "Name":
            b.fields.list.item(i).setCheckState(Qt.CheckState.Checked)
    assert tab.editor.toPlainText() == "SELECT Id, Name FROM Account"
    b.filter_field.setEditText("AnnualRevenue")
    b.operator.setCurrentText(">")
    b.value.setText("abc")
    b.add_filter()  # invalid number: rejected, no chip
    assert b._filters == [] and "not a number" in tab.status.text()
    b.value.setText("100")
    b.add_filter()
    b.limit.setText("25")
    b.limit.editingFinished.emit()
    b.sort_box.setCurrentText("Name")
    b.direction.setCurrentIndex(1)
    assert tab.editor.toPlainText() == (
        "SELECT Id, Name FROM Account WHERE AnnualRevenue > 100 ORDER BY Name DESC NULLS FIRST LIMIT 25")
    b._remove_filter(0)
    assert "WHERE" not in tab.editor.toPlainText()
    b.toggle.setChecked(False)
    assert not b.body.isVisible()
