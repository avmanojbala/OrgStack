"""Compare two Salesforce responses (pure functions, no Qt / I/O)."""

from __future__ import annotations

import difflib
import json
from dataclasses import dataclass, field

from services.salesforce_api import QueryResult

MAX_DIFF_LINES = 2000
MAX_LISTED = 500


def pretty(text: str) -> str:
    """Stable, key-sorted JSON so formatting and key order never show up as differences."""
    try:
        return json.dumps(json.loads(text), indent=2, sort_keys=True, ensure_ascii=False)
    except ValueError:
        return text


def diff_text(a: str, b: str, label_a: str = "A", label_b: str = "B") -> str:
    lines = list(difflib.unified_diff(
        pretty(a).splitlines(), pretty(b).splitlines(), fromfile=label_a, tofile=label_b, lineterm="", n=2))
    if len(lines) > MAX_DIFF_LINES:
        lines = lines[:MAX_DIFF_LINES] + [f"… diff truncated ({len(lines) - MAX_DIFF_LINES} more lines)"]
    return "\n".join(lines) if lines else "No differences."


@dataclass
class QueryComparison:
    key_column: str = ""            # "Id" when rows were matched by Id, else "" (matched by position)
    same: int = 0
    only_a: list[str] = field(default_factory=list)
    only_b: list[str] = field(default_factory=list)
    changed: list[tuple[str, str, str, str]] = field(default_factory=list)  # key, column, a, b
    columns_only_a: list[str] = field(default_factory=list)
    columns_only_b: list[str] = field(default_factory=list)

    @property
    def identical(self) -> bool:
        return not (self.only_a or self.only_b or self.changed or self.columns_only_a or self.columns_only_b)

    def summary(self) -> str:
        if self.identical:
            return f"Identical: {self.same} matching row(s)."
        by = f"by {self.key_column}" if self.key_column else "by position"
        parts = [f"{self.same} identical", f"{len(self.changed)} changed value(s)",
                 f"{len(self.only_a)} only in A", f"{len(self.only_b)} only in B"]
        if self.columns_only_a or self.columns_only_b:
            parts.append(f"columns differ (A only: {', '.join(self.columns_only_a) or '-'}; "
                         f"B only: {', '.join(self.columns_only_b) or '-'})")
        return f"Rows matched {by}: " + ", ".join(parts) + "."


def _keyed(r: QueryResult) -> dict[str, list[str]] | None:
    if "Id" not in r.columns:
        return None
    i = r.columns.index("Id")
    out = {row[i]: row for row in r.rows if row[i]}
    return out if len(out) == len(r.rows) else None


def compare_query(a: QueryResult, b: QueryResult) -> QueryComparison:
    """Row-level comparison. Rows are matched by ``Id`` when both sides have unique Ids, else by position."""
    c = QueryComparison()
    c.columns_only_a = [x for x in a.columns if x not in b.columns]
    c.columns_only_b = [x for x in b.columns if x not in a.columns]
    shared = [x for x in a.columns if x in b.columns]
    ka, kb = _keyed(a), _keyed(b)
    if ka is not None and kb is not None:
        c.key_column = "Id"
        pairs = [(k, ka[k], kb[k]) for k in ka if k in kb]
        c.only_a = [k for k in ka if k not in kb]
        c.only_b = [k for k in kb if k not in ka]
    else:
        n = min(len(a.rows), len(b.rows))
        pairs = [(f"row {i + 1}", a.rows[i], b.rows[i]) for i in range(n)]
        c.only_a = [f"row {i + 1}" for i in range(n, len(a.rows))]
        c.only_b = [f"row {i + 1}" for i in range(n, len(b.rows))]
    for key, ra, rb in pairs:
        diffs = [(key, col, ra[a.columns.index(col)], rb[b.columns.index(col)]) for col in shared
                 if ra[a.columns.index(col)] != rb[b.columns.index(col)]]
        if diffs:
            c.changed.extend(diffs)
        else:
            c.same += 1
    return c
