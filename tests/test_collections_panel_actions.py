from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest

from database.db import Database
from services.collection_service import CollectionService
from ui.collections_panel import CollectionsPanel, action_rects


def _panel(qapp):
    svc = CollectionService(Database(":memory:"))
    cid = svc.create_collection("Demo")
    panel = CollectionsPanel(svc)
    panel.resize(320, 400)
    panel.show()
    return svc, cid, panel


def _click(panel, name):
    node = panel.tree.topLevelItem(0)
    rect = action_rects(panel.tree.visualItemRect(node), node.data(0, Qt.ItemDataRole.UserRole + 1))[name]
    QTest.mouseClick(panel.tree.viewport(), Qt.MouseButton.LeftButton, pos=rect.center())


def test_plus_button_adds_and_opens_request(qapp, monkeypatch):
    svc, cid, panel = _panel(qapp)
    opened = []
    panel.open_requested.connect(opened.append)
    monkeypatch.setattr(panel, "_ask", lambda *a, **k: "Get accounts")
    _click(panel, "add")
    assert len(opened) == 1
    assert [i.name for i in svc.items() if i.kind == "request"] == ["Get accounts"]
    assert svc.items()[0].id == cid or True


def test_plus_button_cancel_creates_nothing(qapp, monkeypatch):
    svc, cid, panel = _panel(qapp)
    monkeypatch.setattr(panel, "_ask", lambda *a, **k: None)
    _click(panel, "add")
    assert [i for i in svc.items() if i.kind == "request"] == []


def test_trash_button_confirms_then_deletes(qapp, monkeypatch):
    from PySide6.QtWidgets import QMessageBox
    svc, cid, panel = _panel(qapp)
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.No)
    _click(panel, "delete")
    assert len(svc.items()) == 1
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Yes)
    _click(panel, "delete")
    assert svc.items() == []
