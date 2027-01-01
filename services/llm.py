"""Minimal Anthropic Messages API client for the Chat tool (Qt-free, TLS verification on).

The API key is read from the OS keychain by the caller and passed in; it is never logged, stored in SQLite, or
included in error messages. Org access tokens are never part of anything sent here.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Callable

import httpx

from security.credential_store import CredentialStore

API_URL = "https://api.anthropic.com/v1/messages"
API_VERSION = "2023-06-01"
MODELS = ("claude-sonnet-5-6", "claude-opus-5-6", "claude-haiku-5-5")
DEFAULT_MODEL = MODELS[0]
MAX_TOKENS = 4096
TIMEOUT_S = 120.0

# The key lives in the keychain under a pseudo "org" id so the existing store is reused.
GLOBAL_ID = 0
API_KEY_KIND = "anthropic_api_key"


class LlmError(RuntimeError):
    """A message that is safe to show (never contains the API key)."""


def load_key(store: CredentialStore) -> str | None:
    return store.get(GLOBAL_ID, API_KEY_KIND) or None


def save_key(store: CredentialStore, key: str) -> None:
    key = key.strip()
    if not key.startswith("sk-ant-") or len(key) < 20 or any(c.isspace() for c in key):
        raise LlmError("That does not look like an Anthropic API key (it should start with sk-ant-).")
    store.set(GLOBAL_ID, API_KEY_KIND, key)


def delete_key(store: CredentialStore) -> None:
    store.delete(GLOBAL_ID, API_KEY_KIND)


@dataclass
class ToolUse:
    id: str
    name: str
    input: dict


@dataclass
class Reply:
    text: str = ""
    tool_uses: list[ToolUse] = field(default_factory=list)
    stop_reason: str = ""
    content: list[dict] = field(default_factory=list)  # raw blocks, to append to the history verbatim
    input_tokens: int = 0
    output_tokens: int = 0


def _scrub(message: str, key: str) -> str:
    return message.replace(key, "***") if key else message


def parse_reply(data: dict) -> Reply:
    blocks = data.get("content")
    if not isinstance(blocks, list):
        raise LlmError("Unexpected response from the model API.")
    reply = Reply(stop_reason=str(data.get("stop_reason") or ""))
    usage = data.get("usage") or {}
    reply.input_tokens = int(usage.get("input_tokens") or 0)
    reply.output_tokens = int(usage.get("output_tokens") or 0)
    kept: list[dict] = []
    for b in blocks:
        if not isinstance(b, dict):
            continue
        if b.get("type") == "text":
            reply.text += str(b.get("text", ""))
            kept.append({"type": "text", "text": str(b.get("text", ""))})
        elif b.get("type") == "tool_use":
            inp = b.get("input") if isinstance(b.get("input"), dict) else {}
            reply.tool_uses.append(ToolUse(str(b.get("id", "")), str(b.get("name", "")), inp))
            kept.append({"type": "tool_use", "id": str(b.get("id", "")), "name": str(b.get("name", "")), "input": inp})
    reply.content = kept
    return reply


def error_message(status: int, body: str) -> str:
    detail = ""
    try:
        err = json.loads(body).get("error", {})
        detail = str(err.get("message", ""))[:300]
    except (ValueError, AttributeError):
        pass
    if status == 401:
        return "The Anthropic API key was rejected. Check it in the Chat panel."
    if status == 403:
        return "The API key is not allowed to use this model or feature."
    if status == 404:
        return f"Model not found. Pick another model in the Chat panel. {detail}".strip()
    if status == 429:
        return "Rate limited by the model API. Wait a moment and try again."
    if status in (500, 502, 503, 529):
        return "The model API is busy or unavailable. Try again shortly."
    return f"Model API error ({status}). {detail}".strip()


def create_message(
    api_key: str,
    model: str,
    system: str,
    messages: list[dict],
    tools: list[dict],
    client_factory: Callable[[], httpx.Client] | None = None,
) -> Reply:
    """One blocking call (run it off the UI thread)."""
    body = {"model": model, "max_tokens": MAX_TOKENS, "system": system, "messages": messages}
    if tools:
        body["tools"] = tools
    headers = {"x-api-key": api_key, "anthropic-version": API_VERSION, "content-type": "application/json"}
    client = client_factory() if client_factory else httpx.Client(timeout=TIMEOUT_S)
    try:
        with client:
            resp = client.post(API_URL, headers=headers, content=json.dumps(body))
    except httpx.HTTPError as exc:
        raise LlmError(_scrub(f"Could not reach the model API ({exc.__class__.__name__}).", api_key)) from exc
    if resp.status_code != 200:
        raise LlmError(_scrub(error_message(resp.status_code, resp.text), api_key))
    try:
        return parse_reply(resp.json())
    except ValueError as exc:
        raise LlmError("The model API returned something that was not JSON.") from exc
