"""Command-palette provider: turns a query into result rows. Pure logic, no widgets.

Prefix modes: (none) everything, ``>`` commands, ``@`` orgs, ``/`` saved requests,
``#`` history, ``?`` help. Rows carry names/URLs only, never headers, tokens or bodies.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from app.commands import CommandRegistry
from services.collection_service import REQUEST

MODES = {">": "Commands", "@": "Switch org", "/": "Saved requests", "#": "History", "?": "Help"}
MAX_ROWS = 50


@dataclass
class PaletteResult:
    label: str
    detail: str
    kind: str  # command | org | request | history | help
    run: Callable[[], None] | None = None
    enabled: bool = True


class PaletteProvider:
    def __init__(self, registry: CommandRegistry, orgs, collections, history,
                 open_saved: Callable[[int], None], open_history: Callable[[int], None]) -> None:
        self._registry = registry
        self._orgs = orgs
        self._collections = collections
        self._history = history
        self._open_saved = open_saved
        self._open_history = open_history

    @staticmethod
    def split(query: str) -> tuple[str, str]:
        q = query.lstrip()
        if q and q[0] in MODES:
            return q[0], q[1:].strip()
        return "", q.strip()

    def results(self, query: str) -> list[PaletteResult]:
        mode, text = self.split(query)
        if mode == "?":
            return [PaletteResult(f"{p}  {name}", "type this prefix to filter", "help") for p, name in MODES.items() if p != "?"]
        if mode == ">":
            return self._commands(text)[:MAX_ROWS]
        if mode == "@":
            return self._org_rows(text)[:MAX_ROWS]
        if mode == "/":
            return self._requests(text)[:MAX_ROWS]
        if mode == "#":
            return self._history_rows(text)[:MAX_ROWS]
        rows = self._commands(text) + self._org_rows(text) + self._requests(text)
        if text:
            rows += self._history_rows(text)[:5]
        return rows[:MAX_ROWS]

    def _commands(self, text: str) -> list[PaletteResult]:
        out = []
        for c in self._registry.search(text):
            if c.id == "palette.open" or c.callback is None:
                continue
            ok = c.enabled is None or bool(c.enabled())
            sc = c.shortcut if isinstance(c.shortcut, str) else ""
            out.append(PaletteResult(c.title, f"{c.category}  {sc}".strip(), "command", c.run, ok))
        return out

    def _org_rows(self, text: str) -> list[PaletteResult]:
        needle = text.lower()
        out = []
        for o in self._orgs.list_orgs():
            if needle and needle not in o.name.lower():
                continue
            out.append(PaletteResult(f"Switch to {o.name}", "Org", "org", lambda i=o.id: self._orgs.set_active(i)))
        return out

    def _requests(self, text: str) -> list[PaletteResult]:
        needle = text.lower()
        out = []
        for it in self._collections.items():
            if it.kind != REQUEST or (needle and needle not in it.name.lower()):
                continue
            out.append(PaletteResult(it.name, f"{it.method}  saved request", "request", lambda i=it.id: self._open_saved(i)))
        return out

    def _history_rows(self, text: str) -> list[PaletteResult]:
        return [
            PaletteResult(f"{h.method} {h.url}", f"history  {h.status if h.status is not None else ''}".strip(),
                          "history", lambda i=h.id: self._open_history(i))
            for h in self._history.list(search=text, limit=MAX_ROWS)
        ]
