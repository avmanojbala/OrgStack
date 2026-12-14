"""Pure helpers for displaying a response (no Qt)."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from http.cookies import CookieError, SimpleCookie
from xml.dom import minidom
from xml.parsers.expat import ExpatError

from services.request_service import ResponseData

PRETTY_LIMIT = 2 * 1024 * 1024       # skip pretty-printing above this
HIGHLIGHT_LIMIT = 512 * 1024         # skip syntax colouring above this

JSON, XML, HTML, TEXT, IMAGE, BINARY = "json", "xml", "html", "text", "image", "binary"


def content_type(resp: ResponseData) -> str:
    for k, v in resp.headers:
        if k.lower() == "content-type":
            return v.split(";")[0].strip().lower()
    return ""


def detect_kind(resp: ResponseData) -> str:
    ct, body = content_type(resp), resp.body
    if ct.startswith("image/") and ct != "image/svg+xml":
        return IMAGE
    if ct == "application/json" or ct.endswith("+json"):
        return JSON
    if ct in ("text/html", "application/xhtml+xml"):
        return HTML
    if ct.endswith("xml"):
        return XML
    if b"\x00" in body[:4096]:
        return BINARY
    if ct.startswith("text/") or not ct:
        head = body.lstrip()[:1]
        if head in (b"{", b"["):
            return JSON
        if head == b"<":
            return XML
        return TEXT
    if ct in ("application/octet-stream", "application/pdf", "application/zip", "application/gzip"):
        return BINARY
    return TEXT


def pretty(text: str, kind: str) -> str:
    """Best-effort pretty print; returns the input unchanged if it can't be parsed or is too large."""
    if len(text) > PRETTY_LIMIT:
        return text
    try:
        if kind == JSON:
            return json.dumps(json.loads(text), indent=2, ensure_ascii=False)
        if kind == XML:
            out = minidom.parseString(text.encode("utf-8")).toprettyxml(indent="  ")
            return "\n".join(line for line in out.splitlines() if line.strip())
    except (ValueError, ExpatError):
        pass
    return text


def suggested_filename(resp: ResponseData) -> str:
    for k, v in resp.headers:
        if k.lower() == "content-disposition":
            m = re.search(r'filename\*?=(?:UTF-8\'\')?"?([^";]+)', v, re.I)
            if m:
                return re.sub(r"[\\/:*?\"<>|]", "_", m.group(1))
    ext = {JSON: "json", XML: "xml", HTML: "html", TEXT: "txt", IMAGE: "img", BINARY: "bin"}[detect_kind(resp)]
    return f"response.{ext}"


@dataclass
class CookieRow:
    name: str
    value: str
    attributes: str


def parse_cookies(resp: ResponseData, mask_values: bool = True) -> list[CookieRow]:
    rows: list[CookieRow] = []
    for k, v in resp.headers:
        if k.lower() != "set-cookie":
            continue
        try:
            jar = SimpleCookie()
            jar.load(v)
        except CookieError:
            continue
        for name, morsel in jar.items():
            attrs = "; ".join(f"{a}={morsel[a]}" if morsel[a] is not True else a for a in morsel if morsel[a])
            rows.append(CookieRow(name, "***" if mask_values else morsel.value, attrs))
    return rows


def masked_header_value(name: str, value: str) -> str:
    """Hide credentials in response headers shown on screen (Set-Cookie values, auth echoes)."""
    n = name.lower()
    if n in ("authorization", "proxy-authorization", "x-sfdc-session"):
        return "***"
    if n == "set-cookie":
        return re.sub(r"^([^=;]+)=[^;]*", r"\1=***", value)
    return value
