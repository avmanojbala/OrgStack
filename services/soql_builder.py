"""Pure SOQL generation for the visual query builder (no Qt, no network).

Everything user-entered is validated: object/field names must be plain identifiers (relationship paths allowed),
and values are quoted/escaped by field type, so the generated query cannot be broken out of by a value.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

_IDENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)*")

OPERATORS = ["=", "!=", "<", "<=", ">", ">=", "LIKE", "IN", "NOT IN", "IS NULL", "IS NOT NULL"]
NO_VALUE_OPS = {"IS NULL", "IS NOT NULL"}
_NUMERIC = {"int", "double", "currency", "percent", "long"}
_BARE = {"date", "datetime", "time"}  # SOQL date literals are unquoted
_LITERALS = re.compile(
    r"(?i)(TODAY|YESTERDAY|TOMORROW|(LAST|THIS|NEXT)_(WEEK|MONTH|YEAR|QUARTER)|(LAST|NEXT)_N_(DAYS|WEEKS|MONTHS|YEARS):\d+)"
)
_DATE = re.compile(r"\d{4}-\d{2}-\d{2}(T\d{2}:\d{2}:\d{2}(\.\d+)?(Z|[+-]\d{2}:\d{2}))?")


@dataclass
class FieldInfo:
    name: str
    label: str = ""
    type: str = "string"
    filterable: bool = True
    sortable: bool = True


@dataclass
class Filter:
    field: str
    op: str = "="
    value: str = ""
    type: str = "string"

    def describe(self) -> str:
        return f"{self.field} {self.op}" + ("" if self.op in NO_VALUE_OPS else f" {self.value}")


@dataclass
class QuerySpec:
    sobject: str = ""
    fields: list[str] = field(default_factory=list)
    filters: list[Filter] = field(default_factory=list)
    match_any: bool = False  # False = AND, True = OR
    order_by: str = ""
    descending: bool = False
    nulls_first: bool = True
    limit: int | None = None


def check_ident(name: str, what: str = "name") -> str:
    name = name.strip()
    if not _IDENT.fullmatch(name):
        raise ValueError(f"Invalid {what}: {name!r}")
    return name


def quote(value: str) -> str:
    return "'" + value.replace("\\", "\\\\").replace("'", "\\'") + "'"


def literal(value: str, ftype: str = "string") -> str:
    v = value.strip()
    if ftype in _NUMERIC:
        if not re.fullmatch(r"-?\d+(\.\d+)?", v):
            raise ValueError(f"{value!r} is not a number.")
        return v
    if ftype == "boolean":
        if v.lower() not in ("true", "false"):
            raise ValueError("Boolean value must be true or false.")
        return v.lower()
    if ftype in _BARE:
        if not (_DATE.fullmatch(v) or _LITERALS.fullmatch(v)):
            raise ValueError(f"{value!r} is not a valid date/datetime (use 2024-01-31 or e.g. LAST_N_DAYS:7).")
        return v
    return quote(value)


def condition(f: Filter) -> str:
    name = check_ident(f.field, "field")
    if f.op not in OPERATORS:
        raise ValueError(f"Unsupported operator {f.op!r}")
    if f.op in NO_VALUE_OPS:
        return f"{name} {'=' if f.op == 'IS NULL' else '!='} NULL"
    if f.op in ("IN", "NOT IN"):
        parts = [p.strip() for p in f.value.split(",") if p.strip()]
        if not parts:
            raise ValueError("Enter at least one value for IN.")
        return f"{name} {f.op} ({', '.join(literal(p, f.type) for p in parts)})"
    if not f.value.strip() and f.type in _NUMERIC | _BARE | {"boolean"}:
        raise ValueError(f"Enter a value for {name}.")
    if f.op == "LIKE":
        return f"{name} LIKE {quote(f.value)}"
    return f"{name} {f.op} {literal(f.value, f.type)}"


def build(spec: QuerySpec) -> str:
    """Return the SOQL text, or raise ValueError describing the problem."""
    obj = check_ident(spec.sobject, "object")
    cols = [check_ident(c, "field") for c in spec.fields] or ["Id"]
    q = f"SELECT {', '.join(cols)} FROM {obj}"
    if spec.filters:
        q += " WHERE " + (" OR " if spec.match_any else " AND ").join(condition(f) for f in spec.filters)
    if spec.order_by:
        q += f" ORDER BY {check_ident(spec.order_by, 'field')} {'DESC' if spec.descending else 'ASC'}"
        q += " NULLS FIRST" if spec.nulls_first else " NULLS LAST"
    if spec.limit is not None:
        if spec.limit <= 0:
            raise ValueError("Max records must be a positive number.")
        q += f" LIMIT {int(spec.limit)}"
    return q


def parse_sobjects(text: str, queryable_only: bool = True) -> list[str]:
    data = json.loads(text)["sobjects"]
    return sorted(o["name"] for o in data if not queryable_only or o.get("queryable", True))


def parse_fields(text: str) -> list[FieldInfo]:
    out = []
    for f in json.loads(text)["fields"]:
        ftype = f.get("type", "string")
        out.append(FieldInfo(
            name=f["name"], label=f.get("label", ""), type=ftype,
            filterable=f.get("filterable", True) and ftype != "base64",
            sortable=f.get("sortable", True) and ftype not in ("base64", "textarea", "address", "location"),
        ))
    return sorted(out, key=lambda x: (x.name != "Id", x.name.lower()))
