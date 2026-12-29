"""Redesign phase 5: tab decoration, history colours, rail badges, settings panel."""

from __future__ import annotations

from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QLabel

from app.main_window import MainWindow
from database.db import Database
from database.models import Org
from security.credential_store import MemoryCredentialStore
from services.history_service import HistoryEntry
from services.request_service import RequestSpec
from ui.history_panel import HistoryPanel
from ui.settings_panel import RESTORE_KEY, SettingsPanel, restore_enabled


def _win(qapp) -> MainWindow:
    return MainWindow(Database(":memory:"), MemoryCredentialStore())


def test_request_tab_has_method_icon_and_prod_marker(qapp):
    win = _win(qapp)
    ws = win.workspace
    assert not ws.tabIcon(0).isNull()
    org = win.orgs.add(Org(name="Prod", org_type="Production"))
    win.orgs.set_active(org.id)
    assert ws.tabBar().property("prod") is True
    assert "Prod (Production)" in ws.tabToolTip(0)
    sb = win.orgs.add(Org(name="Box", org_type="Sandbox"))
    win.orgs.set_active(sb.id)
    assert ws.tabBar().property("prod") is False


def test_history_status_colors():
    def e(status):
        return HistoryEntry(1, "", "GET", "u", "", status, None, None, "")
    assert HistoryPanel.status_color(e(200)) == "#3fb950"
    assert HistoryPanel.status_color(e(404)) == "#e5a50a"
    assert HistoryPanel.status_color(e(503)) == "#f85149"
    assert HistoryPanel.status_color(e(None)) == "#f85149"


def test_rail_badges_follow_data(qapp):
    win = _win(qapp)
    cid = win.collections.create_collection("C")
    win.collections.save_request("r1", cid, RequestSpec(method="GET", url="/a"))
    win.collections.save_request("r2", cid, RequestSpec(method="GET", url="/b"))
    badge = win.sidebar._badges["collections"]
    assert badge.text() == "2" and not badge.isHidden()
    assert "history" not in win.sidebar._badges or win.sidebar._badges["history"].isHidden()


def test_settings_panel_toggle_persists(qapp, tmp_path):
    s = QSettings(str(tmp_path / "t.ini"), QSettings.Format.IniFormat)
    assert restore_enabled(s)
    panel = SettingsPanel(s, db_path="/x/orgstack.sqlite3")
    panel.restore_box.setChecked(False)
    assert s.value(RESTORE_KEY) == "false" and not restore_enabled(s)
    texts = [lb.text() for lb in panel.findChildren(QLabel)]
    assert any("TLS certificate verification: always on" in t for t in texts)
