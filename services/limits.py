"""Org limits and API-usage parsing (pure functions, no Qt / I/O)."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass

from services import salesforce_api as sf
from services.request_service import RequestSpec


def limits_spec() -> RequestSpec:
    return sf.endpoint_spec("GET", "/services/data/{{api_version}}/limits")


@dataclass(frozen=True)
class Limit:
    name: str
    maximum: int
    remaining: int

    @property
    def used(self) -> int:
        return max(self.maximum - self.remaining, 0)

    @property
    def percent(self) -> float:
        return 100.0 * self.used / self.maximum if self.maximum > 0 else 0.0

    @property
    def level(self) -> str:
        return "critical" if self.percent >= 95 else "warning" if self.percent >= 80 else "ok"


def parse_limits(text: str) -> list[Limit]:
    """Limits sorted by percentage used (highest first). Raises ``ValueError`` if not a limits response."""
    try:
        data = json.loads(text)
    except ValueError as exc:
        raise ValueError("Response was not JSON.") from exc
    if not isinstance(data, dict):
        raise ValueError("Response is not a limits result.")
    out = []
    for name, v in data.items():
        if isinstance(v, dict) and isinstance(v.get("Max"), (int, float)) and isinstance(v.get("Remaining"), (int, float)):
            out.append(Limit(str(name), int(v["Max"]), int(v["Remaining"])))
    if not out:
        raise ValueError("No limits found in the response.")
    return sorted(out, key=lambda x: (-x.percent, x.name))


_USAGE = re.compile(r"(?<![\w-])api-usage=(\d+)/(\d+)")


def parse_api_usage(headers: list[tuple[str, str]]) -> tuple[int, int] | None:
    """(used, max) from the ``Sforce-Limit-Info`` response header, if present."""
    for k, v in headers:
        if k.lower() == "sforce-limit-info":
            m = _USAGE.search(v)
            if m and int(m.group(2)) > 0:
                return int(m.group(1)), int(m.group(2))
    return None
