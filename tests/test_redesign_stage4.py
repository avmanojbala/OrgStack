"""Stage 4: keyboard navigation, reset layout, theme polish."""
from app import layout_state
from app.main_window import MainWindow
from database.db import Database
from security.credential_store import MemoryCredentialStore


def _win(qapp):
    return MainWindow(Database(":memory:"), MemoryCredentialStore())


def test_commands_registered(qapp):
    win = _win(qapp)
    for cid in ("request.focus_url", "layout.reset", "request.section1", "request.section7"):
        assert win.commands.get(cid) is not None, cid


def test_section_shortcut_and_focus_url(qapp):
    win = _win(qapp)
    win.show()
    tab = win.workspace.currentWidget()
    win._select_request_section(3)
    assert tab.config_tabs.currentIndex() == 3
    win._select_request_section(99)  # out of range is ignored
    assert tab.config_tabs.currentIndex() == 3
    win._focus_url()
    assert tab.url_input.hasFocus() or win.focusWidget() is tab.url_input


def test_reset_layout_restores_defaults(qapp):
    win = _win(qapp)
    win.show()
    tab = win.workspace.currentWidget()
    tab.splitter.setSizes([700, 300])
    win.reset_layout()
    a, b = tab.splitter.sizes()
    assert abs(a / (a + b) - layout_state.DEFAULT_REQUEST_RATIO) < 0.05


def test_theme_has_popup_style():
    from pathlib import Path
    qss = (Path(__file__).parent.parent / "app" / "styles" / "theme.qss").read_text()
    assert "DetailsPopup" in qss and "QPushButton:focus" in qss
