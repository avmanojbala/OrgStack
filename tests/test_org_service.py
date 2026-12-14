from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QApplication

from app.main_window import MainWindow
from app.theme import load_theme
from database.db import Database
from security.credential_store import MemoryCredentialStore
from database.models import Org
from services.org_service import OrgService, OrgValidationError
from ui.org_dialog import OrgDialog


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance() or QApplication([])
    load_theme(app)
    return app


@pytest.fixture
def svc(qapp):
    return OrgService(Database(":memory:"))


def pkce(name="Dev") -> Org:
    return Org(name=name, org_type="Sandbox", login_url="https://test.salesforce.com")


def test_add_list_and_first_org_becomes_active(svc):
    svc.add(pkce("B"))
    svc.add(pkce("A"))
    assert [o.name for o in svc.list_orgs()] == ["A", "B"]
    assert svc.active_org().name == "B"


def test_duplicate_name_rejected_case_insensitive(svc):
    svc.add(pkce("Dev"))
    with pytest.raises(OrgValidationError):
        svc.add(pkce("dev"))


@pytest.mark.parametrize("url", ["http://login.salesforce.com", "not a url", ""])
def test_login_url_must_be_https(svc, url):
    org = pkce()
    org.login_url = url
    with pytest.raises(OrgValidationError):
        svc.add(org)


def test_jwt_requires_username_and_client_id(svc):
    org = pkce()
    org.auth_flow = "JWT Bearer"
    with pytest.raises(OrgValidationError):
        svc.add(org)
    org.client_id, org.username = "key", "me@x.com"
    svc.add(org)


def test_update_and_delete_active_clears_state(svc):
    org = svc.add(pkce("Dev"))
    org.name = "Renamed"
    svc.update(org)
    assert svc.get(org.id).name == "Renamed"
    svc.delete(org.id)
    assert svc.active_org() is None and svc.list_orgs() == []


def test_switch_active(svc):
    a, b = svc.add(pkce("A")), svc.add(pkce("B"))
    svc.set_active(b.id)
    assert svc.active_org().id == b.id


def test_no_secret_columns_in_schema(svc):
    cols = {r["name"] for r in svc._db.conn.execute("PRAGMA table_info(orgs)")}
    assert not {c for c in cols if "secret" in c or "token" in c or "key" in c.replace("client_id", "")}


def test_dialog_roundtrip_and_flow_visibility(qapp):
    dlg = OrgDialog()
    dlg.show()
    dlg.name.setText("Prod")
    assert dlg.callback_url.isVisible() and not dlg.audience.isVisible()
    dlg.auth_flow.setCurrentText("JWT Bearer")
    assert dlg.audience.isVisible() and not dlg.callback_url.isVisible()
    dlg.client_id.setText("key")
    dlg.username.setText("u@x.com")
    org = dlg._collect()
    assert org.audience == "https://login.salesforce.com" and org.callback_url == ""


def test_main_window_topbar_follows_active_org(qapp):
    win = MainWindow(Database(":memory:"), MemoryCredentialStore())
    win.orgs.add(pkce("One"))
    two = win.orgs.add(pkce("Two"))
    assert win.topbar.org_combo.currentText() == "One"
    win.topbar.org_combo.setCurrentIndex(1)
    win.topbar.org_combo.activated.emit(1)
    assert win.orgs.active_org().id == two.id
    assert win.topbar.status_text.text() == "Not authenticated"
