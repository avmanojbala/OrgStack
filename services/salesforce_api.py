"""Helpers that build Salesforce REST/SOQL/Apex REST requests and parse query results.

Pure functions (no Qt, no I/O). Every request uses the ``SF_SESSION`` auth type, so the
session token is only ever attached to the org's own https instance (see ``prepare``).
"""

from __future__ import annotations

import csv
import io
import json
import re
from dataclasses import dataclass, field
from urllib.parse import quote

from services.request_service import SF_SESSION, RequestSpec

DATA_ROOT = "{{instance_url}}/services/data/{{api_version}}"
MAX_ROWS = 50_000  # UI safety cap for accumulated rows

# (label, method, path relative to {{instance_url}})
REST_PRESETS: list[tuple[str, str, str]] = [
    ("API versions", "GET", "/services/data/"),
    ("Resources", "GET", "/services/data/{{api_version}}/"),
    ("Limits", "GET", "/services/data/{{api_version}}/limits"),
    ("Describe Global (all sObjects)", "GET", "/services/data/{{api_version}}/sobjects"),
    ("Recently viewed", "GET", "/services/data/{{api_version}}/recent"),
    ("Org identity (userinfo)", "GET", "/services/oauth2/userinfo"),
    ("Tooling: sObjects", "GET", "/services/data/{{api_version}}/tooling/sobjects"),
]


TOOLING_PRESETS: list[tuple[str, str, str]] = [
    ("Tooling sObjects", "GET", "/services/data/{{api_version}}/tooling/sobjects"),
    ("Apex classes", "GET", "/services/data/{{api_version}}/tooling/query?q=SELECT+Id,Name,ApiVersion,Status+FROM+ApexClass+ORDER+BY+Name+LIMIT+50"),
    ("Apex triggers", "GET", "/services/data/{{api_version}}/tooling/query?q=SELECT+Id,Name,TableEnumOrId,Status+FROM+ApexTrigger+ORDER+BY+Name+LIMIT+50"),
    ("Custom fields", "GET", "/services/data/{{api_version}}/tooling/query?q=SELECT+Id,DeveloperName,TableEnumOrId+FROM+CustomField+LIMIT+50"),
    ("Flow definitions", "GET", "/services/data/{{api_version}}/tooling/query?q=SELECT+Id,DeveloperName,ActiveVersionId+FROM+FlowDefinition+LIMIT+50"),
    ("Recent Apex logs", "GET", "/services/data/{{api_version}}/tooling/query?q=SELECT+Id,Operation,Status,LogLength+FROM+ApexLog+ORDER+BY+StartTime+DESC+LIMIT+20"),
]

def endpoint_spec(method: str, path: str, body: str = "", params: list[tuple[bool, str, str]] | None = None,
                  headers: list[tuple[bool, str, str]] | None = None) -> RequestSpec:
    """Request against the org instance. ``path`` must start with '/' and may use ``{{vars}}``."""
    path = path.strip()
    if not path.startswith("/"):
        path = "/" + path
    body = body.strip()
    return RequestSpec(
        method=method.upper(),
        url="{{instance_url}}" + path,
        params=list(params or []),
        headers=list(headers or []),
        auth_type=SF_SESSION,
        body_type="JSON" if body else "none",
        body_text=body,
    )


def apex_rest_path(path: str) -> str:
    """Normalise a user-entered Apex REST path to ``/services/apexrest/<path>`` (query string kept)."""
    p = path.strip().lstrip("/")
    if p.lower().startswith("services/apexrest"):
        p = p[len("services/apexrest"):]
    return "/services/apexrest/" + p.lstrip("/")


def soql_spec(soql: str, tooling: bool = False, include_deleted: bool = False) -> RequestSpec:
    soql = soql.strip().rstrip(";").strip()
    if not soql:
        raise ValueError("Enter a SOQL query first.")
    if not re.match(r"(?is)^\s*(select|find)\b", soql):
        raise ValueError("Only SELECT queries can be run here.")
    segment = ("tooling/" if tooling else "") + ("queryAll" if include_deleted and not tooling else "query")
    return RequestSpec(
        method="GET",
        url=f"{DATA_ROOT}/{segment}",
        params=[(True, "q", soql)],
        auth_type=SF_SESSION,
    )


def next_page_spec(next_records_url: str) -> RequestSpec:
    """Spec for ``nextRecordsUrl`` from a query response. Only same-instance data paths are accepted."""
    u = next_records_url.strip()
    if not re.fullmatch(r"/services/data/v\d+\.\d+/(?:tooling/)?query(?:All)?/[A-Za-z0-9\-]+", u):
        raise ValueError("Unexpected nextRecordsUrl; refusing to follow it.")
    return RequestSpec(method="GET", url="{{instance_url}}" + u, auth_type=SF_SESSION)


def describe_spec(sobject: str) -> RequestSpec:
    if not re.fullmatch(r"[A-Za-z0-9_]+", sobject):
        raise ValueError("Invalid sObject name.")
    return endpoint_spec("GET", f"/services/data/{{{{api_version}}}}/sobjects/{quote(sobject)}/describe")


# -- parsing -----------------------------------------------------------------------
@dataclass
class QueryResult:
    columns: list[str] = field(default_factory=list)
    rows: list[list[str]] = field(default_factory=list)
    total_size: int = 0
    done: bool = True
    next_url: str = ""

    def extend(self, other: "QueryResult") -> None:
        index = {c: i for i, c in enumerate(self.columns)}
        for c in other.columns:
            if c not in index:
                index[c] = len(self.columns)
                self.columns.append(c)
                for r in self.rows:
                    r.append("")
        for row in other.rows:
            out = [""] * len(self.columns)
            for c, v in zip(other.columns, row):
                out[index[c]] = v
            self.rows.append(out)
        self.total_size, self.done, self.next_url = other.total_size, other.done, other.next_url


def api_error_message(text: str, status: int) -> str:
    """Readable message from a Salesforce error body (a list of {message, errorCode})."""
    try:
        data = json.loads(text)
    except ValueError:
        return f"HTTP {status}"
    items = data if isinstance(data, list) else [data]
    parts = []
    for it in items:
        if isinstance(it, dict):
            msg = it.get("message") or it.get("error_description") or it.get("error")
            if msg:
                code = it.get("errorCode")
                parts.append(f"{code}: {msg}" if code else str(msg))
    return " | ".join(parts) or f"HTTP {status}"


def _cell(v) -> str:
    if v is None:
        return ""
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (dict, list)):
        return json.dumps(v, separators=(",", ":"))
    return str(v)


def _flatten(rec: dict, prefix: str, out: dict[str, str]) -> None:
    for k, v in rec.items():
        if k == "attributes":
            continue
        name = f"{prefix}{k}"
        if isinstance(v, dict) and "records" in v:  # child subquery
            out[name] = f"[{v.get('totalSize', len(v['records']))} records]"
        elif isinstance(v, dict):
            _flatten(v, name + ".", out)
        else:
            out[name] = _cell(v)


def parse_query(text: str) -> QueryResult:
    """Parse a query response. Raises ``ValueError`` if it is not a query result."""
    try:
        data = json.loads(text)
    except ValueError as exc:
        raise ValueError("Response was not JSON.") from exc
    if not isinstance(data, dict) or "records" not in data:
        raise ValueError("Response is not a query result.")
    cols: dict[str, int] = {}
    flat: list[dict[str, str]] = []
    for rec in data["records"]:
        row: dict[str, str] = {}
        if isinstance(rec, dict):
            _flatten(rec, "", row)
        flat.append(row)
        for k in row:
            cols.setdefault(k, len(cols))
    columns = list(cols)
    rows = [[r.get(c, "") for c in columns] for r in flat]
    return QueryResult(
        columns=columns, rows=rows,
        total_size=int(data.get("totalSize", len(rows)) or 0),
        done=bool(data.get("done", True)),
        next_url=str(data.get("nextRecordsUrl") or ""),
    )


_FORMULA_START = ("=", "+", "-", "@", "\t", "\r")


def to_csv(columns: list[str], rows: list[list[str]]) -> str:
    """CSV text; cells that spreadsheets would treat as formulas are prefixed with an apostrophe."""
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(columns)
    for row in rows:
        w.writerow(["'" + c if c.startswith(_FORMULA_START) else c for c in row])
    return buf.getvalue()
