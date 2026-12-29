"""Command registry: one place that knows every user-invocable action.

Menus, keyboard shortcuts and (later) the command palette all draw from here so they never drift apart.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import QWidget


@dataclass
class Command:
    id: str
    title: str
    category: str = "General"
    shortcut: str | QKeySequence.StandardKey | None = None
    callback: Callable[[], None] | None = None
    enabled: Callable[[], bool] | None = None

    def run(self) -> None:
        if self.callback is not None and (self.enabled is None or self.enabled()):
            self.callback()


class CommandRegistry:
    def __init__(self) -> None:
        self._commands: dict[str, Command] = {}

    def register(self, command: Command) -> Command:
        if command.id in self._commands:
            raise ValueError(f"Duplicate command id: {command.id}")
        self._commands[command.id] = command
        return command

    def get(self, command_id: str) -> Command | None:
        return self._commands.get(command_id)

    def all(self) -> list[Command]:
        return list(self._commands.values())

    def run(self, command_id: str) -> bool:
        command = self.get(command_id)
        if command is None:
            return False
        command.run()
        return True

    def search(self, text: str) -> list[Command]:
        """Case-insensitive subsequence match on title/category; best (prefix) matches first."""
        needle = text.strip().lower()
        if not needle:
            return self.all()
        scored: list[tuple[int, Command]] = []
        for c in self._commands.values():
            hay = f"{c.category} {c.title}".lower()
            if needle in hay:
                scored.append((0 if c.title.lower().startswith(needle) else 1, c))
                continue
            it = iter(hay)
            if all(ch in it for ch in needle):
                scored.append((2, c))
        return [c for _, c in sorted(scored, key=lambda t: t[0])]

    def make_action(self, command: Command, parent: QWidget) -> QAction:
        action = QAction(command.title, parent)
        if command.shortcut is not None:
            action.setShortcut(QKeySequence(command.shortcut))
        action.triggered.connect(lambda _=False, c=command: c.run())
        return action
