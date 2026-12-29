"""Stage 2: assertions, pre-request variables, request settings, Tests tab, JSON tree."""

import pytest

from services import spec_codec
from services.assertions import parse_pre_request, run_tests
from services.request_service import RequestError, RequestSpec, ResponseData, prepare


def _resp(body=b'{"totalSize": 2, "records": [{"Name": "Acme"}]}', status=200, headers=None):
    return ResponseData(status_code=status, reason="OK", headers=headers or [("Content-Type", "application/json")],
                        body=body, elapsed_ms=120.0)


def test_pre_request_parses_and_protects_reserved_names():
    got = parse_pre_request("# c\nlimit = 5\naccess_token = x\nbad name = 1\nobj=Account")
    assert got == {"limit": "5", "obj": "Account"}


def test_pre_request_overlay_in_prepare():
    spec = RequestSpec(method="GET", url="https://example.com/{{obj}}?n={{limit}}", pre_request="obj = Account\nlimit = 5")
    prepared = prepare(spec, {})
    assert "Account" in prepared.url and "limit=5" in prepared.url.replace("n=", "limit=")


def test_assertions_pass_and_fail():
    results = run_tests("status == 200\nstatus in 200-299\ntime < 500\nheader Content-Type contains json\n"
                        'body contains "Acme"\njson totalSize >= 2\njson records[0].Name == "Acme"\n'
                        "status == 404\nnonsense here", _resp())
    flags = [r.passed for r in results]
    assert flags == [True] * 7 + [False, False]


def test_timeout_validation():
    with pytest.raises(RequestError):
        prepare(RequestSpec(method="GET", url="https://example.com", timeout_s="9999"), {})
    with pytest.raises(RequestError):
        prepare(RequestSpec(method="GET", url="https://example.com", timeout_s="abc"), {})
    p = prepare(RequestSpec(method="GET", url="https://example.com", timeout_s="30", follow_redirects="no"), {})
    assert p.timeout == 30 and p.follow_redirects is False


def test_codec_roundtrip_and_scrubs_secret_pre_request():
    spec = RequestSpec(method="GET", url="https://example.com", tests="status == 200",
                       pre_request="api_secret = hunter2\nlimit = 5\nref = {{token_var}}", timeout_s="20")
    text = spec_codec.dumps(spec)
    assert "hunter2" not in text
    back = spec_codec.loads(text)
    assert back.tests == "status == 200" and back.timeout_s == "20" and "limit = 5" in back.pre_request


def test_request_tab_new_tabs_and_roundtrip(qapp):
    from ui.request_tab import RequestTab
    tab = RequestTab()
    names = [tab.config_tabs.tabText(i) for i in range(tab.config_tabs.count())]
    assert [n.split(" ")[0] for n in names][:7] == ["Params", "Authorization", "Headers", "Body", "Pre-request", "Tests", "Settings"]
    spec = tab.spec()
    spec.tests, spec.pre_request, spec.timeout_s, spec.follow_redirects = "status == 200", "a = 1", "15", "yes"
    tab.load_spec(spec)
    again = tab.spec()
    assert (again.tests, again.pre_request, again.timeout_s, again.follow_redirects) == ("status == 200", "a = 1", "15", "yes")


def test_response_tree_and_test_results(qapp):
    from ui.response_viewer import ResponseViewer
    v = ResponseViewer()
    v.show_response(_resp())
    v.view_mode.setCurrentText("Tree")
    assert v.body_stack.currentWidget() is v.tree_view
    root = v.tree_view.topLevelItem(0)
    records = next(root.child(i) for i in range(root.childCount()) if root.child(i).text(0) == "records")
    records.setExpanded(True)
    assert records.child(0).text(0) == "0"
    v.set_test_results(run_tests("status == 200\nstatus == 500", _resp()))
    assert v.tabs.tabText(3) == "Test Results (1/2)" and v.tests_table.rowCount() == 2


def test_body_format_and_validate(qapp):
    from ui.request_builder import BodyPanel
    b = BodyPanel()
    b.type_combo.setCurrentText("JSON")
    b.editor.setPlainText('{"a":1}')
    assert b.validation_label.text() == "Valid JSON"
    assert b.format_json() and b.editor.toPlainText() == '{\n  "a": 1\n}'
    b.editor.setPlainText("{bad")
    assert not b.format_json() and b.editor.toPlainText() == "{bad"
