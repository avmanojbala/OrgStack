"""Build and execute HTTP requests (no Qt; safe to call from a worker thread).

Security rules enforced here:
* TLS verification is never disabled (httpx default).
* The Salesforce session token is attached only over https to the org's own
  instance/login host, never to an arbitrary URL typed or imported by the user.
* Auth headers are hidden from ``repr`` and from logs; only method/host/status are logged.
"""

from __future__ import annotations

import json
import logging
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from urllib.parse import urlparse

import httpx

from services.variables import resolve

log = logging.getLogger(__name__)

MAX_RESPONSE_BYTES = 25 * 1024 * 1024
REQUEST_TIMEOUT_S = 60

NO_AUTH, BEARER, SF_SESSION = "No Auth", "Bearer Token", "Salesforce Org Session"
RAW_BODY = "Raw"
_SECRET_HEADERS = {"authorization", "cookie", "x-sfdc-session", "proxy-authorization"}
_SF_SUFFIXES = (".salesforce.com", ".force.com", ".salesforce-setup.com", ".my.salesforce.mil")


class RequestError(Exception):
    """User-facing problem preparing or sending a request."""


@dataclass
class RequestSpec:
    method: str = "GET"
    url: str = ""
    params: list[tuple[bool, str, str]] = field(default_factory=list)
    headers: list[tuple[bool, str, str]] = field(default_factory=list)
    auth_type: str = NO_AUTH
    bearer_token: str = ""
    body_type: str = "none"
    body_text: str = ""
    form: list[tuple[bool, str, str]] = field(default_factory=list)
    pre_request: str = ""   # declarative ``name = value`` lines (never executed as code)
    tests: str = ""         # declarative assertions run against the response
    timeout_s: str = ""     # "" = app default, else seconds (1-300)
    follow_redirects: str = ""  # "" = default (follow), "yes" / "no"


@dataclass
class PreparedRequest:
    method: str
    url: str
    headers: dict[str, str]
    params: list[tuple[str, str]]
    content: bytes | None = None
    data: dict[str, str] | None = None
    files: dict[str, tuple[None, str]] | None = None
    timeout: float | None = None
    follow_redirects: bool | None = None

    def __repr__(self) -> str:
        return f"PreparedRequest({self.method} {urlparse(self.url).netloc}{urlparse(self.url).path})"


@dataclass
class ResponseData:
    status_code: int
    reason: str
    headers: list[tuple[str, str]]
    body: bytes
    elapsed_ms: float
    http_version: str = ""

    @property
    def size(self) -> int:
        return len(self.body)

    def text(self) -> str:
        return self.body.decode(_charset(self.headers), errors="replace")


def _charset(headers: list[tuple[str, str]]) -> str:
    for k, v in headers:
        if k.lower() == "content-type" and "charset=" in v.lower():
            return v.lower().split("charset=")[1].split(";")[0].strip() or "utf-8"
    return "utf-8"


def _host_allowed(url: str, trusted_urls: list[str]) -> bool:
    p = urlparse(url)
    if p.scheme != "https" or not p.hostname:
        return False
    trusted = {urlparse(u).hostname for u in trusted_urls if u}
    return p.hostname in trusted


def prepare(spec: RequestSpec, variables: Mapping[str, str], trusted_urls: list[str] | None = None) -> PreparedRequest:
    """Resolve variables and assemble the request. Raises ``RequestError`` on any problem."""
    missing: set[str] = set()
    if spec.pre_request.strip():
        from services.assertions import parse_pre_request

        local = {k: resolve(v, variables, set()) for k, v in parse_pre_request(spec.pre_request).items()}
        variables = {**variables, **local}  # request-scoped; never persisted, built-ins stay protected
    r = lambda s: resolve(s, variables, missing)  # noqa: E731

    url = r(spec.url.strip())
    params = [(r(k), r(v)) for en, k, v in spec.params if en and k]
    headers = {r(k): r(v) for en, k, v in spec.headers if en and k}
    body_text = r(spec.body_text) if spec.body_type in ("JSON", "Raw", "XML") else ""
    form = [(r(k), r(v)) for en, k, v in spec.form if en and k]
    token = r(spec.bearer_token.strip()) if spec.auth_type == BEARER else ""

    if missing:
        names = ", ".join(sorted("{{" + m + "}}" for m in missing))
        hint = " Connect to an org first." if missing & {"access_token", "instance_url"} else ""
        raise RequestError(f"Undefined variable(s): {names}.{hint}")
    if not url:
        raise RequestError("Enter a URL first.")
    if "://" not in url:
        raise RequestError("URL must start with https:// (or use {{instance_url}}/…).")
    if urlparse(url).scheme not in ("http", "https") or not urlparse(url).hostname:
        raise RequestError("URL must be a valid http(s) URL.")

    lower = {k.lower() for k in headers}
    if spec.auth_type == SF_SESSION:
        access = variables.get("access_token", "")
        if not access:
            raise RequestError("No active session. Connect to the selected org first.")
        if not _host_allowed(url, trusted_urls or []):
            raise RequestError(
                "Refusing to send the org session token to a host that is not the org's own https "
                "instance URL. Use {{instance_url}} or switch Authorization to Bearer/No Auth."
            )
        if "authorization" not in lower:
            headers["Authorization"] = f"Bearer {access}"
    elif spec.auth_type == BEARER:
        if not token:
            raise RequestError("Bearer token is empty.")
        if "authorization" not in lower:
            headers["Authorization"] = f"Bearer {token}"
    if "accept" not in lower:
        headers["Accept"] = "application/json, */*;q=0.5"

    prepared = PreparedRequest(spec.method.upper(), url, headers, params)
    try:
        t = float(spec.timeout_s) if spec.timeout_s.strip() else None
    except ValueError:
        raise RequestError("Timeout must be a number of seconds.") from None
    if t is not None:
        if not 1 <= t <= 300:
            raise RequestError("Timeout must be between 1 and 300 seconds.")
        prepared.timeout = t
    if spec.follow_redirects in ("yes", "no"):
        prepared.follow_redirects = spec.follow_redirects == "yes"
    if spec.body_type in ("JSON", "Raw", "XML") and body_text:
        if spec.body_type == "JSON":
            try:
                json.loads(body_text)
            except ValueError as exc:
                raise RequestError(f"Body is not valid JSON: {exc}") from exc
        ctype = {"JSON": "application/json", "XML": "application/xml", "Raw": "text/plain"}[spec.body_type]
        if "content-type" not in lower:
            headers["Content-Type"] = ctype
        prepared.content = body_text.encode("utf-8")
    elif spec.body_type == "Form URL Encoded":
        prepared.data = dict(form)
    elif spec.body_type == "Multipart Form":
        prepared.files = {k: (None, v) for k, v in form}
    return prepared


def _overrides(req: PreparedRequest) -> dict:
    extra: dict = {}
    if req.timeout is not None:
        extra["timeout"] = req.timeout
    if req.follow_redirects is not None:
        extra["follow_redirects"] = req.follow_redirects
    return extra


def default_client() -> httpx.Client:
    # verify defaults to True and must stay that way. httpx drops Authorization on cross-origin redirects.
    return httpx.Client(timeout=REQUEST_TIMEOUT_S, follow_redirects=True, max_redirects=5)


def execute(
    req: PreparedRequest,
    client_factory: Callable[[], httpx.Client] = default_client,
    cancel: threading.Event | None = None,
) -> ResponseData:
    """Send the request; raises ``RequestError`` with a redacted, readable message."""
    start = time.perf_counter()
    chunks: list[bytes] = []
    total = 0
    parsed = urlparse(req.url)
    try:
        with client_factory() as client:
            with client.stream(
                req.method, req.url, headers=req.headers, params=req.params or None,
                content=req.content, data=req.data, files=req.files, **_overrides(req),
            ) as resp:
                for chunk in resp.iter_bytes():
                    if cancel is not None and cancel.is_set():
                        raise RequestError("Cancelled.")
                    total += len(chunk)
                    if total > MAX_RESPONSE_BYTES:
                        raise RequestError(f"Response larger than {MAX_RESPONSE_BYTES // (1024 * 1024)} MB; aborted.")
                    chunks.append(chunk)
                headers = [(k, v) for k, v in resp.headers.multi_items()]
                status, reason, version = resp.status_code, resp.reason_phrase, resp.http_version
    except RequestError:
        raise
    except httpx.TimeoutException as exc:
        raise RequestError(f"Request timed out after {REQUEST_TIMEOUT_S}s ({exc.__class__.__name__}).") from exc
    except httpx.ConnectError as exc:
        text = str(exc)
        if "CERTIFICATE" in text.upper():
            raise RequestError("TLS certificate verification failed. The connection was not made.") from exc
        raise RequestError(f"Could not connect to {parsed.hostname}.") from exc
    except (httpx.InvalidURL, httpx.UnsupportedProtocol) as exc:
        raise RequestError("Invalid URL.") from exc
    except httpx.HTTPError as exc:
        raise RequestError(f"Request failed: {exc.__class__.__name__}.") from exc
    elapsed = (time.perf_counter() - start) * 1000
    log.info("%s %s%s -> %s (%.0f ms)", req.method, parsed.netloc, parsed.path, status, elapsed)
    return ResponseData(status, reason, headers, b"".join(chunks), elapsed, version)


def is_secret_header(name: str) -> bool:
    return name.lower() in _SECRET_HEADERS
