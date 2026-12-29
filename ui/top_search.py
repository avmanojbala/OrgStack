"""Top-bar search box. Plain text searches requests/orgs/history; typing ``>`` at the
start turns it into the command palette (``@`` orgs, ``/`` requests, ``#`` history)."""

from __future__ import annotations

from typing import Callable

from PySide6.QtCore import QEvent, Qt
from PySide6.QtWidgets import QLineEdit, QListWidget, QListWidgetItem, QWidget

from app.palette import PaletteProvider, PaletteResult

_PLACEHOLDER = "Search requests, orgs…   type  >  for commands"
_MAX_VISIBLE = 9


class TopSearch(QLineEdit):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("TopSearch")
        self.setPlaceholderText(_PLACEHOLDER)
        self.setClearButtonEnabled(True)
        self.setMinimumWidth(150)
        self.setMaximumWidth(520)
        self.setToolTip("Search (Ctrl+K).  > commands   @ orgs   / requests   # history   ? help")
        self._factory: Callable[[], PaletteProvider] | None = None
        self._rows: list[PaletteResult] = []
        self._popup: QListWidget | None = None
        self.textChanged.connect(self._on_text)

    # -- wiring ---------------------------------------------------------------
    def set_provider_factory(self, factory: Callable[[], PaletteProvider]) -> None:
        self._factory = factory

    def focus_commands(self) -> None:
        """Ctrl+K: focus the bar in command mode."""
        self.setFocus()
        self.setText(">")
        self.deselect()

    # -- popup ----------------------------------------------------------------
    def _ensure_popup(self) -> QListWidget:
        if self._popup is None:
            pop = QListWidget(self.window())
            pop.setObjectName("TopSearchPopup")
            pop.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            pop.itemClicked.connect(lambda _i: self.run_selected())
            pop.hide()
            self._popup = pop
        return self._popup

    @property
    def popup(self) -> QListWidget:
        return self._ensure_popup()

    def _on_text(self, text: str) -> None:
        command_mode = text.lstrip()[:1] in (">", "@", "/", "#", "?")
        self.setProperty("mode", "command" if command_mode else "search")
        self.style().unpolish(self)
        self.style().polish(self)
        if not text.strip() or self._factory is None:
            self._hide_popup()
            return
        self._rows = self._factory().results(text)
        pop = self.popup
        pop.clear()
        for r in self._rows:
            item = QListWidgetItem(f"{r.label}      {r.detail}" if r.detail else r.label)
            if not r.enabled or r.run is None:
                item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEnabled)
            pop.addItem(item)
        if not self._rows:
            item = QListWidgetItem("No results")
            item.setFlags(Qt.ItemFlag.NoItemFlags)
            pop.addItem(item)
        for n in range(pop.count()):
            if pop.item(n).flags() & Qt.ItemFlag.ItemIsEnabled:
                pop.setCurrentRow(n)
                break
        self._place_popup()

    def _place_popup(self) -> None:
        pop = self.popup
        win = self.window()
        top_left = self.mapTo(win, self.rect().bottomLeft())
        rows = min(max(pop.count(), 1), _MAX_VISIBLE)
        pop.setGeometry(top_left.x(), top_left.y() + 4, max(self.width(), 420), rows * 30 + 8)
        pop.raise_()
        pop.show()

    def _hide_popup(self) -> None:
        if self._popup is not None:
            self._popup.hide()

    # -- actions --------------------------------------------------------------
    def step_selection(self, step: int) -> None:
        pop = self.popup
        n = pop.count()
        row = pop.currentRow()
        for _ in range(n):
            row = (row + step) % n
            if pop.item(row).flags() & Qt.ItemFlag.ItemIsEnabled:
                pop.setCurrentRow(row)
                return

    def run_selected(self) -> bool:
        row = self.popup.currentRow()
        if not 0 <= row < len(self._rows):
            return False
        r = self._rows[row]
        if r.run is None or not r.enabled:
            return False
        self.clear()
        self._hide_popup()
        self.clearFocus()
        r.run()
        return True

    # -- events ---------------------------------------------------------------
    def keyPressEvent(self, e) -> None:  # noqa: N802
        k = e.key()
        if self._popup is not None and self._popup.isVisible():
            if k == Qt.Key.Key_Down:
                self.step_selection(1); return
            if k == Qt.Key.Key_Up:
                self.step_selection(-1); return
            if k in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                self.run_selected(); return
        if k == Qt.Key.Key_Escape:
            self.clear()
            self._hide_popup()
            self.clearFocus()
            return
        super().keyPressEvent(e)

    def focusOutEvent(self, e) -> None:  # noqa: N802
        super().focusOutEvent(e)
        self._hide_popup()

    def focusInEvent(self, e) -> None:  # noqa: N802
        super().focusInEvent(e)
        if self.text().strip():
            self._on_text(self.text())

    def event(self, e) -> bool:  # keep popup aligned when the window resizes
        if e.type() in (QEvent.Type.Resize, QEvent.Type.Move) and self._popup is not None and self._popup.isVisible():
            self._place_popup()
        return super().event(e)
