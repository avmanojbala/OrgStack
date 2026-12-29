"""Stage 3: topbar connection details popover, collections badges and expand/collapse."""
from app.main_window import MainWindow
from database.db import Database
from security.credential_store import MemoryCredentialStore
from services.request_service import RequestSpec


def _win(qapp):
    return MainWindow(Database(":memory:"), MemoryCredentialStore())


def test_topbar_order_and_details(qapp):
    win = _win(qapp)
    bar = win.topbar
    assert bar.details_button is not None
    assert set(bar.detail_values) >= {"Org", "Type", "Status", "Username", "Instance", "API usage"}
    bar.set_usage("1 / 10 (10%) - Acme", "")
    assert "Acme" in bar.detail_values["API usage"].text()
    assert not hasattr(win, "usage_label")


def test_details_never_show_secrets(qapp):
    win = _win(qapp)
    for label in win.topbar.detail_values.values():
        assert "token" not in label.text().lower()


def test_expand_collapse_and_badges(qapp):
    win = _win(qapp)
    svc = win.collections
    cid = svc.create_collection("C")
    svc.save_request("r1", cid, RequestSpec(method="DELETE", url="https://x.test/1"))
    panel = win.collections_panel
    panel.refresh()
    coll = panel.tree.topLevelItem(0)
    panel.collapse_btn.click()
    assert not coll.isExpanded()
    panel.expand_btn.click()
    assert coll.isExpanded()
    assert coll.child(0).text(0).startswith("DELETE ")
    assert panel.tree.itemDelegate().__class__.__name__ == "_RequestDelegate"


def test_single_click_opens_request_and_toggles_collection(qapp):
    win = _win(qapp)
    svc = win.collections
    cid = svc.create_collection("C")
    svc.save_request("r1", cid, RequestSpec(method="GET", url="https://x.test/1"))
    panel = win.collections_panel
    panel.refresh()
    opened = []
    panel.open_requested.connect(opened.append)
    coll = panel.tree.topLevelItem(0)
    was = coll.isExpanded()
    panel.tree.itemClicked.emit(coll, 0)
    assert coll.isExpanded() != was
    panel.tree.itemClicked.emit(coll.child(0), 0)
    assert len(opened) == 1
