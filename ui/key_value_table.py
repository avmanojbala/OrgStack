"""Reusable editable key/value table (query params, headers, form bodies)."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QAbstractItemView, QHeaderView, QTableWidget, QTableWidgetItem

_COLUMNS = ("", "Key", "Value", "Description")


class KeyValueTable(QTableWidget):
    """Table with an enable checkbox per row and an always-present blank row."""

    changed = Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(0, len(_COLUMNS), parent)
        self.setHorizontalHeaderLabels(_COLUMNS)
        self.verticalHeader().setVisible(False)
        self.setShowGrid(True)
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectItems)
        header = self.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self.setColumnWidth(0, 32)
        self._add_row()
        self.itemChanged.connect(self._on_item_changed)

    # -- public API -------------------------------------------------------
    def rows(self) -> list[tuple[bool, str, str]]:
        """Return (enabled, key, value) for every non-blank row."""
        result: list[tuple[bool, str, str]] = []
        for r in range(self.rowCount()):
            key = self._text(r, 1)
            value = self._text(r, 2)
            if not key and not value:
                continue
            enabled = self.item(r, 0).checkState() == Qt.CheckState.Checked
            result.append((enabled, key, value))
        return result

    def set_rows(self, rows: list[tuple[bool, str, str]]) -> None:
        """Replace all rows (used when loading a saved request)."""
        self.blockSignals(True)
        self.setRowCount(0)
        self.blockSignals(False)
        for enabled, key, value in rows:
            self._add_row()
            r = self.rowCount() - 1
            self.item(r, 0).setCheckState(Qt.CheckState.Checked if enabled else Qt.CheckState.Unchecked)
            self.blockSignals(True)
            self.item(r, 1).setText(key)
            self.item(r, 2).setText(value)
            self.blockSignals(False)
        self._add_row()  # trailing blank row
        self.changed.emit()

    # -- internals --------------------------------------------------------
    def _text(self, row: int, col: int) -> str:
        item = self.item(row, col)
        return item.text().strip() if item else ""

    def _add_row(self) -> None:
        self.blockSignals(True)
        row = self.rowCount()
        self.insertRow(row)
        check = QTableWidgetItem()
        check.setFlags(Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled)
        check.setCheckState(Qt.CheckState.Checked)
        self.setItem(row, 0, check)
        for col in (1, 2, 3):
            self.setItem(row, col, QTableWidgetItem(""))
        self.blockSignals(False)

    def _on_item_changed(self, item: QTableWidgetItem) -> None:
        last = self.rowCount() - 1
        if item.row() == last and item.column() > 0 and item.text().strip():
            self._add_row()
        self.changed.emit()
