"""In-memory log of requests and responses for the Console panel (no Qt).

Nothing here is written to disk. Secrets are masked before an entry is stored:
sensitive header values are replaced, and bodies/URLs go through the log redactor.
"""

from __future__ import annotations

import itertools
import json
import re
from dataclasses import dataclass, field
from datetime import datetime
from urllib.parse import urlparse

from security.redact import MASK, redact
from services.request_service import PreparedRequest, ResponseData, is_secret_header

MAX_ENTRIES = 200
MAX_BODY_CHARS = 100_000
_ids = itertools.count(1)


@dataclass
class ConsoleEntry:
    id: int
    time: str
    method: str
    url: str
    org: str = ""
    request_headers: list[tuple[str, str]] = field(default_factory=list)
    request_body: str = ""
    status: int | None = None
    reason: str = ""
    elapsed_ms: float = 0.0
    size: int = 0
    response_headers: list[tuple[str, str]] = field(default_factory=list)
    response_body: str = ""
    error: str = ""
    pending: bool = True

    @property
    def path(self) -> str:
        p = urlparse(self.url)
        return f"{p.netloc}{p.path}"


def mask_headers(headers) -> list[tuple[str, str]]:
    items = headers.items() if hasattr(headers, "items") else headers
    return [(k, MASK if is_secret_header(k) or k.lower() == "set-cookie" else redact(v)) for k, v in items]


_ZIP = re.compile(r"<ZipFile>[^<]*</ZipFile>")


def _body_text(raw: str) -> str:
    text = redact(raw)
    if len(text) > MAX_BODY_CHARS:
        text = text[:MAX_BODY_CHARS] + f"\n… truncated ({len(raw):,} characters in total)"
    return text


def pretty(text: str) -> str:
    """Indent JSON for reading; anything else is returned unchanged."""
    s = text.strip()
    if s[:1] in "{[":
        try:
            return json.dumps(json.loads(s), indent=2, ensure_ascii=False)
        except ValueError:
            pass
    return text


def request_entry(req: PreparedRequest, org: str = "") -> ConsoleEntry:
    parts: list[str] = []
    if req.content:
        parts.append(_ZIP.sub("<ZipFile>[deployment package omitted]</ZipFile>", req.content.decode("utf-8", errors="replace")))
    if req.data:
        parts.append("\n".join(f"{k}={v}" for k, v in req.data.items()))
    if req.files:
        parts.append("\n".join(f"{k}={v[1]}" for k, v in req.files.items()))
    url = req.url
    if req.params:
        url += ("&" if "?" in url else "?") + "&".join(f"{k}={v}" for k, v in req.params)
    return ConsoleEntry(
        id=next(_ids), time=datetime.now().strftime("%H:%M:%S"), method=req.method, url=redact(url), org=org,
        request_headers=mask_headers(req.headers), request_body=_body_text(pretty("\n".join(parts))),
    )


def finish_ok(entry: ConsoleEntry, resp: ResponseData) -> None:
    entry.pending = False
    entry.status, entry.reason = resp.status_code, resp.reason
    entry.elapsed_ms, entry.size = resp.elapsed_ms, resp.size
    entry.response_headers = mask_headers(resp.headers)
    entry.response_body = _body_text(pretty(resp.text()))


def finish_error(entry: ConsoleEntry, message: str) -> None:
    entry.pending = False
    entry.error = redact(message)
