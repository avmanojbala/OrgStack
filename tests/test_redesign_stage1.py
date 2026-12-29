from app import layout_state
from ui.request_tab import RequestTab
from ui.key_value_table import KeyValueTable


def test_default_split_favours_response(qapp):
    layout_state.set_persistence(False)
    tab = RequestTab()
    tab.resize(1000, 800)
    tab.show()
    qapp.processEvents()
    a, b = tab.splitter.sizes()
    assert b > a and 0.25 < a / (a + b) < 0.5
    assert tab.splitter.childrenCollapsible() is False
    assert tab.config_tabs.minimumHeight() >= 100


def test_ratio_persistence_roundtrip(qapp, tmp_path, monkeypatch):
    from PySide6.QtCore import QSettings
    QSettings.setPath(QSettings.Format.NativeFormat, QSettings.Scope.UserScope, str(tmp_path))
    layout_state.set_persistence(True)
    try:
        layout_state.reset_layout()
        layout_state.save_ratio(0.5)
        assert layout_state.load_ratio() == 0.5
        layout_state.save_ratio(5)  # out of range ignored
        assert layout_state.load_ratio() == 0.5
        layout_state.reset_layout()
        assert layout_state.load_ratio() == layout_state.DEFAULT_REQUEST_RATIO
    finally:
        layout_state.set_persistence(False)


def test_compact_table_grows_with_rows(qapp):
    t = KeyValueTable(compact=True)
    h1 = t.maximumHeight()
    t.set_rows([(True, f"k{i}", "v") for i in range(5)])
    assert t.maximumHeight() > h1
    t.set_rows([(True, f"k{i}", "v") for i in range(40)])
    assert t.maximumHeight() < 600  # capped, scrolls beyond max rows


def test_params_tab_not_stretched(qapp):
    tab = RequestTab()
    tab.resize(1000, 900)
    tab.show()
    qapp.processEvents()
    assert tab.config_tabs.params.height() < 200
