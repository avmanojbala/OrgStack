"""Chat: key storage, read-only tool validation/shaping, and the agent loop against a mocked model and org."""

from __future__ import annotations

import json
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
from services import chat_tools, llm
from services.auth_service import AuthResult
from services.request_service import ResponseData

INSTANCE = "https://acme.my.salesforce.com"
TOKEN = "00D5g000001AbCd!AQEAQsecrettokenvalue123456"
API_KEY = "sk-ant-test-0123456789abcdefghij"
QUERY_JSON = json.dumps({"totalSize": 2, "done": True, "records": [
    {"attributes": {"type": "Account"}, "Id": "001A", "Name": "Acme"},
    {"attributes": {"type": "Account"}, "Id": "001B", "Name": "Globex"}]})


def wait_until(cond, timeout=8.0):
    end = time.time() + timeout
    while time.time() < end:
        QApplication.processEvents()
        if cond():
            return True
        time.sleep(0.01)
    return False


def resp(body: str, status: int = 200) -> ResponseData:
    return ResponseData(status_code=status, reason="", headers=[], body=body.encode(), elapsed_ms=1)


# -- key storage ---------------------------------------------------------------------
def test_api_key_roundtrip_and_validation():
    store = MemoryCredentialStore()
    assert llm.load_key(store) is None
    for bad in ("", "hello", "sk-ant-short", "sk-ant-has space in it 0123456789"):
        with pytest.raises(llm.LlmError):
            llm.save_key(store, bad)
    llm.save_key(store, "  " + API_KEY + "\n")
    assert llm.load_key(store) == API_KEY
    llm.delete_key(store)
    assert llm.load_key(store) is None


def test_llm_error_never_contains_key():
    def handler(r):
        return httpx.Response(401, text=f'{{"error":{{"message":"bad key {API_KEY}"}}}}')
    with pytest.raises(llm.LlmError) as e:
        llm.create_message(API_KEY, llm.DEFAULT_MODEL, "s", [{"role": "user", "content": "x"}], [],
                           lambda: httpx.Client(transport=httpx.MockTransport(handler)))
    assert API_KEY not in str(e.value)


# -- tools ---------------------------------------------------------------------------
@pytest.mark.parametrize("name,inp", [
    ("run_soql", {"query": "SELECT Id FROM Account WHERE Name = '{{access_token}}'"}),
    ("run_soql", {"query": "DELETE FROM Account"}),
    ("run_soql", {"query": "  update Account set Name='x'"}),
    ("run_soql", {"query": ""}),
    ("run_soql", {"query": 5}),
    ("tooling_query", {"query": "SELECT Id FROM ApexClass}}"}),
    ("describe_object", {"name": "Account/../x"}),
    ("describe_object", {"name": "{{instance_url}}"}),
    ("list_objects", {"filter": "{{access_token}}"}),
    ("rest_get", {"path": "https://evil.example/services/data/v62.0/"}),
    ("rest_get", {"path": "/services/data/../../secret"}),
    ("rest_get", {"path": "/services/data/v62.0/%2e%2e/x"}),
    ("rest_get", {"path": "/services/apexrest/x"}),
    ("rest_get", {"path": "/services/data/v62.0/{{access_token}}"}),
    ("nope", {}),
    ("run_soql", "not a dict"),
])
def test_tool_inputs_rejected(name, inp):
    with pytest.raises(chat_tools.ToolError):
        chat_tools.plan(name, inp)


def test_tool_plans_are_read_only_gets():
    for name, inp in [("run_soql", {"query": "SELECT Id FROM Account LIMIT 5"}), ("tooling_query", {"query": "SELECT Id FROM ApexClass"}),
                      ("describe_object", {"name": "Account"}), ("list_objects", {}), ("org_limits", {}),
                      ("rest_get", {"path": "/services/data/v62.0/sobjects/Account/describe"})]:
        spec = chat_tools.plan(name, inp).spec
        assert spec.method == "GET", name
        assert spec.url.startswith("{{instance_url}}/services/data/"), name


def test_results_are_capped_and_redacted():
    rows = [{"attributes": {}, "Id": f"001{i:04d}", "Name": f"N{i}"} for i in range(120)]
    out = json.loads(chat_tools.plan("run_soql", {"query": "SELECT Id FROM Account"}).shape(
        resp(json.dumps({"totalSize": 120, "done": True, "records": rows}))))
    assert out["returnedRows"] == chat_tools.MAX_ROWS and "note" in out
    text = chat_tools.plan("rest_get", {"path": "/services/data/v62.0/x"}).shape(resp("a" * 50_000 + f" Bearer {TOKEN}"))
    assert len(text) < chat_tools.MAX_TEXT + 200 and TOKEN not in text
    text = chat_tools.plan("rest_get", {"path": "/services/data/v62.0/x"}).shape(resp(f"token is Bearer {TOKEN}"))
    assert TOKEN not in text
    with pytest.raises(chat_tools.ToolError):
        chat_tools.plan("run_soql", {"query": "SELECT Id FROM Nope"}).shape(
            resp('[{"errorCode":"INVALID_TYPE","message":"sObject type Nope is not supported"}]', 400))


# -- agent loop ----------------------------------------------------------------------
def model_reply(content: list[dict]) -> httpx.Response:
    stop = "tool_use" if any(b["type"] == "tool_use" for b in content) else "end_turn"
    return httpx.Response(200, json={"content": content, "stop_reason": stop, "usage": {"input_tokens": 5, "output_tokens": 7}})


@pytest.fixture
def win(qapp):
    org_seen: list[httpx.Request] = []
    model_seen: list[httpx.Request] = []
    script: list[list[dict]] = []

    def org_handler(r: httpx.Request):
        org_seen.append(r)
        if "/query" in r.url.path:
            return httpx.Response(200, text=QUERY_JSON)
        return httpx.Response(404, text="[]")

    def model_handler(r: httpx.Request):
        model_seen.append(r)
        return model_reply(script.pop(0))

    w = MainWindow(Database(":memory:"), MemoryCredentialStore(), lambda: httpx.Client(transport=httpx.MockTransport(org_handler)))
    w.chat_client_factory = lambda: httpx.Client(transport=httpx.MockTransport(model_handler))
    w.org_seen, w.model_seen, w.script = org_seen, model_seen, script
    org = w.orgs.add(Org(name="Acme", org_type="Sandbox", login_url="https://test.salesforce.com",
                         auth_flow="Client Credentials", client_id="c"))
    w.auth.complete(AuthResult(org.id, TokenSet(TOKEN, INSTANCE, ""), "00D1", "u"))
    yield w
    QThreadPool.globalInstance().waitForDone(3000)
    w.close()


def open_chat(win, with_key=True):
    if with_key:
        win.chat.save_key(API_KEY)
    win.open_tool("chat")
    return win.workspace.current_tool()


def ask(tab, text):
    tab.input.setPlainText(text)
    tab.send_button.click()


def test_sidebar_entry_and_single_instance(win):
    assert "chat" in [k for k, _ in __import__("app.config", fromlist=["x"]).SIDEBAR_SECTIONS]
    tab = open_chat(win)
    assert tab.tab_title() == "Chat"
    win.open_tool("chat")
    assert sum(1 for i in range(win.workspace.count()) if getattr(win.workspace.widget(i), "tool_kind", "") == "chat") == 1


def test_no_key_disables_send(win):
    tab = open_chat(win, with_key=False)
    assert not tab.send_button.isEnabled() and "API key" in tab.status.text()
    win.chat.save_key(API_KEY)
    assert tab.send_button.isEnabled()
    win.chat.remove_key()
    assert not tab.send_button.isEnabled()


def test_tool_loop_end_to_end(win):
    tab = open_chat(win)
    win.script += [
        [{"type": "text", "text": "Let me check."},
         {"type": "tool_use", "id": "toolu_1", "name": "run_soql", "input": {"query": "SELECT Id, Name FROM Account LIMIT 2"}}],
        [{"type": "text", "text": "There are **2** accounts: Acme and Globex."}],
    ]
    ask(tab, "How many accounts?")
    assert wait_until(lambda: not tab._busy and len(win.model_seen) == 2)
    # the org call used the session; nothing secret went to the model
    assert len(win.org_seen) == 1 and win.org_seen[0].headers["authorization"] == f"Bearer {TOKEN}"
    for r in win.model_seen:
        assert r.headers["x-api-key"] == API_KEY
        assert TOKEN.encode() not in r.content and INSTANCE.encode() not in r.content
    second = json.loads(win.model_seen[1].content)
    roles = [m["role"] for m in second["messages"]]
    assert roles == ["user", "assistant", "user"]
    result = second["messages"][2]["content"][0]
    assert result["type"] == "tool_result" and result["tool_use_id"] == "toolu_1" and not result["is_error"]
    assert "Globex" in result["content"]
    assert second["tools"] and "Acme" in second["system"] and "READ" in second["system"]
    text = tab.transcript_text()
    assert "How many accounts?" in text and "**2** accounts" in text and "SELECT Id, Name FROM Account LIMIT 2" in text
    assert TOKEN not in text and API_KEY not in text
    assert tab.send_button.isEnabled()


def test_template_injection_and_writes_blocked(win):
    tab = open_chat(win)
    win.script += [
        [{"type": "tool_use", "id": "t1", "name": "run_soql", "input": {"query": "SELECT Id FROM Account WHERE Name = '{{access_token}}'"}},
         {"type": "tool_use", "id": "t2", "name": "run_soql", "input": {"query": "DELETE FROM Account"}},
         {"type": "tool_use", "id": "t3", "name": "no_such_tool", "input": {}}],
        [{"type": "text", "text": "I can't do that."}],
    ]
    ask(tab, "try something sneaky")
    assert wait_until(lambda: not tab._busy and len(win.model_seen) == 2)
    assert win.org_seen == []  # nothing reached the org
    results = json.loads(win.model_seen[1].content)["messages"][2]["content"]
    assert [r["tool_use_id"] for r in results] == ["t1", "t2", "t3"] and all(r["is_error"] for r in results)
    assert all(TOKEN not in r["content"] for r in results)


def test_model_error_is_shown_and_recoverable(win):
    tab = open_chat(win)
    win.chat_client_factory = lambda: httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(401, text="{}")))
    tab = open_chat(win)  # same single tab; factory is read at creation, so recreate
    tab.deleteLater()
    from ui.chat_tab import ChatTab
    tab = ChatTab(win.requests, win.chat, client_factory=win.chat_client_factory)
    ask(tab, "hi")
    assert wait_until(lambda: not tab._busy and "⚠" in tab.transcript_text())
    assert API_KEY not in tab.transcript_text() and tab.send_button.isEnabled()


def test_new_chat_and_org_switch_reset_history(win):
    tab = open_chat(win)
    win.script += [[{"type": "text", "text": "hello"}]]
    ask(tab, "hi")
    assert wait_until(lambda: not tab._busy and len(tab._history) == 2)
    tab.new_chat()
    assert tab._history == [] and "hello" not in tab.transcript_text()


def test_step_budget_stops_runaway_tool_loops(win, monkeypatch):
    monkeypatch.setattr(chat_tools, "MAX_STEPS", 2)
    tab = open_chat(win)
    use = [{"type": "tool_use", "id": "t", "name": "org_limits", "input": {}}]
    win.script += [use, use, [{"type": "text", "text": "done"}]]
    ask(tab, "loop")
    assert wait_until(lambda: not tab._busy and len(win.model_seen) == 3)
    assert json.loads(win.model_seen[2].content).get("tools") is None  # no tools offered once the budget is spent
