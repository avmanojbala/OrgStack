"""Phase 5 tests: response formatting helpers and the response viewer widget."""

from __future__ import annotations

import json

import pytest

from services import response_format as rf
from services.request_service import ResponseData
from ui.response_viewer import ResponseViewer


def make(body: bytes, ctype: str | None = None, headers=None, status=200) -> ResponseData:
    h = list(headers or [])
    if ctype:
        h.append(("Content-Type", ctype))
    return ResponseData(status_code=status, reason="OK", headers=h, body=body, elapsed_ms=12.0, http_version="HTTP/1.1")


# -- format helpers ---------------------------------------------------------------
def test_detect_kind():
    assert rf.detect_kind(make(b'{"a":1}', "application/json; charset=utf-8")) == rf.JSON
    assert rf.detect_kind(make(b'{"a":1}', "text/plain")) in (rf.TEXT, rf.JSON)
    assert rf.detect_kind(make(b"<a/>", "application/xml")) == rf.XML
    assert rf.detect_kind(make(b"<html></html>", "text/html")) == rf.HTML
    assert rf.detect_kind(make(b"\x89PNG\r\n", "image/png")) == rf.IMAGE
    assert rf.detect_kind(make(b"\x00\x01\x02", "application/octet-stream")) == rf.BINARY
    assert rf.detect_kind(make(b'[1,2]')) == rf.JSON  # sniffed


def test_pretty_json_xml_and_fallbacks():
    out = rf.pretty('{"a":{"b":1}}', rf.JSON)
    assert out.count("\n") > 2 and json.loads(out) == {"a": {"b": 1}}
    assert "\n" in rf.pretty("<a><b>1</b></a>", rf.XML)
    assert rf.pretty("{not json", rf.JSON) == "{not json"
    big = "x" * (rf.PRETTY_LIMIT + 1)
    assert rf.pretty(big, rf.JSON) == big


def test_suggested_filename():
    r = make(b"x", "text/plain", [("Content-Disposition", 'attachment; filename="report.csv"')])
    assert rf.suggested_filename(r) == "report.csv"
    assert rf.suggested_filename(make(b"{}", "application/json")) == "response.json"
    evil = make(b"x", "text/plain", [("Content-Disposition", 'attachment; filename="../../etc/x"')])
    assert "/" not in rf.suggested_filename(evil)


def test_cookies_and_header_masking():
    r = make(b"", None, [("Set-Cookie", "sid=SECRET123; Path=/; HttpOnly; Secure")])
    rows = rf.parse_cookies(r)
    assert rows[0].name == "sid" and rows[0].value == "***" and "SECRET123" not in rows[0].attributes
    assert rf.parse_cookies(r, mask_values=False)[0].value == "SECRET123"
    assert rf.masked_header_value("Authorization", "Bearer abc") == "***"
    assert "SECRET123" not in rf.masked_header_value("Set-Cookie", "sid=SECRET123; Path=/")
    assert rf.masked_header_value("Content-Type", "text/plain") == "text/plain"


# -- viewer widget ------------------------------------------------------------------
@pytest.fixture
def viewer(qapp):
    v = ResponseViewer()
    yield v
    v.deleteLater()


def test_json_pretty_and_raw(viewer):
    viewer.show_response(make(b'{"a":1,"b":[1,2]}', "application/json"))
    assert "\n" in viewer.body_view.toPlainText()
    assert viewer.status_value.text().startswith("200")
    viewer.view_mode.setCurrentText("Raw")
    assert viewer.body_view.toPlainText() == '{"a":1,"b":[1,2]}'


def test_binary_shows_notice_not_garbage(viewer):
    viewer.show_response(make(b"\x00\xff\x00\xfe", "application/octet-stream"))
    assert viewer.body_stack.currentWidget() is viewer.notice
    assert "Binary" in viewer.notice.text()
    assert viewer.body_view.toPlainText() == ""


def test_html_preview_does_not_load_resources(viewer):
    viewer.show_response(make(b"<html><body><h1>Hi</h1><img src='http://evil.test/x.png'></body></html>", "text/html"))
    viewer.view_mode.setCurrentText("Preview")
    assert viewer.body_stack.currentWidget() is viewer.html_view
    assert viewer.html_view.loadResource(2, __import__("PySide6.QtCore", fromlist=["QUrl"]).QUrl("http://evil.test/x.png")) is None
    assert not viewer.html_view.openLinks()


def test_find_counts_matches(viewer):
    viewer.show_response(make(b"alpha beta alpha Alpha", "text/plain"))
    viewer.find_input.setText("alpha")
    assert viewer.find_label.text().startswith("3")
    viewer.find_input.setText("zzz")
    assert viewer.find_label.text() == "no matches"


def test_headers_masked_and_cookies_listed(viewer):
    viewer.show_response(make(b"ok", "text/plain", [("Set-Cookie", "sid=SECRET123; Path=/"), ("X-Test", "1")]))
    cells = [viewer.headers_table.item(r, 2).text() for r in range(viewer.headers_table.rowCount())]
    assert viewer.headers_table.rowCount() == 3
    assert not any("SECRET123" in c for c in cells)
    assert viewer.cookies_table.rowCount() == 1
    assert viewer.cookies_table.item(0, 2).text() == "***"


def test_save_writes_exact_bytes(viewer, tmp_path):
    body = b'{"a":1}'
    viewer.show_response(make(body, "application/json"))
    out = tmp_path / "out.json"
    viewer.write_body(out)
    assert out.read_bytes() == body  # raw bytes, not pretty-printed


def test_large_body_skips_highlight(viewer):
    text = '{"k":"' + "x" * (rf.HIGHLIGHT_LIMIT + 10) + '"}'
    viewer.show_response(make(text.encode(), "application/json"))
    assert viewer.highlighter._rules == []


def test_error_resets_status(viewer):
    viewer.show_response(make(b"x", "text/plain"))
    viewer.show_error("boom")
    assert viewer.placeholder.text() == "boom" and viewer.status_value.text() == "—"
