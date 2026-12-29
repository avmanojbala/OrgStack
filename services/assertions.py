"""Declarative request helpers: pre-request variable setters and response assertions.

Nothing here executes code. Each line is parsed by a small fixed grammar; unknown lines are
reported as failures instead of being run.

Pre-request (one per line)::   name = value        (``#`` starts a comment)
Tests (one per line)::
    status == 200            status in 200-299       time < 800        size < 100000
    header Content-Type contains json                header X-Id exists
    body contains "totalSize"                        body not contains error
    json records[0].Name == "Acme"                   json totalSize >= 1       json done == true
"""

from __future__ import annotations

import json
import operator
import re
from dataclasses import dataclass

from services.request_service import ResponseData

# Built-ins come from the active org and must not be overridden by a request's own lines.
PROTECTED_VARS = {"instance_url", "access_token", "api_version", "login_url", "org_name"}
_NAME = re.compile(r"^[A-Za-z_][\w.\-]*$")
_OPS = {"==": operator.eq, "!=": operator.ne, "<": operator.lt, "<=": operator.le, ">": operator.gt, ">=": operator.ge}
_OP_RE = r"(==|!=|<=|>=|<|>)"


def _lines(text: str):
    for raw in (text or "").splitlines():
        line = raw.strip()
        if line and not line.startswith("#"):
            yield line


def parse_pre_request(text: str) -> dict[str, str]:
    """``name = value`` lines -> variables. Invalid names and protected built-ins are skipped."""
    out: dict[str, str] = {}
    for line in _lines(text):
        name, sep, value = line.partition("=")
        name = name.strip()
        if sep and _NAME.match(name) and name not in PROTECTED_VARS:
            out[name] = value.strip()
    return out


@dataclass
class TestResult:
    __test__ = False  # not a pytest class
    line: str
    passed: bool
    detail: str


def _literal(text: str):
    text = text.strip()
    try:
        return json.loads(text)
    except ValueError:
        return text.strip("'\"")


def _json_path(data, path: str):
    """Resolve ``a.b[0].c``; raises KeyError/IndexError/TypeError when missing."""
    node = data
    for key, idx in re.findall(r"([^.\[\]]+)|\[(\d+)\]", path):
        node = node[int(idx)] if idx != "" else node[key]
    return node


def _compare(op: str, actual, expected) -> bool:
    try:
        return _OPS[op](actual, expected)
    except TypeError:
        return False


def _check(line: str, resp: ResponseData) -> TestResult:
    m = re.match(rf"^(status|time|size)\s*{_OP_RE}\s*(-?\d+(?:\.\d+)?)$", line, re.I)
    if m:
        what, op, num = m.group(1).lower(), m.group(2), float(m.group(3))
        actual = {"status": resp.status_code, "time": resp.elapsed_ms, "size": resp.size}[what]
        return TestResult(line, _compare(op, actual, num), f"{what} was {actual:.0f}" if what != "status" else f"status was {actual}")
    m = re.match(r"^status\s+in\s+(\d+)\s*-\s*(\d+)$", line, re.I)
    if m:
        lo, hi = int(m.group(1)), int(m.group(2))
        return TestResult(line, lo <= resp.status_code <= hi, f"status was {resp.status_code}")
    m = re.match(r"^header\s+(\S+)\s+(exists|contains|==)\s*(.*)$", line, re.I)
    if m:
        name, op, arg = m.group(1).lower(), m.group(2).lower(), m.group(3).strip().strip("'\"")
        values = [v for k, v in resp.headers if k.lower() == name]
        if op == "exists":
            return TestResult(line, bool(values), "present" if values else "header missing")
        if not values:
            return TestResult(line, False, "header missing")
        ok = any(arg.lower() in v.lower() for v in values) if op == "contains" else any(v == arg for v in values)
        return TestResult(line, ok, f"value was {values[0][:60]!r}")
    m = re.match(r"^body\s+(not\s+)?contains\s+(.+)$", line, re.I)
    if m:
        needle = m.group(2).strip().strip("'\"")
        found = needle in resp.text()
        return TestResult(line, found != bool(m.group(1)), "found" if found else "not found")
    m = re.match(rf"^json\s+(\S+?)\s*(?:{_OP_RE}\s*(.+)|\s(exists)|\s(contains)\s+(.+))$", line, re.I)
    if m:
        path = m.group(1)
        try:
            data = json.loads(resp.text())
        except ValueError:
            return TestResult(line, False, "response is not JSON")
        try:
            actual = _json_path(data, path)
        except (KeyError, IndexError, TypeError):
            return TestResult(line, m.group(4) is None and False, "path not found")
        if m.group(4):
            return TestResult(line, True, "present")
        if m.group(5) is not None:
            needle = _literal(m.group(5))
            ok = needle in actual if isinstance(actual, (list, str)) and not isinstance(needle, bool) else False
            return TestResult(line, ok, f"value was {str(actual)[:60]!r}")
        return TestResult(line, _compare(m.group(2), actual, _literal(m.group(3))), f"value was {str(actual)[:60]!r}")
    return TestResult(line, False, "Unrecognised assertion")


def run_tests(text: str, resp: ResponseData) -> list[TestResult]:
    return [_check(line, resp) for line in _lines(text)]
