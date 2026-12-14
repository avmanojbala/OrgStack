"""Read-only specs/parsers for async job monitoring and Apex/Flow source retrieval.

Everything here only builds GET requests (SOQL SELECT or sObject reads) — nothing mutates the org.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass

from services import salesforce_api as sf
from services.request_service import RequestSpec

ID_RE = re.compile(r"[A-Za-z0-9]{15,18}")
NAME_RE = re.compile(r"[A-Za-z0-9_]*")
ACTIVE_STATES = {"Queued", "Preparing", "Processing", "Holding", "InProgress", "UploadComplete"}

ASYNC_COLUMNS = ["Id", "JobType", "Status", "ApexClass.Name", "MethodName", "JobItemsProcessed", "TotalJobItems",
                 "NumberOfErrors", "CreatedDate", "CompletedDate", "ExtendedStatus"]
BULK_COLUMNS = ["id", "operation", "object", "state", "numberRecordsProcessed", "numberRecordsFailed", "createdDate"]


def async_apex_spec(limit: int = 100) -> RequestSpec:
    limit = max(1, min(int(limit), 500))
    return sf.soql_spec(
        "SELECT Id, JobType, Status, ApexClass.Name, MethodName, JobItemsProcessed, TotalJobItems, NumberOfErrors, "
        f"CreatedDate, CompletedDate, ExtendedStatus FROM AsyncApexJob ORDER BY CreatedDate DESC LIMIT {limit}")


def bulk_jobs_spec() -> RequestSpec:
    return sf.endpoint_spec("GET", "/services/data/{{api_version}}/jobs/ingest")


def parse_bulk_jobs(text: str) -> list[list[str]]:
    try:
        data = json.loads(text)
    except ValueError as exc:
        raise ValueError("Response was not JSON.") from exc
    if not isinstance(data, dict) or not isinstance(data.get("records"), list):
        raise ValueError("Response is not a Bulk API job list.")
    return [[("" if r.get(c) is None else str(r.get(c))) for c in BULK_COLUMNS] for r in data["records"] if isinstance(r, dict)]


def is_active(state: str) -> bool:
    return state in ACTIVE_STATES


# -- code & flow retrieval -------------------------------------------------------------
KINDS = ("Apex Class", "Apex Trigger", "Flow")


def list_spec(kind: str, name_filter: str = "", limit: int = 200) -> RequestSpec:
    """Tooling query listing components of ``kind``; ``name_filter`` is a validated substring."""
    name_filter = name_filter.strip()
    if not NAME_RE.fullmatch(name_filter):
        raise ValueError("Filter may only contain letters, digits and underscores.")
    limit = max(1, min(int(limit), 2000))
    if kind == "Apex Class":
        field, q = "Name", "SELECT Id, Name, ApiVersion, Status, LengthWithoutComments FROM ApexClass"
    elif kind == "Apex Trigger":
        field, q = "Name", "SELECT Id, Name, TableEnumOrId, ApiVersion, Status FROM ApexTrigger"
    elif kind == "Flow":
        field, q = "DeveloperName", "SELECT Id, DeveloperName, ActiveVersionId, LatestVersionId FROM FlowDefinition"
    else:
        raise ValueError(f"Unknown kind: {kind}")
    where = f" WHERE {field} LIKE '%{name_filter}%'" if name_filter else ""
    return sf.soql_spec(f"{q}{where} ORDER BY {field} LIMIT {limit}", tooling=True)


def source_spec(kind: str, record_id: str) -> RequestSpec:
    """Fetch a single component's source (Apex Body) or definition (Flow Metadata)."""
    if not ID_RE.fullmatch(record_id or ""):
        raise ValueError("Invalid record Id.")
    if kind == "Apex Class":
        return sf.soql_spec(f"SELECT Id, Name, Body FROM ApexClass WHERE Id = '{record_id}'", tooling=True)
    if kind == "Apex Trigger":
        return sf.soql_spec(f"SELECT Id, Name, Body FROM ApexTrigger WHERE Id = '{record_id}'", tooling=True)
    if kind == "Flow":
        return sf.endpoint_spec("GET", f"/services/data/{{{{api_version}}}}/tooling/sobjects/Flow/{record_id}")
    raise ValueError(f"Unknown kind: {kind}")


@dataclass
class Source:
    name: str
    text: str
    language: str  # "apex" | "json"


def parse_source(kind: str, text: str) -> Source:
    try:
        data = json.loads(text)
    except ValueError as exc:
        raise ValueError("Response was not JSON.") from exc
    if kind == "Flow":
        if not isinstance(data, dict) or "Metadata" not in data and "FullName" not in data:
            raise ValueError("Response is not a Flow definition.")
        name = str(data.get("FullName") or data.get("MasterLabel") or data.get("Id") or "Flow")
        return Source(name, json.dumps(data.get("Metadata", data), indent=2, sort_keys=True), "json")
    recs = data.get("records") if isinstance(data, dict) else None
    if not recs:
        raise ValueError("Component not found.")
    rec = recs[0]
    body = rec.get("Body")
    if body is None:
        raise ValueError("No source body returned (managed package code is hidden).")
    return Source(str(rec.get("Name", "")), str(body), "apex")


def flow_version_id(row: dict[str, str]) -> str:
    """Prefer the active version of a FlowDefinition row, falling back to the latest."""
    return row.get("ActiveVersionId") or row.get("LatestVersionId") or ""
