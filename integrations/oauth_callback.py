"""Loopback HTTP listener that receives the OAuth redirect for the PKCE flow."""

from __future__ import annotations

import hmac
import threading
import time
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlparse

from integrations.oauth import AuthError

_LOOPBACK = {"localhost", "127.0.0.1"}
_PAGE = (
    "<html><body style='font-family:sans-serif;background:#1e1f22;color:#dfe1e5;"
    "text-align:center;padding-top:80px'><h2>{title}</h2><p>{body}</p></body></html>"
)


class _LoopbackServer(HTTPServer):
    """HTTPServer without the reverse-DNS lookup in server_bind (can stall ~30s on macOS)."""

    def server_bind(self) -> None:
        self.socket.bind(self.server_address)
        self.server_address = self.socket.getsockname()
        self.server_name, self.server_port = self.server_address[0], self.server_address[1]


def validate_redirect_uri(redirect_uri: str) -> tuple[str, int, str]:
    p = urlparse(redirect_uri)
    if p.scheme != "http" or p.hostname not in _LOOPBACK or not p.port:
        raise AuthError("Callback URL must be http://localhost:<port>/<path> (or 127.0.0.1) for PKCE.")
    return "127.0.0.1", p.port, p.path or "/"


def wait_for_code(
    redirect_uri: str,
    expected_state: str,
    on_listening: Callable[[], None],
    timeout_s: float = 180,
    cancel: threading.Event | None = None,
) -> str:
    """Bind the loopback port, call ``on_listening`` (opens the browser), return the auth code."""
    host, port, path = validate_redirect_uri(redirect_uri)
    result: dict[str, str] = {}

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            url = urlparse(self.path)
            if url.path != path:
                self._reply(404, "Not found", "")
                return
            q = {k: v[0] for k, v in parse_qs(url.query).items()}
            if "error" in q:
                result["error"] = f"{q['error']}: {q.get('error_description', '')}"
                self._reply(400, "Authentication failed", "You can close this tab.")
            elif not hmac.compare_digest(q.get("state", ""), expected_state):
                result["error"] = "State mismatch – possible forged callback; request ignored."
                self._reply(400, "Invalid request", "State did not match.")
            elif "code" not in q:
                self._reply(400, "Invalid request", "No authorization code.")
            else:
                result["code"] = q["code"]
                self._reply(200, "Connected", "You can close this tab and return to OrgStack.")

        def _reply(self, status: int, title: str, body: str) -> None:
            data = _PAGE.format(title=title, body=body).encode()
            self.send_response(status)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *_: object) -> None:  # never log URLs (they carry the code)
            pass

    try:
        server = _LoopbackServer((host, port), Handler)
    except OSError as exc:
        raise AuthError(f"Cannot listen on {host}:{port} ({exc.strerror}). Is another app using it?") from exc
    server.timeout = 0.25
    try:
        on_listening()
        deadline = time.monotonic() + timeout_s
        while "code" not in result:
            if cancel is not None and cancel.is_set():
                raise AuthError("Cancelled.")
            if time.monotonic() > deadline:
                raise AuthError("Timed out waiting for the browser login.")
            server.handle_request()
            if "error" in result and "code" not in result:
                if result["error"].startswith("State mismatch"):
                    result.pop("error")  # ignore forged hits, keep waiting
                    continue
                raise AuthError(result["error"])
        return result["code"]
    finally:
        server.server_close()
