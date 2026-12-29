"""Cmd/Ctrl+K command palette dialog."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QLineEdit, QListWidget, QListWidgetItem, QVBoxLayout, QWidget

from app.palette import PaletteProvider, PaletteResult


class PaletteDialog(QDialog):
    def __init__(self, provider: PaletteProvider, parent: QWidget | None = None) -> None:
        super().__init__(parent, Qt.WindowType.Dialog | Qt.WindowType.FramelessWindowHint)
        self.setObjectName("CommandPalette")
        self.setModal(True)
        self.resize(620, 380)
        self._provider = provider
        self._rows: list[PaletteResult] = []
        self.input = QLineEdit()
        self.input.setPlaceholderText("Search…   > commands   @ orgs   / requests   # history   ? help")
        self.list = QListWidget()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 8, 8, 8)
        lay.addWidget(self.input)
        lay.addWidget(self.list)
        self.input.textChanged.connect(self.refresh)
        self.input.installEventFilter(self)
        self.list.itemActivated.connect(lambda _i: self.run_selected())
        self.refresh()

    def refresh(self) -> None:
        self._rows = self._provider.results(self.input.text())
        self.list.clear()
        for r in self._rows:
            item = QListWidgetItem(f"{r.label}    {r.detail}" if r.detail else r.label)
            if not r.enabled or r.run is None:
                item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEnabled)
            self.list.addItem(item)
        for n in range(self.list.count()):
            if self.list.item(n).flags() & Qt.ItemFlag.ItemIsEnabled:
                self.list.setCurrentRow(n)
                break

    def step_selection(self, step: int) -> None:
        n = self.list.count()
        row = self.list.currentRow()
        for _ in range(n):
            row = (row + step) % n
            if self.list.item(row).flags() & Qt.ItemFlag.ItemIsEnabled:
                self.list.setCurrentRow(row)
                return

    def run_selected(self) -> bool:
        row = self.list.currentRow()
        if not 0 <= row < len(self._rows):
            return False
        r = self._rows[row]
        if r.run is None or not r.enabled:
            return False
        self.accept()
        r.run()
        return True

    def eventFilter(self, obj, ev):  # noqa: N802
        if obj is self.input and ev.type() == ev.Type.KeyPress:
            k = ev.key()
            if k == Qt.Key.Key_Down:
                self.step_selection(1); return True
            if k == Qt.Key.Key_Up:
                self.step_selection(-1); return True
            if k in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                self.run_selected(); return True
        return super().eventFilter(obj, ev)

    def showEvent(self, e) -> None:  # noqa: N802
        super().showEvent(e)
        self.input.setFocus()
        p = self.parentWidget()
        if p is not None:
            g = p.geometry()
            QDialog.move(self, p.mapToGlobal(p.rect().topLeft()).x() + (g.width() - self.width()) // 2,
                         p.mapToGlobal(p.rect().topLeft()).y() + 80)
