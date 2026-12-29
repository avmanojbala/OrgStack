"""Console panel tests: masking, entry lifecycle, panel behaviour, and end-to-end capture."""

from __future__ import annotations

import time

import httpx
import pytest
from PySide6.QtCore import QThreadPool
from PySide6.QtWidgets import QApplication

from app.main_window import MainWindow
from database.db import Database
from database.models import Org
from integrations.oauth import TokenSet
from security.credential_store import MemoryCredentialStore
from services import console_log as cl
from services.auth_service import AuthResult
from services.request_service import PreparedRequest, ResponseData
from ui.console_panel import ConsoleLog, ConsolePanel

INSTANCE = "https://acme.my.salesforce.com"
TOKEN = "00D5g000001AbCd!AQEAQsecrettokenvalue123456"


def _req(**kw):
    base = dict(method="POST", url=f"{INSTANCE}/services/data/v62.0/sobjects/Account",
                headers={"Authorization": f"Bearer {TOKEN}", "Content-Type": "application/json"},
                params=[], content=b'{"Name": "Acme"}')
    base.update(kw)
    return PreparedRequest(**base)


def _resp(body=b'{"id":"001"}', headers=None):
    return ResponseData(status_code=201, reason="Created",
                        headers=headers or [("Content-Type", "application/json"), ("Set-Cookie", "sid=abc123")],
                        body=body, elapsed_ms=42)


def test_secret_headers_masked_and_body_pretty():
    e = cl.request_entry(_req(), "Acme")
    cl.finish_ok(e, _resp())
    flat = str(e.request_headers) + str(e.response_headers)
    assert TOKEN not in flat and "abc123" not in flat
    assert dict(e.request_headers)["Authorization"] == "***"
    assert dict(e.request_headers)["Content-Type"] == "application/json"
    assert '"Name": "Acme"' in e.request_body and "\n" in e.response_body
    assert e.status == 201 and not e.pending and e.elapsed_ms == 42


def test_token_in_body_and_url_redacted_and_truncated():
    e = cl.request_entry(_req(url=f"{INSTANCE}/x?access_token={TOKEN}", content=f"token={TOKEN}".encode()), "Acme")
    assert TOKEN not in e.url and TOKEN not in e.request_body
    cl.finish_ok(e, _resp(body=b"x" * (cl.MAX_BODY_CHARS + 500)))
    assert len(e.response_body) < cl.MAX_BODY_CHARS + 200


def test_finish_error():
    e = cl.request_entry(_req(), "Acme")
    cl.finish_error(e, f"boom {TOKEN}")
    assert not e.pending and e.error and TOKEN not in e.error


def test_log_cap_clear_and_panel(qapp):
    log = ConsoleLog()
    panel = ConsolePanel(log)
    assert not panel.is_expanded() and not panel.clear_button.isEnabled()
    for i in range(cl.MAX_ENTRIES + 5):
        log.succeed(log.start(_req(), "Acme"), _resp())
    assert len(log.entries) == cl.MAX_ENTRIES
    panel.set_expanded(True)
    assert panel.tree.topLevelItemCount() == cl.MAX_ENTRIES
    assert panel.clear_button.isEnabled()
    panel.clear_button.click()
    assert log.entries == [] and panel.tree.topLevelItemCount() == 0
    assert not panel.clear_button.isEnabled()


def wait_until(cond, timeout=5.0):
    end = time.time() + timeout
    while time.time() < end:
        QApplication.processEvents()
        if cond():
            return True
        time.sleep(0.01)
    return False


@pytest.fixture
def win(qapp):
    def handler(r: httpx.Request):
        return httpx.Response(200, json={"totalSize": 1, "done": True, "records": [{"Id": "1", "Name": "A"}]})

    w = MainWindow(Database(":memory:"), MemoryCredentialStore(),
                   lambda: httpx.Client(transport=httpx.MockTransport(handler)))
    org = w.orgs.add(Org(name="Acme", org_type="Production", login_url="https://login.salesforce.com",
                         auth_flow="Client Credentials", client_id="c"))
    w.auth.complete(AuthResult(org.id, TokenSet(TOKEN, INSTANCE, ""), "00D1", "u"))
    yield w
    QThreadPool.globalInstance().waitForDone(3000)
    w.close()


def test_console_captures_tool_request_masked(win):
    assert not win.console.is_expanded()
    win.tools_panel.buttons["soql"].click()
    tab = win.workspace.current_tool()
    tab.editor.setPlainText("SELECT Id, Name FROM Account")
    win._send_current()
    assert wait_until(lambda: win.console_log.entries and not win.console_log.entries[0].pending)
    e = win.console_log.entries[0]
    assert e.status == 200 and "query" in e.url
    assert dict(e.request_headers).get("Authorization") == "***"
    assert TOKEN not in repr(e.__dict__)
    win.console.set_expanded(True)
    assert win.console.tree.topLevelItemCount() == 1
    win.console.clear_button.click()
    assert win.console_log.entries == []
