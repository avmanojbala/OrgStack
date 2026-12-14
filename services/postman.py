"""Postman v2.1 import/export for collections and environments (pure logic over our services).

Import treats the file as untrusted: size/depth/count limits, scripts are never executed (ignored),
literal secrets are never stored (bearer tokens that are not variable references are dropped),
and only a few auth types are mapped. Collection auth is inherited by requests that do not set their own.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from urllib.parse import parse_qsl, quote

from services.collection_service import COLLECTION, FOLDER, REQUEST, CollectionService
from services.environment_service import RESERVED, EnvVar
from services.request_service import BEARER, NO_AUTH, SF_SESSION, RequestSpec

SCHEMA = "https://schema.getpostman.com/json/collection/v2.1.0/collection.json"
MAX_FILE_BYTES = 10 * 1024 * 1024
MAX_ITEMS = 5000
MAX_DEPTH = 12
_VAR_ONLY = re.compile(r"^\s*(?:\{\{\s*[A-Za-z_][\w.\-]*\s*\}\}\s*)+$")
_SESSION_VAR = re.compile(r"^\s*\{\{\s*access_token\s*\}\}\s*$")
_NAME = re.compile(r"^[A-Za-z_][\w.\-]*$")


class PostmanError(ValueError):
    """User-facing import problem."""


@dataclass
class ImportResult:
    name: str = ""
    collection_id: int = 0
    requests: int = 0
    folders: int = 0
    variables: list[tuple[str, str]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


# ---------------------------------------------------------------------------- export
def _kv(rows) -> list[dict]:
    out = []
    for enabled, k, v in rows:
        d = {"key": k, "value": v}
        if not enabled:
            d["disabled"] = True
        out.append(d)
    return out


def spec_to_postman(name: str, spec: RequestSpec) -> dict:
    query = _kv(spec.params)
    enabled_q = "&".join(f"{quote(k, safe='{}')}={quote(v, safe='{}')}" for en, k, v in spec.params if en and k)
    raw = spec.url + (("&" if "?" in spec.url else "?") + enabled_q if enabled_q else "")
    req: dict = {"method": spec.method.upper(), "header": _kv(spec.headers), "url": {"raw": raw}}
    if query:
        req["url"]["query"] = query
    if spec.body_type in ("JSON", "Raw", "XML"):
        lang = {"JSON": "json", "XML": "xml", "Raw": "text"}[spec.body_type]
        req["body"] = {"mode": "raw", "raw": spec.body_text, "options": {"raw": {"language": lang}}}
    elif spec.body_type == "Form URL Encoded":
        req["body"] = {"mode": "urlencoded", "urlencoded": _kv(spec.form)}
    elif spec.body_type == "Multipart Form":
        req["body"] = {"mode": "formdata", "formdata": [{**d, "type": "text"} for d in _kv(spec.form)]}
    token = "{{access_token}}" if spec.auth_type == SF_SESSION else (spec.bearer_token if spec.auth_type == BEARER else "")
    if token:
        req["auth"] = {"type": "bearer", "bearer": [{"key": "token", "value": token, "type": "string"}]}
    return {"name": name, "request": req}


def export_collection(svc: CollectionService, collection_id: int) -> dict:
    """Postman v2.1 JSON for a collection. Specs come from storage, so literal secrets are already scrubbed."""
    items = svc.items()
    root = next((i for i in items if i.id == collection_id and i.kind == COLLECTION), None)
    if root is None:
        raise PostmanError("Collection no longer exists.")
    children: dict[int, list] = {}
    for i in items:
        if i.parent_id is not None:
            children.setdefault(i.parent_id, []).append(i)

    def build(parent_id: int) -> list[dict]:
        out = []
        for c in children.get(parent_id, []):
            if c.kind == FOLDER:
                out.append({"name": c.name, "item": build(c.id)})
            elif c.kind == REQUEST:
                out.append(spec_to_postman(c.name, svc.load_spec(c.id)))
        return out

    return {"info": {"name": root.name, "schema": SCHEMA}, "item": build(root.id)}


def export_environment(name: str, variables: list[EnvVar]) -> dict:
    """Secret values are never exported (type 'secret' with an empty value)."""
    return {
        "name": name, "_postman_variable_scope": "environment",
        "values": [{"key": v.name, "value": "" if v.secret else v.value, "enabled": True,
                    "type": "secret" if v.secret else "default"} for v in variables],
    }


# ---------------------------------------------------------------------------- import
def load_json(text: str, size: int | None = None) -> dict:
    if (size if size is not None else len(text.encode("utf-8"))) > MAX_FILE_BYTES:
        raise PostmanError(f"File is larger than {MAX_FILE_BYTES // (1024 * 1024)} MB.")
    try:
        data = json.loads(text)
    except ValueError as exc:
        raise PostmanError("Not a valid JSON file.") from exc
    if not isinstance(data, dict):
        raise PostmanError("Not a Postman file.")
    return data


def _s(v, default: str = "") -> str:
    return v if isinstance(v, str) else default


def _rows(items, warn_files: list[str] | None = None) -> list[tuple[bool, str, str]]:
    out = []
    for d in items if isinstance(items, list) else []:
        if not isinstance(d, dict) or not _s(d.get("key")):
            continue
        if d.get("type") == "file":
            if warn_files is not None:
                warn_files.append(_s(d.get("key")))
            continue
        out.append((not d.get("disabled", False), _s(d["key"]), _s(d.get("value"))))
    return out


def _auth(auth, warnings: list[str], where: str) -> tuple[str, str] | None:
    """(auth_type, bearer_token) or None when ``auth`` is absent (so the parent's applies)."""
    if not isinstance(auth, dict) or not auth.get("type"):
        return None
    kind = auth["type"]
    if kind == "noauth":
        return NO_AUTH, ""
    if kind == "bearer":
        token = ""
        for e in auth.get("bearer", []) if isinstance(auth.get("bearer"), list) else []:
            if isinstance(e, dict) and e.get("key") == "token":
                token = _s(e.get("value")).strip()
        if _SESSION_VAR.match(token):
            return SF_SESSION, ""
        if token and _VAR_ONLY.match(token):
            return BEARER, token
        if token:
            warnings.append(f"{where}: literal bearer token not imported (secrets are never stored).")
        return BEARER, ""
    warnings.append(f"{where}: auth type '{kind}' is not supported; imported without auth.")
    return NO_AUTH, ""


def _request(req, name: str, inherited: tuple[str, str], warnings: list[str]) -> RequestSpec:
    if isinstance(req, str):
        req = {"method": "GET", "url": req}
    if not isinstance(req, dict):
        raise PostmanError(f"Request '{name}' is malformed.")
    url_node = req.get("url")
    params: list[tuple[bool, str, str]] = []
    if isinstance(url_node, dict):
        raw = _s(url_node.get("raw"))
        q = _rows(url_node.get("query"))
        base = raw.split("?", 1)[0]
        params = q if q else [(True, k, v) for k, v in parse_qsl(raw.split("?", 1)[1], keep_blank_values=True)] if "?" in raw else []
    else:
        raw = _s(url_node)
        base = raw.split("?", 1)[0]
        params = [(True, k, v) for k, v in parse_qsl(raw.split("?", 1)[1], keep_blank_values=True)] if "?" in raw else []
    method = _s(req.get("method"), "GET").upper()
    spec = RequestSpec(method=method if method.isalpha() else "GET", url=base.strip(),
                       params=params, headers=_rows(req.get("header")))
    auth = _auth(req.get("auth"), warnings, name)
    spec.auth_type, spec.bearer_token = auth if auth else inherited
    body = req.get("body")
    if isinstance(body, dict):
        mode = body.get("mode")
        if mode == "raw":
            lang = _s(((body.get("options") or {}).get("raw") or {}).get("language")).lower()
            spec.body_type = {"json": "JSON", "xml": "XML"}.get(lang, "Raw")
            spec.body_text = _s(body.get("raw"))
        elif mode == "urlencoded":
            spec.body_type, spec.form = "Form URL Encoded", _rows(body.get("urlencoded"))
        elif mode == "formdata":
            files: list[str] = []
            spec.body_type, spec.form = "Multipart Form", _rows(body.get("formdata"), files)
            if files:
                warnings.append(f"{name}: file fields skipped ({', '.join(files[:3])}).")
        elif mode:
            warnings.append(f"{name}: body mode '{mode}' is not supported; body skipped.")
    if spec.auth_type == NO_AUTH and any(k.lower() == "authorization" for _, k, _ in spec.headers):
        pass  # kept as a header; sanitize() blanks literal values on save
    return spec


def import_collection(svc: CollectionService, data: dict) -> ImportResult:
    info = data.get("info")
    items = data.get("item")
    if not isinstance(info, dict) or not isinstance(items, list):
        raise PostmanError("This does not look like a Postman collection (v2.x).")
    schema = _s(info.get("schema"))
    if schema and "v2" not in schema:
        raise PostmanError("Only Postman Collection v2.0/v2.1 files are supported.")
    result = ImportResult(name=(_s(info.get("name")).strip() or "Imported collection")[:120])
    for v in data.get("variable", []) if isinstance(data.get("variable"), list) else []:
        if isinstance(v, dict) and _NAME.match(_s(v.get("key"))) and _s(v.get("key")) not in RESERVED:
            result.variables.append((v["key"], _s(v.get("value"))))
    if data.get("event"):
        result.warnings.append("Collection scripts are ignored (never executed).")
    top = _auth(data.get("auth"), result.warnings, "Collection") or (NO_AUTH, "")
    state = {"count": 0, "scripts": bool(data.get("event"))}

    svc.blockSignals(True)  # one refresh at the end instead of one per row
    try:
        result.collection_id = svc.create_collection(result.name)

        def walk(nodes, parent_id: int, inherited, depth: int) -> None:
            if depth > MAX_DEPTH:
                raise PostmanError(f"Folders are nested deeper than {MAX_DEPTH} levels.")
            for node in nodes:
                if not isinstance(node, dict):
                    continue
                state["count"] += 1
                if state["count"] > MAX_ITEMS:
                    raise PostmanError(f"More than {MAX_ITEMS} items; refusing to import.")
                name = (_s(node.get("name")).strip() or "Untitled")[:120]
                if node.get("event"):
                    state["scripts"] = True
                if isinstance(node.get("item"), list):
                    folder_auth = _auth(node.get("auth"), result.warnings, name) or inherited
                    fid = svc.create_folder(name, parent_id)
                    result.folders += 1
                    walk(node["item"], fid, folder_auth, depth + 1)
                elif "request" in node:
                    spec = _request(node["request"], name, inherited, result.warnings)
                    svc.save_request(name, parent_id, spec)
                    result.requests += 1

        try:
            walk(items, result.collection_id, top, 1)
        except PostmanError:
            svc.delete(result.collection_id)  # all-or-nothing
            raise
    finally:
        svc.blockSignals(False)
    if state["scripts"] and "Collection scripts are ignored (never executed)." not in result.warnings:
        result.warnings.append("Pre-request/test scripts are ignored (never executed).")
    svc.changed.emit()
    return result


def import_environment(data: dict) -> tuple[str, list[EnvVar], list[str]]:
    values = data.get("values")
    if not isinstance(values, list):
        raise PostmanError("This does not look like a Postman environment.")
    out: list[EnvVar] = []
    warnings: list[str] = []
    seen: set[str] = set()
    for v in values:
        if not isinstance(v, dict) or v.get("enabled") is False:
            continue
        name = _s(v.get("key"))
        if not _NAME.match(name):
            warnings.append(f"Skipped '{name[:40]}': not a valid variable name.")
        elif name in RESERVED:
            warnings.append(f"Skipped '{name}': built-in variable.")
        elif name.lower() in seen:
            warnings.append(f"Skipped duplicate '{name}'.")
        else:
            seen.add(name.lower())
            out.append(EnvVar(name, _s(v.get("value")), v.get("type") == "secret"))
    return (_s(data.get("name")).strip() or "Imported environment")[:120], out, warnings
