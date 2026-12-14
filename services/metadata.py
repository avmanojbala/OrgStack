"""sObject describe parsing (pure functions, no Qt / I/O)."""

from __future__ import annotations

import json
from dataclasses import dataclass, field

from services import salesforce_api as sf
from services.request_service import RequestSpec


def objects_spec() -> RequestSpec:
    return sf.endpoint_spec("GET", "/services/data/{{api_version}}/sobjects")


@dataclass(frozen=True)
class SObjectInfo:
    name: str
    label: str
    custom: bool
    queryable: bool


@dataclass
class FieldInfo:
    name: str
    label: str
    type: str
    length: int
    required: bool
    custom: bool
    updateable: bool
    references: list[str] = field(default_factory=list)
    picklist: list[str] = field(default_factory=list)
    formula: bool = False


@dataclass
class ObjectDescribe:
    name: str
    label: str
    custom: bool
    key_prefix: str
    fields: list[FieldInfo]
    children: list[tuple[str, str, str]]  # relationship name, child sObject, field


def _load(text: str) -> dict:
    try:
        data = json.loads(text)
    except ValueError as exc:
        raise ValueError("Response was not JSON.") from exc
    if not isinstance(data, dict):
        raise ValueError("Unexpected response.")
    return data


def parse_objects(text: str) -> list[SObjectInfo]:
    data = _load(text)
    if "sobjects" not in data:
        raise ValueError("Response is not a describe-global result.")
    out = [SObjectInfo(str(o.get("name", "")), str(o.get("label", "")), bool(o.get("custom")), bool(o.get("queryable")))
           for o in data["sobjects"] if isinstance(o, dict) and o.get("name")]
    return sorted(out, key=lambda o: o.name.lower())


def parse_describe(text: str) -> ObjectDescribe:
    data = _load(text)
    if "fields" not in data:
        raise ValueError("Response is not an sObject describe.")
    fields = []
    for f in data["fields"]:
        if not isinstance(f, dict):
            continue
        fields.append(FieldInfo(
            name=str(f.get("name", "")), label=str(f.get("label", "")), type=str(f.get("type", "")),
            length=int(f.get("length") or 0),
            required=not f.get("nillable", True) and not f.get("defaultedOnCreate", False) and bool(f.get("createable")),
            custom=bool(f.get("custom")), updateable=bool(f.get("updateable")),
            references=[str(r) for r in (f.get("referenceTo") or [])],
            picklist=[str(p.get("value")) for p in (f.get("picklistValues") or []) if isinstance(p, dict) and p.get("active", True)],
            formula=bool(f.get("calculated")),
        ))
    children = [(str(c.get("relationshipName") or ""), str(c.get("childSObject", "")), str(c.get("field", "")))
                for c in data.get("childRelationships", []) if isinstance(c, dict)]
    return ObjectDescribe(str(data.get("name", "")), str(data.get("label", "")), bool(data.get("custom")),
                          str(data.get("keyPrefix") or ""), fields, children)


def select_all(desc: ObjectDescribe, limit: int = 200) -> str:
    """A SELECT of every field (capped, since SOQL has a length limit)."""
    names = [f.name for f in desc.fields][:limit]
    return f"SELECT {', '.join(names)} FROM {desc.name}"
