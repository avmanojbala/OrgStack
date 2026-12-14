"""Salesforce API version helpers (pure functions, no Qt / I/O)."""

from __future__ import annotations

import json
import re

from services import salesforce_api as sf
from services.request_service import RequestSpec

_VERSION_RE = re.compile(r"v?(\d{2,3})(?:\.(\d))?")
MIN_MAJOR = 20
MAX_MAJOR = 200


def normalize_version(value: str) -> str:
    """'62', '62.0' or 'v62.0' -> 'v62.0'. Raises ``ValueError`` for anything else."""
    m = _VERSION_RE.fullmatch((value or "").strip().lower())
    if not m or not MIN_MAJOR <= int(m.group(1)) <= MAX_MAJOR or m.group(2) not in (None, "0"):
        raise ValueError("API version should look like v62.0.")
    return f"v{int(m.group(1))}.0"


def version_key(version: str) -> int:
    return int(normalize_version(version)[1:].split(".")[0])


def fallback_versions(latest: str = "v62.0") -> list[str]:
    """Offline list used before the org has been asked for its supported versions."""
    return [f"v{n}.0" for n in range(40, version_key(latest) + 1)]


def versions_spec() -> RequestSpec:
    """``GET /services/data/`` lists the versions the org supports."""
    return sf.endpoint_spec("GET", "/services/data/")


def parse_versions(text: str) -> list[str]:
    """Versions from a ``/services/data/`` response, oldest first. Raises ``ValueError`` if malformed."""
    try:
        data = json.loads(text)
    except ValueError as exc:
        raise ValueError("Response was not JSON.") from exc
    if not isinstance(data, list):
        raise ValueError("Unexpected versions response.")
    out: set[int] = set()
    for item in data:
        if isinstance(item, dict):
            try:
                out.add(version_key(str(item.get("version", ""))))
            except ValueError:
                continue
    if not out:
        raise ValueError("The org returned no API versions.")
    return [f"v{n}.0" for n in sorted(out)]
