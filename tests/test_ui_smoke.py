"""Headless smoke tests for the Phase 1 UI skeleton (run with QT_QPA_PLATFORM=offscreen)."""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QApplication

from app.config import HTTP_METHODS, SIDEBAR_SECTIONS
from app.main_window import MainWindow
from database.db import Database
from security.credential_store import MemoryCredentialStore
from app.theme import load_theme


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance() or QApplication([])
    load_theme(app)
    return app


def test_window_builds(qapp):
    win = MainWindow(Database(":memory:"), MemoryCredentialStore())
    assert win.workspace.count() == 1
    assert win.workspace.current_request() is not None


def test_methods_and_sections(qapp):
    win = MainWindow(Database(":memory:"), MemoryCredentialStore())
    tab = win.workspace.current_request()
    assert [tab.method_combo.itemText(i) for i in range(tab.method_combo.count())] == list(HTTP_METHODS)
    assert len(SIDEBAR_SECTIONS) == 6


def test_tab_close_never_leaves_empty(qapp):
    win = MainWindow(Database(":memory:"), MemoryCredentialStore())
    win.workspace.close_tab(0)
    assert win.workspace.count() == 1


def test_send_without_url_shows_error(qapp):
    win = MainWindow(Database(":memory:"), MemoryCredentialStore())
    tab = win.workspace.current_request()
    tab.send_button.click()
    assert "Enter a URL" in tab.response.placeholder.text()


def test_key_value_table_adds_rows(qapp):
    win = MainWindow(Database(":memory:"), MemoryCredentialStore())
    table = win.workspace.current_request().config_tabs.params
    table.item(0, 1).setText("q")
    table.item(0, 2).setText("1")
    assert table.rowCount() == 2
    assert table.rows() == [(True, "q", "1")]
