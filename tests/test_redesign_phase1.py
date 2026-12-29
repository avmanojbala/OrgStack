"""Redesign phase 1: command registry, connection bar, workspace tab behaviours."""

from __future__ import annotations

import pytest

from app.commands import Command, CommandRegistry
from app.main_window import MainWindow
from app.tokens import apply_tokens
from database.db import Database
from database.models import Org
from security.credential_store import MemoryCredentialStore
from services.request_service import RequestSpec
from ui.topbar import TopBar


def test_registry_register_run_search():
    reg = CommandRegistry()
    hit: list[int] = []
    reg.register(Command("a.open", "Open Limits", "Tools", callback=lambda: hit.append(1)))
    reg.register(Command("b.new", "New Request", "File"))
    with pytest.raises(ValueError):
        reg.register(Command("a.open", "dup"))
    assert reg.run("a.open") and hit == [1]
    assert not reg.run("missing")
    assert [c.id for c in reg.search("lim")] == ["a.open"]
    assert [c.id for c in reg.search("nwr")] == ["b.new"]  # subsequence match
    assert len(reg.search("")) == 2


def test_disabled_command_does_not_run():
    hit: list[int] = []
    Command("x", "X", callback=lambda: hit.append(1), enabled=lambda: False).run()
    assert hit == []


def test_tokens_replace_known_only():
    assert apply_tokens("a @prod@ b @nope@") == "a #f85149 b @nope@"


def test_topbar_org_actions_and_production_tint(qapp):
    bar = TopBar()
    added, managed = [], []
    bar.add_org_requested.connect(lambda: added.append(1))
    bar.manage_orgs_requested.connect(lambda: managed.append(1))
    chosen: list[int] = []
    bar.org_selected.connect(chosen.append)
    bar.set_orgs([(1, "One"), (2, "Two")], 2)
    assert bar.org_combo.currentText() == "Two"
    add_i = bar.org_combo.findData("__add_org__")
    bar.org_combo.activated.emit(add_i)
    assert added == [1] and bar.org_combo.currentText() == "Two" and chosen == []  # selection unchanged
    bar.org_combo.activated.emit(bar.org_combo.findData("__manage_orgs__"))
    assert managed == [1]
    bar.org_combo.activated.emit(0)
    assert chosen == [1]
    bar.set_org_type("Production")
    assert bar.property("prod") is True and bar.org_badge.text() == "PRODUCTION"
    bar.set_org_type("Sandbox")
    assert bar.property("prod") is False
    bar.set_org_type(None)
    assert not bar.org_badge.isVisible()


def _win(qapp) -> MainWindow:
    return MainWindow(Database(":memory:"), MemoryCredentialStore())


def test_main_window_shows_org_type_and_version_in_bar(qapp):
    win = _win(qapp)
    win.orgs.add(Org(name="Prod", org_type="Production"))
    assert win.topbar.property("prod") is True
    assert win.version_combo.parent() is not None and win.topbar.control_bar.isAncestorOf(win.version_combo)
    assert win.topbar.control_bar.isAncestorOf(win.topbar.details_button)


def test_tab_navigation_and_reopen(qapp):
    win = _win(qapp)
    ws = win.workspace
    first = ws.current_request()
    first.url_input.setText("{{instance_url}}/one")
    t2 = ws.new_request_tab()
    t2.url_input.setText("{{instance_url}}/two")
    assert ws.count() == 2 and ws.currentIndex() == 1
    ws.select_next()
    assert ws.currentIndex() == 0
    ws.select_previous()
    assert ws.currentIndex() == 1
    win.commands.run("tab.go1")
    assert ws.currentIndex() == 0
    ws.close_tab(1)
    reopened = ws.reopen_closed_tab()
    assert reopened is not None and reopened.url_input.text().endswith("/two")
    assert ws.reopen_closed_tab() is None


def test_close_others_and_to_right_and_duplicate(qapp):
    win = _win(qapp)
    ws = win.workspace
    for n in range(3):
        ws.new_request_tab().url_input.setText(f"u{n}")
    assert ws.count() == 4
    dup = ws.duplicate_tab(2)
    assert dup is not None and dup.url_input.text() == "u1" and dup.item_id is None
    ws.close_to_right(1)
    assert ws.count() == 2
    ws.close_others(0)
    assert ws.count() == 1


def test_tool_tab_focuses_existing_but_soql_allows_many(qapp):
    win = _win(qapp)
    win.open_tool("limits")
    win.open_tool("limits")
    kinds = [getattr(win.workspace.widget(i), "tool_kind", None) for i in range(win.workspace.count())]
    assert kinds.count("limits") == 1
    win.open_tool("soql")
    win.open_tool("soql")
    kinds = [getattr(win.workspace.widget(i), "tool_kind", None) for i in range(win.workspace.count())]
    assert kinds.count("soql") == 2


def test_snapshot_has_only_ids_and_tool_kinds(qapp):
    win = _win(qapp)
    secret = RequestSpec(method="GET", url="https://x/y?token=SECRET123")
    win.workspace.open_request(secret)  # unsaved: must not appear in the snapshot
    win.open_tool("limits")
    snap = win.workspace.snapshot()
    assert snap["tabs"] == [{"type": "tool", "kind": "limits"}]
    assert "SECRET123" not in repr(snap)


# ---- phase 2 ----
def test_tools_grouped_filtered_and_complete(qapp):
    from ui.tools_panel import GROUPS, TOOLS, ToolsPanel

    grouped = [k for _, keys in GROUPS for k in keys]
    assert sorted(grouped) == sorted(k for k, _ in TOOLS)  # every tool exactly once
    panel = ToolsPanel()
    panel.show()
    opened: list[str] = []
    panel.tool_requested.connect(opened.append)
    panel.search.setText("limit")
    assert panel.buttons["limits"].isVisible() and not panel.buttons["soql"].isVisible()
    panel.search.returnPressed.emit()
    assert opened == ["limits"]
    panel.search.setText("")
    assert panel.buttons["soql"].isVisible()


def test_activity_bar_has_icons_and_tool_commands(qapp):
    win = _win(qapp)
    for key, btn in win.sidebar._buttons.items():
        if key != "settings":
            assert not btn.icon().isNull() and btn.toolTip()
    assert win.commands.run("tool.limits")
    assert win.workspace.tool_tab_for_kind("limits") is not None
    win.commands.run("view.history")
    assert win.sidebar._stack.currentIndex() == win.sidebar._keys.index("history")


def test_collections_filter_and_method_color(qapp):
    win = _win(qapp)
    svc = win.collections
    cid = svc.create_collection("Accounts")
    svc.save_request("List accounts", cid, RequestSpec(method="GET", url="https://x.test/a"))
    svc.save_request("Create lead", cid, RequestSpec(method="POST", url="https://x.test/l"))
    panel = win.collections_panel
    coll = panel.tree.topLevelItem(0)
    assert coll.childCount() == 2
    methods = {coll.child(i).text(0).split(" ", 1)[0] for i in range(2)}
    assert methods == {"GET", "POST"}  # badge delegate paints these per row
    panel.search.setText("lead")
    hidden = [coll.child(i).isHidden() for i in range(2)]
    assert sorted(hidden) == [False, True]
    assert not coll.isHidden()
    panel.search.setText("")
    assert not any(coll.child(i).isHidden() for i in range(2))


# -- Phase 3: request builder -------------------------------------------------
def test_curl_redacts_secrets_and_keeps_variables():
    from services.curl import to_curl
    spec = RequestSpec(
        method="POST", url="{{instance_url}}/services/data/{{api_version}}/sobjects/Lead",
        params=[(True, "q", "a b")],
        headers=[(True, "Authorization", "Bearer SUPERSECRET"), (True, "X-Trace", "1"), (False, "Off", "x")],
        auth_type="Bearer Token", bearer_token="TOPSECRET", body_type="JSON", body_text='{"a": "it\'s"}',
    )
    out = to_curl(spec)
    assert "SUPERSECRET" not in out and "TOPSECRET" not in out
    assert "<ACCESS_TOKEN>" in out and "{{instance_url}}" in out
    assert "X-Trace: 1" in out and "Off" not in out
    assert out.startswith("curl -X POST")
    # session auth without an explicit header gets a placeholder, never a value
    out2 = to_curl(RequestSpec(url="https://x.test", auth_type="Salesforce Org Session"))
    assert "Bearer <ACCESS_TOKEN>" in out2


def test_variable_hint_and_names_only_provider(qapp):
    win = _win(qapp)
    tab = win.workspace.current_request()
    assert win.requests.variable_names() == set()  # no org, no env
    tab.variable_names_provider = lambda: {"instance_url"}
    tab.url_input.setText("{{instance_url}}/x/{{nope}}")
    assert not tab.var_hint.isHidden()
    assert "{{nope}}" in tab.var_hint.text() and "instance_url" not in tab.var_hint.text()
    tab.url_input.setText("{{instance_url}}/x")
    assert tab.var_hint.property("state") == "ok"
    tab.url_input.setText("plain")
    assert tab.var_hint.isHidden()


def test_dirty_marker_only_for_saved_and_cleared_on_bind(qapp):
    win = _win(qapp)
    tab = win.workspace.current_request()
    tab.url_input.setText("https://a.test")
    assert not tab.dirty                      # unsaved tabs are never "dirty"
    tab.load_spec(RequestSpec(url="https://a.test"), "Saved", 7)
    assert not tab.dirty
    tab.url_input.setText("https://b.test")
    assert tab.dirty
    assert win.workspace.tabText(win.workspace.indexOf(tab)).endswith("●")
    tab.bind(7, "Saved")
    assert not tab.dirty
    assert not win.workspace.tabText(win.workspace.indexOf(tab)).endswith("●")


def test_config_tab_labels_show_counts(qapp):
    win = _win(qapp)
    tab = win.workspace.current_request()
    ct = tab.config_tabs
    ct.params.set_rows([(True, "a", "1"), (True, "b", "2"), (False, "c", "3")])
    ct._update_labels()
    assert ct.tabText(0) == "Params (2)"
    ct.body.type_combo.setCurrentText("JSON")
    assert ct.tabText(3) == "Body •"
