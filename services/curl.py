"""Build a copy-pasteable cURL command from a request spec.

Secrets never leave the app this way: bearer tokens, the org session token and any
Authorization/Cookie style header value are replaced with placeholders, and ``{{variables}}``
are left unresolved so no environment value is expanded into the clipboard.
"""

from __future__ import annotations

import shlex
from urllib.parse import urlencode

from services.request_service import BEARER, SF_SESSION, RequestSpec

_SECRET_HEADERS = {"authorization", "cookie", "x-sfdc-session", "proxy-authorization"}
TOKEN_PLACEHOLDER = "<ACCESS_TOKEN>"


def to_curl(spec: RequestSpec) -> str:
    url = spec.url.strip() or "<URL>"
    params = [(k, v) for en, k, v in spec.params if en and k]
    if params:
        url += ("&" if "?" in url else "?") + urlencode(params, safe="{}")
    parts = ["curl", "-X", spec.method.upper(), shlex.quote(url)]

    names = set()
    for en, k, v in spec.headers:
        if not (en and k):
            continue
        names.add(k.lower())
        value = TOKEN_PLACEHOLDER if k.lower() in _SECRET_HEADERS else v
        parts += ["-H", shlex.quote(f"{k}: {value}")]
    if "authorization" not in names and spec.auth_type in (BEARER, SF_SESSION):
        parts += ["-H", shlex.quote(f"Authorization: Bearer {TOKEN_PLACEHOLDER}")]

    if spec.body_type in ("JSON", "Raw", "XML") and spec.body_text:
        ctype = {"JSON": "application/json", "XML": "application/xml", "Raw": "text/plain"}[spec.body_type]
        if "content-type" not in names:
            parts += ["-H", shlex.quote(f"Content-Type: {ctype}")]
        parts += ["--data-raw", shlex.quote(spec.body_text)]
    elif spec.body_type == "Form URL Encoded":
        for en, k, v in spec.form:
            if en and k:
                parts += ["--data-urlencode", shlex.quote(f"{k}={v}")]
    elif spec.body_type == "Multipart Form":
        for en, k, v in spec.form:
            if en and k:
                parts += ["-F", shlex.quote(f"{k}={v}")]
    return " ".join(parts)
