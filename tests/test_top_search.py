from database.db import Database
from app.main_window import MainWindow
from security.credential_store import MemoryCredentialStore
from services.request_service import RequestSpec


def _win(qapp):
    w = MainWindow(Database(":memory:"), MemoryCredentialStore())
    w.resize(1100, 700)
    w.show()
    qapp.processEvents()
    return w


def test_plain_text_searches_saved_requests(qapp):
    win = _win(qapp)
    cid = win.collections.create_collection("C")
    win.collections.save_request("Find Accounts", cid, RequestSpec(method="GET", url="https://x.test/a"))
    bar = win.topbar.search
    bar.setText("accounts")
    labels = [bar.popup.item(i).text() for i in range(bar.popup.count())]
    assert any("Find Accounts" in t for t in labels)
    assert bar.property("mode") == "search"


def test_gt_switches_to_command_palette_and_runs(qapp):
    win = _win(qapp)
    bar = win.topbar.search
    bar.setText(">")
    assert bar.property("mode") == "command"
    assert bar.popup.isVisible() and bar.popup.count() > 3
    bar.setText(">reset layout")
    assert any("Reset Layout" in bar._rows[i].label or "layout" in bar._rows[i].label.lower() for i in range(len(bar._rows)))
    assert bar.run_selected()
    assert bar.text() == "" and not bar.popup.isVisible()


def test_ctrl_k_focuses_bar_in_command_mode(qapp):
    win = _win(qapp)
    win.open_palette()
    assert win.topbar.search.text() == ">"
