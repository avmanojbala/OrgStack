"""Redesign phase 4: command palette."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest

from app.palette import PaletteProvider
from database.db import Database
from database.models import Org
from security.credential_store import MemoryCredentialStore
from app.main_window import MainWindow
from services.request_service import RequestSpec
from ui.command_palette import PaletteDialog


def _win(qapp) -> MainWindow:
    return MainWindow(Database(":memory:"), MemoryCredentialStore())


def _provider(win: MainWindow) -> PaletteProvider:
    return PaletteProvider(win.commands, win.orgs, win.collections, win.history, win._open_saved, win._open_history)


def test_modes_route_and_search(qapp):
    win = _win(qapp)
    win.orgs.add(Org(name="Acme Sandbox", org_type="Sandbox"))
    cid = win.collections.create_collection("Core")
    win.collections.save_request("Get accounts", cid, RequestSpec(method="GET", url="/x"))
    p = _provider(win)
    assert {r.kind for r in p.results(">")} == {"command"}
    assert [r.label for r in p.results("@acme")] == ["Switch to Acme Sandbox"]
    assert [r.label for r in p.results("/accounts")] == ["Get accounts"]
    assert p.results("#") == []
    assert all(r.kind == "help" for r in p.results("?"))
    mixed = {r.kind for r in p.results("a")}
    assert "command" in mixed and "request" in mixed
    assert not any("palette" in r.label.lower() for r in p.results(">"))  # no self-entry


def test_org_switch_and_disabled_command(qapp):
    win = _win(qapp)
    org = win.orgs.add(Org(name="Dev One", org_type="Developer"))
    p = _provider(win)
    [row] = p.results("@dev")
    row.run()
    assert win.orgs.active_org().id == org.id
    from app.commands import Command
    hit: list[int] = []
    win.commands.register(Command("t.off", "Zzz Disabled", "Test", callback=lambda: hit.append(1), enabled=lambda: False))
    [d] = p.results(">zzz")
    assert d.enabled is False
    win.commands.run("t.off")
    assert hit == []


def test_dialog_keyboard_flow(qapp):
    win = _win(qapp)
    ran: list[str] = []
    from app.commands import Command
    win.commands.register(Command("t.a", "Alpha Thing", "Test", callback=lambda: ran.append("a")))
    win.commands.register(Command("t.b", "Alpha Other", "Test", callback=lambda: ran.append("b")))
    dlg = PaletteDialog(_provider(win), win)
    dlg.show()
    dlg.input.setText(">alpha")
    assert dlg.list.count() == 2
    QTest.keyClick(dlg.input, Qt.Key.Key_Down)
    QTest.keyClick(dlg.input, Qt.Key.Key_Return)
    assert len(ran) == 1
    assert not dlg.isVisible()


def test_ctrl_k_command_registered(qapp):
    win = _win(qapp)
    c = win.commands.get("palette.open")
    assert c is not None and c.shortcut == "Ctrl+K"
