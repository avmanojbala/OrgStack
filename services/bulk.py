"""Bulk API 2.0 request builders (pure; no Qt, no I/O).

Ingest flow: create job -> PUT CSV -> PATCH UploadComplete -> poll -> fetch results.
Query flow:  create job -> poll -> GET results (paged with the ``Sforce-Locator`` header).
"""

from __future__ import annotations

import csv
import io
import json
import re

from services.request_service import RAW_BODY, SF_SESSION, RequestSpec
from services.salesforce_api import endpoint_spec

OPERATIONS = ("insert", "update", "upsert", "delete", "hardDelete")
DESTRUCTIVE = {"delete", "hardDelete"}
TERMINAL = {"JobComplete", "Failed", "Aborted"}
MAX_CSV_BYTES = 50 * 1024 * 1024
_JOBS = "/services/data/{{api_version}}/jobs"
_ID = re.compile(r"[A-Za-z0-9]{15,18}")
_NAME = re.compile(r"[A-Za-z][A-Za-z0-9_]*")
RESULT_KINDS = {"successful": "successfulResults", "failed": "failedResults", "unprocessed": "unprocessedrecords"}


def _job_id(job_id: str) -> str:
    if not _ID.fullmatch(job_id or ""):
        raise ValueError("Unexpected job id.")
    return job_id


def ingest_create_spec(sobject: str, operation: str, external_id: str = "") -> RequestSpec:
    if not _NAME.fullmatch(sobject or ""):
        raise ValueError("Enter a valid sObject API name.")
    if operation not in OPERATIONS:
        raise ValueError("Unknown operation.")
    body: dict[str, str] = {"object": sobject, "operation": operation, "contentType": "CSV", "lineEnding": "LF"}
    if operation == "upsert":
        if not _NAME.fullmatch(external_id or ""):
            raise ValueError("Upsert needs an external id field name.")
        body["externalIdFieldName"] = external_id
    return endpoint_spec("POST", f"{_JOBS}/ingest", json.dumps(body))


def upload_spec(job_id: str) -> RequestSpec:
    """The CSV itself is injected after variable resolution (see ``run_spec(content=...)``); body here is a placeholder."""
    return RequestSpec(
        method="PUT", url=f"{{{{instance_url}}}}{_JOBS}/ingest/{_job_id(job_id)}/batches",
        headers=[(True, "Content-Type", "text/csv")], auth_type=SF_SESSION, body_type=RAW_BODY, body_text="-",
    )


def set_state_spec(kind: str, job_id: str, state: str) -> RequestSpec:
    if kind not in ("ingest", "query") or state not in ("UploadComplete", "Aborted"):
        raise ValueError("Invalid job state change.")
    return endpoint_spec("PATCH", f"{_JOBS}/{kind}/{_job_id(job_id)}", json.dumps({"state": state}))


def status_spec(kind: str, job_id: str) -> RequestSpec:
    if kind not in ("ingest", "query"):
        raise ValueError("Invalid job kind.")
    return endpoint_spec("GET", f"{_JOBS}/{kind}/{_job_id(job_id)}")


def list_spec(kind: str) -> RequestSpec:
    if kind not in ("ingest", "query"):
        raise ValueError("Invalid job kind.")
    return endpoint_spec("GET", f"{_JOBS}/{kind}")


def ingest_results_spec(job_id: str, which: str) -> RequestSpec:
    if which not in RESULT_KINDS:
        raise ValueError("Unknown result set.")
    return endpoint_spec("GET", f"{_JOBS}/ingest/{_job_id(job_id)}/{RESULT_KINDS[which]}")


def query_create_spec(soql: str, include_deleted: bool = False) -> RequestSpec:
    soql = soql.strip().rstrip(";").strip()
    if not soql:
        raise ValueError("Enter a SOQL query first.")
    if not re.match(r"(?is)^select\b", soql):
        raise ValueError("Bulk queries must be SELECT statements.")
    return endpoint_spec("POST", f"{_JOBS}/query",
                         json.dumps({"operation": "queryAll" if include_deleted else "query", "query": soql}))


_LOCATOR = re.compile(r"[A-Za-z0-9\-_=+/]{1,200}")


def query_results_spec(job_id: str, locator: str = "") -> RequestSpec:
    params = [(True, "maxRecords", "50000")]
    if locator:
        if not _LOCATOR.fullmatch(locator):
            raise ValueError("Unexpected result locator.")
        params.append((True, "locator", locator))
    return endpoint_spec("GET", f"{_JOBS}/query/{_job_id(job_id)}/results", params=params)


def parse_job(text: str) -> dict:
    """Job JSON -> dict (raises ValueError if it is not a job)."""
    data = json.loads(text)
    if not isinstance(data, dict) or "id" not in data or "state" not in data:
        raise ValueError("Unexpected job response.")
    return data


def validate_csv(text: str) -> tuple[int, list[str]]:
    """(data row count, header columns). Raises ValueError for empty/oversized/headerless input."""
    if len(text.encode("utf-8")) > MAX_CSV_BYTES:
        raise ValueError(f"CSV larger than {MAX_CSV_BYTES // (1024 * 1024)} MB.")
    rows = csv.reader(io.StringIO(text))
    try:
        header = next(rows)
    except StopIteration:
        raise ValueError("The CSV is empty.") from None
    header = [h.strip() for h in header]
    if not any(header):
        raise ValueError("The first CSV row must be the column header.")
    count = sum(1 for r in rows if any(c.strip() for c in r))
    if count == 0:
        raise ValueError("The CSV has a header but no data rows.")
    return count, header


def normalize_csv(text: str) -> str:
    """Bulk 2.0 job was created with LF line endings."""
    return text.replace("\r\n", "\n").replace("\r", "\n")
