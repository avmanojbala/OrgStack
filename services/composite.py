"""Composite API request building and response summarising (pure; no Qt, no I/O)."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass

from services.request_service import RequestSpec
from services.salesforce_api import api_error_message, endpoint_spec

MAX_SUBREQUESTS = 25
_ROOT = "/services/data/{{api_version}}"

# label -> (HTTP method, path suffix, body key holding the list, or "" for free-form)
MODES: dict[str, tuple[str, str, str]] = {
    "Composite": ("POST", "/composite", "compositeRequest"),
    "Batch": ("POST", "/composite/batch", "batchRequests"),
    "sObject Tree": ("POST", "/composite/tree/{sobject}", ""),
    "sObject Collections (create)": ("POST", "/composite/sobjects", ""),
    "sObject Collections (update)": ("PATCH", "/composite/sobjects", ""),
}

TEMPLATES: dict[str, str] = {
    "Composite": json.dumps({
        "allOrNone": True,
        "compositeRequest": [
            {"method": "POST", "url": "/services/data/v62.0/sobjects/Account", "referenceId": "newAccount",
             "body": {"Name": "Acme"}},
            {"method": "GET", "url": "/services/data/v62.0/sobjects/Account/@{newAccount.id}",
             "referenceId": "getAccount"},
        ],
    }, indent=2),
    "Batch": json.dumps({
        "haltOnError": False,
        "batchRequests": [{"method": "GET", "url": "v62.0/limits"}, {"method": "GET", "url": "v62.0/sobjects"}],
    }, indent=2),
    "sObject Tree": json.dumps({"records": [{"attributes": {"type": "Account", "referenceId": "ref1"}, "Name": "Acme"}]}, indent=2),
    "sObject Collections (create)": json.dumps({"allOrNone": False, "records": [
        {"attributes": {"type": "Account"}, "Name": "Acme"}]}, indent=2),
    "sObject Collections (update)": json.dumps({"allOrNone": False, "records": [
        {"attributes": {"type": "Account"}, "id": "001000000000000AAA", "Name": "New name"}]}, indent=2),
}


def composite_spec(mode: str, body: str, sobject: str = "") -> RequestSpec:
    """Validate ``body`` for ``mode`` and build the request. Raises ``ValueError`` with a readable reason."""
    if mode not in MODES:
        raise ValueError("Unknown composite mode.")
    method, suffix, list_key = MODES[mode]
    try:
        data = json.loads(body)
    except ValueError as exc:
        raise ValueError(f"Body is not valid JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError("Body must be a JSON object.")
    if list_key:
        subs = data.get(list_key)
        if not isinstance(subs, list) or not subs:
            raise ValueError(f"'{list_key}' must be a non-empty array.")
        if len(subs) > MAX_SUBREQUESTS:
            raise ValueError(f"At most {MAX_SUBREQUESTS} sub-requests are allowed (got {len(subs)}).")
        seen: set[str] = set()
        for i, s in enumerate(subs, 1):
            if not isinstance(s, dict) or not str(s.get("method", "")).strip() or not str(s.get("url", "")).strip():
                raise ValueError(f"Sub-request {i} needs 'method' and 'url'.")
            if list_key == "compositeRequest":
                ref = str(s.get("referenceId", "")).strip()
                if not ref:
                    raise ValueError(f"Sub-request {i} needs a 'referenceId'.")
                if ref in seen:
                    raise ValueError(f"Duplicate referenceId '{ref}'.")
                seen.add(ref)
                if not str(s["url"]).startswith("/services/data/"):
                    raise ValueError(f"Sub-request '{ref}': url must start with /services/data/.")
    elif "{sobject}" in suffix:
        if not re.fullmatch(r"[A-Za-z0-9_]+", sobject or ""):
            raise ValueError("Enter a valid sObject API name for the tree.")
        suffix = suffix.format(sobject=sobject)
    elif not isinstance(data.get("records"), list) or not data["records"]:
        raise ValueError("'records' must be a non-empty array.")
    return endpoint_spec(method, _ROOT + suffix, json.dumps(data))


@dataclass
class SubResult:
    ref: str
    status: str
    summary: str

    @property
    def ok(self) -> bool:
        return self.status.isdigit() and 200 <= int(self.status) < 300


def _summ(body) -> str:
    if body is None or body == "":
        return ""
    if isinstance(body, list):
        msgs = [f"{b.get('errorCode', '')}: {b.get('message', '')}".strip(": ") for b in body if isinstance(b, dict) and b.get("message")]
        if msgs:
            return " | ".join(msgs)
    if isinstance(body, dict):
        if body.get("message"):
            return f"{body.get('errorCode', '')}: {body['message']}".strip(": ")
        if "id" in body and body.get("success") is not None:
            return f"id={body['id']} success={str(body['success']).lower()}"
    return json.dumps(body, separators=(",", ":"))[:300]


def summarize(text: str, status: int) -> list[SubResult]:
    """One row per sub-response; a single row with the error message if the call itself failed."""
    try:
        data = json.loads(text)
    except ValueError:
        return [SubResult("", str(status), f"HTTP {status}")]
    if isinstance(data, dict) and isinstance(data.get("compositeResponse"), list):
        return [SubResult(str(r.get("referenceId", "")), str(r.get("httpStatusCode", "")), _summ(r.get("body")))
                for r in data["compositeResponse"] if isinstance(r, dict)]
    if isinstance(data, dict) and isinstance(data.get("results"), list):
        out = []
        for i, r in enumerate(data["results"], 1):
            if isinstance(r, dict) and "statusCode" in r:
                out.append(SubResult(f"#{i}", str(r["statusCode"]), _summ(r.get("result"))))
            elif isinstance(r, dict):  # sObject tree / collections-style results
                out.append(SubResult(str(r.get("referenceId", f"#{i}")), "ok" if r.get("success", True) else "error", _summ(r)))
        return out
    if isinstance(data, list) and data and all(isinstance(r, dict) for r in data):  # collections: array of results
        if any("success" in r for r in data):
            return [SubResult(str(r.get("id", f"#{i}")), "200" if r.get("success") else "400", _summ(r))
                    for i, r in enumerate(data, 1)]
    return [SubResult("", str(status), api_error_message(text, status) if status >= 400 else _summ(data))]
