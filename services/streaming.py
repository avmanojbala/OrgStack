"""Minimal CometD (Bayeux long-polling) client for Salesforce Platform Events / Change Data Capture.

No Qt here. ``EventStream.run`` blocks (call it from a worker thread) and reports through callbacks;
``stop()`` is thread-safe. The access token is only ever sent to the org's own https instance
(checked in ``__init__``) and is never logged.
"""

from __future__ import annotations

import json
import logging
import re
import threading
from collections.abc import Callable
from urllib.parse import urlparse

import httpx

log = logging.getLogger(__name__)

CHANNEL_RE = re.compile(r"/(?:event|data)/[A-Za-z][A-Za-z0-9_]*")
REPLAY_NEW, REPLAY_ALL = -1, -2
MAX_RECONNECTS = 5


class StreamError(Exception):
    """User-facing streaming problem."""


def validate_channel(channel: str) -> str:
    channel = channel.strip()
    if not channel.startswith("/"):
        channel = "/event/" + channel
    if not CHANNEL_RE.fullmatch(channel):
        raise ValueError("Use a channel like /event/My_Event__e, /data/AccountChangeEvent or /data/ChangeEvents.")
    return channel


def default_stream_client() -> httpx.Client:
    # Long-poll responses can take ~110 s; TLS verification stays on.
    return httpx.Client(timeout=httpx.Timeout(15.0, read=130.0), follow_redirects=False)


class EventStream:
    def __init__(self, instance_url: str, api_version: str, access_token: str,
                 client_factory: Callable[[], httpx.Client] | None = None) -> None:
        p = urlparse(instance_url)
        if p.scheme != "https" or not p.hostname:
            raise StreamError("Streaming needs the org's https instance URL.")
        if not re.fullmatch(r"v\d+\.\d+", api_version or ""):
            raise StreamError("Invalid API version.")
        self._url = f"https://{p.netloc}/cometd/{api_version[1:]}"
        self._token = access_token
        self._factory = client_factory or default_stream_client
        self._stop = threading.Event()
        self._client: httpx.Client | None = None

    def stop(self) -> None:
        self._stop.set()
        client = self._client
        if client is not None:
            try:
                client.close()  # aborts an in-flight long poll
            except Exception:  # noqa: BLE001
                pass

    # -- protocol ------------------------------------------------------------------------
    def _post(self, messages: list[dict]) -> list[dict]:
        assert self._client is not None
        resp = self._client.post(
            self._url, content=json.dumps(messages),
            headers={"Authorization": f"Bearer {self._token}", "Content-Type": "application/json"},
        )
        if resp.status_code == 401:
            raise StreamError("Session expired (401). Reconnect the org and start again.")
        if resp.status_code != 200:
            raise StreamError(f"Streaming endpoint returned HTTP {resp.status_code}.")
        try:
            data = resp.json()
        except ValueError as exc:
            raise StreamError("Unexpected streaming response.") from exc
        return [m for m in data if isinstance(m, dict)] if isinstance(data, list) else []

    @staticmethod
    def _failure(msgs: list[dict], channel: str) -> str | None:
        for m in msgs:
            if m.get("channel") == channel and m.get("successful") is False:
                err = str(m.get("error") or "request failed")
                return err[:200]
        return None

    def run(self, channel: str, replay: int, on_event: Callable[[dict], None],
            on_status: Callable[[str], None]) -> None:
        channel = validate_channel(channel)
        if replay < -2:
            raise StreamError("Invalid replay id.")
        self._client = self._factory()
        client_id = ""
        try:
            on_status("Connecting…")
            msgs = self._post([{"channel": "/meta/handshake", "version": "1.0", "minimumVersion": "1.0",
                                "supportedConnectionTypes": ["long-polling"]}])
            err = self._failure(msgs, "/meta/handshake")
            client_id = next((str(m.get("clientId")) for m in msgs if m.get("channel") == "/meta/handshake"
                              and m.get("clientId")), "")
            if err or not client_id:
                raise StreamError(f"Handshake failed: {err or 'no client id'}")
            msgs = self._post([{"channel": "/meta/subscribe", "clientId": client_id, "subscription": channel,
                                "ext": {"replay": {channel: replay}}}])
            err = self._failure(msgs, "/meta/subscribe")
            if err:
                raise StreamError(f"Subscribe failed: {err}")
            on_status(f"Subscribed to {channel}")
            failures = 0
            while not self._stop.is_set():
                try:
                    msgs = self._post([{"channel": "/meta/connect", "clientId": client_id,
                                        "connectionType": "long-polling"}])
                    failures = 0
                except httpx.TimeoutException:
                    continue  # idle long poll; poll again
                except RuntimeError:  # client closed by stop()
                    if self._stop.is_set():
                        break
                    raise
                except httpx.HTTPError as exc:
                    if self._stop.is_set():
                        break
                    failures += 1
                    if failures > MAX_RECONNECTS:
                        raise StreamError("Connection lost.") from exc
                    on_status(f"Connection problem, retrying ({failures}/{MAX_RECONNECTS})…")
                    self._stop.wait(min(2 ** failures, 15))
                    continue
                for m in msgs:
                    ch = m.get("channel", "")
                    if ch == "/meta/connect" and m.get("successful") is False:
                        raise StreamError(f"Stream ended: {str(m.get('error') or 'connection rejected')[:200]}")
                    if not ch.startswith("/meta/"):
                        on_event(m)
        except httpx.HTTPError as exc:
            if not self._stop.is_set():
                raise StreamError(f"Streaming request failed ({exc.__class__.__name__}).") from exc
        finally:
            try:
                if client_id and not self._stop.is_set():
                    self._post([{"channel": "/meta/disconnect", "clientId": client_id}])
            except Exception:  # noqa: BLE001
                pass
            try:
                self._client.close()
            except Exception:  # noqa: BLE001
                pass
            on_status("Stopped")
