"""Serialise request specs for storage (collections, history) with secrets scrubbed.

Rule: a literal secret never reaches SQLite. Values that are only ``{{variable}}``
references are kept (they hold no secret); everything else in a secret-looking
header, query/form parameter, URL query value, JSON body key or bearer token is blanked.
"""

from __future__ import annotations

import json
import re
from dataclasses import asdict, fields

from services.request_service import NO_AUTH, RequestSpec, is_secret_header

SECRET_NAMES = {
    "access_token", "refresh_token", "id_token", "client_secret", "password", "passwd",
    "security_token", "sid", "token", "api_key", "apikey", "private_key", "secret", "assertion",
}
_VAR_REF = re.compile(r"\{\{\s*[A-Za-z_][\w.\-]*\s*\}\}")
_SCHEME = re.compile(r"^\s*(bearer|basic)\s+", re.I)
_URL_SECRET = re.compile(r"([?&](?:%s)=)([^&#]*)" % "|".join(sorted(SECRET_NAMES)), re.I)
_ROW_KEYS = ("params", "headers", "form")


def is_secret_name(name: str) -> bool:
    return name.strip().lower() in SECRET_NAMES


def _safe(value: str) -> bool:
    """True if value holds no literal secret (empty, or only variable references)."""
    return not _VAR_REF.sub("", _SCHEME.sub("", value)).strip()


def _scrub_json(node):
    if isinstance(node, dict):
        return {
            k: ("" if is_secret_name(str(k)) and isinstance(v, str) and not _safe(v) else _scrub_json(v))
            for k, v in node.items()
        }
    if isinstance(node, list):
        return [_scrub_json(v) for v in node]
    return node


def _secret_like(name: str) -> bool:
    """Looser than ``is_secret_name``: free-form variable names such as ``my_api_token`` count too."""
    n = name.strip().lower()
    return is_secret_name(n) or any(w in n for w in ("token", "secret", "password", "passwd", "apikey", "api_key", "private_key"))


def _scrub_pre(text: str) -> str:
    """Blank literal values of secret-looking pre-request variables (variable references are kept)."""
    out = []
    for line in text.splitlines():
        name, sep, value = line.partition("=")
        if sep and _secret_like(name) and not _safe(value.strip()):
            line = f"{name.rstrip()} ="
        out.append(line)
    return "\n".join(out)


def sanitize(spec: RequestSpec) -> RequestSpec:
    """Return a copy of ``spec`` that is safe to persist."""

    def rows(items, header=False):
        out = []
        for enabled, k, v in items:
            secret = is_secret_header(k) if header else is_secret_name(k)
            out.append((enabled, k, "" if secret and not _safe(v) else v))
        return out

    body = spec.body_text
    if spec.body_type == "JSON" and body.strip():
        try:
            body = json.dumps(_scrub_json(json.loads(body)), indent=2)
        except ValueError:
            pass  # templated/invalid JSON: stored as typed
    return RequestSpec(
        method=spec.method,
        url=_URL_SECRET.sub(lambda m: m.group(0) if _safe(m.group(2)) else m.group(1), spec.url),
        params=rows(spec.params),
        headers=rows(spec.headers, header=True),
        auth_type=spec.auth_type,
        bearer_token=spec.bearer_token if _safe(spec.bearer_token) else "",
        body_type=spec.body_type,
        body_text=body,
        form=rows(spec.form),
        pre_request=_scrub_pre(spec.pre_request),
        tests=spec.tests,
        timeout_s=spec.timeout_s,
        follow_redirects=spec.follow_redirects,
    )


def dumps(spec: RequestSpec) -> str:
    return json.dumps(asdict(sanitize(spec)))


def loads(text: str) -> RequestSpec:
    """Tolerant decoder: unknown keys ignored, bad types fall back to defaults."""
    try:
        data = json.loads(text)
    except ValueError:
        return RequestSpec()
    if not isinstance(data, dict):
        return RequestSpec()
    default = RequestSpec()
    kwargs = {}
    for f in fields(RequestSpec):
        value = data.get(f.name)
        if f.name in _ROW_KEYS:
            if isinstance(value, list):
                kwargs[f.name] = [
                    (bool(r[0]), str(r[1]), str(r[2])) for r in value if isinstance(r, (list, tuple)) and len(r) == 3
                ]
        elif isinstance(value, str):
            kwargs[f.name] = value
    spec = RequestSpec(**{**asdict(default), **kwargs})
    if not spec.auth_type:
        spec.auth_type = NO_AUTH
    return spec
