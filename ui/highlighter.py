"""Lightweight regex syntax highlighting for JSON and XML response bodies."""

from __future__ import annotations

import re

from PySide6.QtGui import QColor, QFont, QSyntaxHighlighter, QTextCharFormat, QTextDocument

from app.themes import fg
from services.response_format import JSON, XML


def _fmt(color: str, bold: bool = False) -> tuple[str, bool]:
    return (color, bold)  # turned into a real format when drawn, so the colour follows Light/Dark


def _realise(spec: tuple[str, bool]) -> QTextCharFormat:
    f = QTextCharFormat()
    f.setForeground(QColor(fg(spec[0], 3.5)))
    if spec[1]:
        f.setFontWeight(QFont.Weight.Bold)
    return f


_JSON_RULES = [
    (re.compile(r'"(?:[^"\\]|\\.)*"'), _fmt("#a5d6a7")),                 # strings
    (re.compile(r'"(?:[^"\\]|\\.)*"(?=\s*:)'), _fmt("#82aaff")),         # keys (overrides strings)
    (re.compile(r"-?\b\d+(?:\.\d+)?(?:[eE][+-]?\d+)?\b"), _fmt("#f78c6c")),
    (re.compile(r"\b(?:true|false|null)\b"), _fmt("#c792ea", True)),
]
_XML_RULES = [
    (re.compile(r"</?[\w:.-]+"), _fmt("#82aaff")),
    (re.compile(r"/?>"), _fmt("#82aaff")),
    (re.compile(r"\b[\w:.-]+(?==)"), _fmt("#ffcb6b")),
    (re.compile(r'"[^"]*"|\'[^\']*\''), _fmt("#a5d6a7")),
    (re.compile(r"<!--.*?-->"), _fmt("#6b7280")),
]


class BodyHighlighter(QSyntaxHighlighter):
    """Single-line rules only (the pretty printer puts one token group per line)."""

    def __init__(self, document: QTextDocument) -> None:
        super().__init__(document)
        self._rules: list = []

    def set_kind(self, kind: str | None) -> None:
        self._rules = _JSON_RULES if kind == JSON else _XML_RULES if kind == XML else []
        self.rehighlight()

    def highlightBlock(self, text: str) -> None:
        for pattern, fmt in self._rules:
            for m in pattern.finditer(text):
                self.setFormat(m.start(), m.end() - m.start(), _realise(fmt))


_SOQL_KEYWORDS = (
    "SELECT FROM WHERE AND OR NOT IN LIKE ORDER BY GROUP HAVING LIMIT OFFSET ASC DESC NULLS FIRST LAST "
    "TYPEOF WHEN THEN ELSE END USING SCOPE WITH SECURITY_ENFORCED FOR VIEW REFERENCE UPDATE ALL ROWS "
    "INCLUDES EXCLUDES TRUE FALSE NULL"
).split()
_SOQL_RULES = [
    (re.compile(r"\b(?:%s)\b" % "|".join(_SOQL_KEYWORDS), re.I), _fmt("#c792ea", True)),
    (re.compile(r"\b(?:COUNT|COUNT_DISTINCT|SUM|AVG|MIN|MAX|FORMAT|TOLABEL|CALENDAR_\w+|FISCAL_\w+|DAY_\w+)\b(?=\s*\()", re.I),
     _fmt("#82aaff")),
    (re.compile(r"\b(?:TODAY|YESTERDAY|TOMORROW|LAST_\w+|THIS_\w+|NEXT_\w+)\b"), _fmt("#ffcb6b")),
    (re.compile(r"-?\b\d+(?:\.\d+)?\b"), _fmt("#f78c6c")),
    (re.compile(r"'(?:[^'\\]|\\.)*'"), _fmt("#a5d6a7")),
    (re.compile(r"\{\{[^}]*\}\}"), _fmt("#ffcb6b", True)),
]


class SoqlHighlighter(QSyntaxHighlighter):
    def __init__(self, document: QTextDocument) -> None:
        super().__init__(document)

    def highlightBlock(self, text: str) -> None:
        for pattern, fmt in _SOQL_RULES:
            for m in pattern.finditer(text):
                self.setFormat(m.start(), m.end() - m.start(), _realise(fmt))
