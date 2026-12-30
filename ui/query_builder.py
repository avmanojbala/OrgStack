"""Visual SOQL query builder shown above the SOQL editor.

Pick an object, tick fields, add filters, choose sort/limit; the generated SOQL is written to the editor.
Object and field lists come from the active org (sObjects list + describe) through the request controller, so
nothing here touches the network or credentials directly.
"""

from __future__ import annotations

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QCompleter,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QToolButton,
    QVBoxLayout,
    QWidget,
)
from PySide6.QtGui import QIntValidator

from services import salesforce_api as sf
from services import soql_builder as sb
from services.request_service import ResponseData


class MultiSelect(QPushButton):
    """A button that opens a searchable popup of checkable items."""

    changed = Signal()

    def __init__(self, placeholder: str, parent=None) -> None:
        super().__init__(parent)
        self._placeholder = placeholder
        self.setObjectName("BuilderCombo")
        self.setStyleSheet("text-align: left;")
        self._popup = QFrame(self, Qt.WindowType.Popup)
        self._popup.setObjectName("BuilderPopup")
        self._popup.setFrameShape(QFrame.Shape.StyledPanel)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search fields…")
        self.search.setClearButtonEnabled(True)
        self.list = QListWidget()
        self.list.setMinimumHeight(220)
        all_btn, none_btn = QPushButton("Select all"), QPushButton("Clear")
        row = QHBoxLayout()
        row.addWidget(all_btn)
        row.addWidget(none_btn)
        lay = QVBoxLayout(self._popup)
        lay.addWidget(self.search)
        lay.addWidget(self.list)
        lay.addLayout(row)
        self.clicked.connect(self._open)
        self.search.textChanged.connect(self._filter)
        self.list.itemChanged.connect(self._on_change)
        all_btn.clicked.connect(lambda: self._set_all(True))
        none_btn.clicked.connect(lambda: self._set_all(False))
        self._refresh_text()

    def set_items(self, names: list[str], checked: list[str] | None = None) -> None:
        self.list.blockSignals(True)
        self.list.clear()
        want = set(checked or [])
        for n in names:
            it = QListWidgetItem(n)
            it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            it.setCheckState(Qt.CheckState.Checked if n in want else Qt.CheckState.Unchecked)
            self.list.addItem(it)
        self.list.blockSignals(False)
        self._refresh_text()

    def checked(self) -> list[str]:
        return [self.list.item(i).text() for i in range(self.list.count())
                if self.list.item(i).checkState() == Qt.CheckState.Checked]

    def _open(self) -> None:
        self._popup.setMinimumWidth(max(self.width(), 280))
        self._popup.move(self.mapToGlobal(self.rect().bottomLeft()))
        self._popup.show()
        self.search.setFocus()

    def _filter(self, text: str) -> None:
        t = text.strip().lower()
        for i in range(self.list.count()):
            self.list.item(i).setHidden(t not in self.list.item(i).text().lower())

    def _set_all(self, on: bool) -> None:
        self.list.blockSignals(True)
        for i in range(self.list.count()):
            it = self.list.item(i)
            if not it.isHidden():
                it.setCheckState(Qt.CheckState.Checked if on else Qt.CheckState.Unchecked)
        self.list.blockSignals(False)
        self._on_change()

    def _on_change(self, *_) -> None:
        self._refresh_text()
        self.changed.emit()

    def _refresh_text(self) -> None:
        c = self.checked()
        if not c:
            text = self._placeholder
        elif len(c) <= 3:
            text = ", ".join(c)
        else:
            text = f"{', '.join(c[:3])} (+{len(c) - 3})"
        self.setText(text + "  ▾")


def _label(text: str) -> QLabel:
    lab = QLabel(text)
    lab.setObjectName("BuilderLabel")
    return lab


class QueryBuilder(QWidget):
    """Emits ``query_changed(soql)`` whenever the generated query changes."""

    query_changed = Signal(str)
    message = Signal(str)  # status / validation text for the host tab

    def __init__(self, controller, tooling=lambda: False, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("QueryBuilder")
        self._controller = controller
        self._tooling = tooling
        self._types: dict[str, str] = {}
        self._filters: list[sb.Filter] = []
        self._loaded_objects = False
        self._auto_tried = False
        self._obj_owner, self._desc_owner = QObject(self), QObject(self)

        self.toggle = QToolButton()
        self.toggle.setObjectName("BuilderToggle")
        self.toggle.setCheckable(True)
        self.toggle.setChecked(True)
        self.toggle.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        self.badge = QLabel("")
        self.badge.setObjectName("BuilderBadge")
        self.reload_button = QPushButton("Reload objects")
        head = QHBoxLayout()
        head.addWidget(self.toggle)
        head.addWidget(self.badge)
        head.addStretch(1)
        head.addWidget(self.reload_button)

        self.object_box = QComboBox()
        self.object_box.setEditable(True)
        self.object_box.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.object_box.lineEdit().setPlaceholderText("Object")
        comp = QCompleter(self.object_box.model(), self.object_box)
        comp.setFilterMode(Qt.MatchFlag.MatchContains)
        comp.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self.object_box.setCompleter(comp)
        self.object_box.setCurrentIndex(-1)
        self.limit = QLineEdit()
        self.limit.setPlaceholderText("Max Records")
        self.limit.setValidator(QIntValidator(1, 2_000_000_000, self))
        self.fields = MultiSelect("Fields")
        self.sort_box = QComboBox()
        self.direction = QComboBox()
        self.direction.addItem("A to Z", False)
        self.direction.addItem("Z to A", True)
        self.nulls = QComboBox()
        self.nulls.addItem("Nulls First", True)
        self.nulls.addItem("Nulls Last", False)
        self.filter_field = QComboBox()
        self.filter_field.setEditable(True)
        self.filter_field.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.filter_field.lineEdit().setPlaceholderText("Filter by")
        self.filter_field.setCurrentIndex(-1)
        self.operator = QComboBox()
        self.operator.addItems(sb.OPERATORS)
        self.value = QLineEdit()
        self.value.setPlaceholderText("Value")
        self.add_button = QPushButton("+ Add")
        self.add_button.setObjectName("BuilderAdd")
        self.logic = QComboBox()
        self.logic.addItem("Match ALL (AND)", False)
        self.logic.addItem("Match ANY (OR)", True)
        self.chips = QVBoxLayout()
        self.chips.setSpacing(2)

        grid = QGridLayout()
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(6)
        grid.addWidget(self.object_box, 0, 0, 1, 2)
        grid.addWidget(self.limit, 0, 2)
        grid.addWidget(self.fields, 1, 0, 1, 2)
        grid.addWidget(self.sort_box, 1, 2)
        grid.addWidget(self.direction, 1, 3)
        grid.addWidget(self.nulls, 1, 4)
        grid.addWidget(self.filter_field, 2, 0, 1, 2)
        grid.addWidget(self.operator, 2, 2)
        grid.addWidget(self.value, 2, 3, 1, 2)
        grid.addWidget(self.add_button, 2, 5)
        grid.setColumnStretch(0, 2)
        grid.setColumnStretch(1, 1)
        grid.setColumnStretch(2, 2)
        grid.setColumnStretch(3, 1)
        grid.setColumnStretch(4, 1)

        self.body = QWidget()
        bl = QVBoxLayout(self.body)
        bl.setContentsMargins(0, 0, 0, 0)
        bl.addLayout(grid)
        bl.addLayout(self.chips)
        bl.addWidget(self.logic, 0, Qt.AlignmentFlag.AlignLeft)
        self.logic.hide()

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addLayout(head)
        outer.addWidget(self.body)

        self.toggle.toggled.connect(self._set_open)
        self.reload_button.clicked.connect(self.load_objects)
        self.object_box.activated.connect(lambda _i: self._object_picked())
        self.object_box.lineEdit().editingFinished.connect(self._object_typed)
        self.fields.changed.connect(self._emit)
        self.sort_box.currentIndexChanged.connect(self._emit)
        self.direction.currentIndexChanged.connect(self._emit)
        self.nulls.currentIndexChanged.connect(self._emit)
        self.limit.editingFinished.connect(self._emit)
        self.logic.currentIndexChanged.connect(self._emit)
        self.add_button.clicked.connect(self.add_filter)
        self.value.returnPressed.connect(self.add_filter)
        self.operator.currentTextChanged.connect(lambda t: self.value.setEnabled(t not in sb.NO_VALUE_OPS))
        self.body.setVisible(True)
        self.toggle.setText("▾ QUERY BUILDER")

    def showEvent(self, event) -> None:  # noqa: N802 - Qt override
        super().showEvent(event)
        if not self._loaded_objects and not self._auto_tried and self.toggle.isChecked():
            self._auto_tried = True  # one automatic attempt per tab; "Reload objects" retries
            self.load_objects()

    def reset_for_mode(self) -> None:
        """Tooling API toggled: the object list differs, so reload it and forget the described object."""
        self._described = ""
        self._loaded_objects = False
        if self.isVisible():
            self.load_objects()

    # -- open/close ----------------------------------------------------------------
    def _set_open(self, on: bool) -> None:
        self.body.setVisible(on)
        self.toggle.setText(("▾ " if on else "▸ ") + "QUERY BUILDER")
        if on and not self._loaded_objects:
            self.load_objects()

    # -- loading from the org -------------------------------------------------------
    def _base(self) -> str:
        return "/services/data/{{api_version}}" + ("/tooling" if self._tooling() else "")

    def load_objects(self) -> None:
        spec = sf.endpoint_spec("GET", f"{self._base()}/sobjects")
        self.badge.setText("loading objects…")
        self._controller.run_spec(self._obj_owner, spec, self._objects_loaded, self._load_failed)

    def _load_failed(self, msg: str) -> None:
        self.badge.setText("objects unavailable")
        self.message.emit(f"Query builder: {msg}")

    def _objects_loaded(self, resp: ResponseData) -> None:
        try:
            names = sb.parse_sobjects(resp.text())
        except (ValueError, KeyError, TypeError):
            self._load_failed(sf.api_error_message(resp.text(), resp.status_code))
            return
        self._loaded_objects = True
        current = self.object_box.currentText()
        self.object_box.blockSignals(True)
        self.object_box.clear()
        self.object_box.addItems(names)
        self.object_box.setCurrentIndex(-1)
        self.object_box.setEditText(current)
        self.object_box.blockSignals(False)
        self.badge.setText(f"{len(names)} objects")

    def _object_typed(self) -> None:
        if self.object_box.currentText().strip() and self.object_box.currentText() != getattr(self, "_described", ""):
            self._object_picked()

    def _object_picked(self) -> None:
        name = self.object_box.currentText().strip()
        if not name or name == getattr(self, "_described", None):
            return
        try:
            sb.check_ident(name, "object")
        except ValueError as exc:
            self.message.emit(str(exc))
            return
        self._described = name
        spec = sf.endpoint_spec("GET", f"{self._base()}/sobjects/{name}/describe")
        self.message.emit(f"Loading fields for {name}…")
        self._controller.cancel_owner(self._desc_owner)
        self._controller.run_spec(self._desc_owner, spec, lambda r, n=name: self._fields_loaded(n, r),
                                  self._load_failed)

    def _fields_loaded(self, obj: str, resp: ResponseData) -> None:
        if obj != self.object_box.currentText().strip():
            return
        try:
            infos = sb.parse_fields(resp.text())
        except (ValueError, KeyError, TypeError):
            self._load_failed(sf.api_error_message(resp.text(), resp.status_code))
            return
        self._types = {f.name: f.type for f in infos}
        self.fields.set_items([f.name for f in infos], ["Id"] if any(f.name == "Id" for f in infos) else [])
        for box, names in ((self.sort_box, [f.name for f in infos if f.sortable]),
                           (self.filter_field, [f.name for f in infos if f.filterable])):
            box.blockSignals(True)
            box.clear()
            box.addItems(names)
            box.setCurrentIndex(-1)
            box.blockSignals(False)
        self.sort_box.setPlaceholderText("Sort by")
        self._filters.clear()
        self._render_chips()
        self.message.emit(f"{obj}: {len(infos)} fields loaded.")
        self._emit()

    # -- filters -------------------------------------------------------------------
    def add_filter(self) -> None:
        name = self.filter_field.currentText().strip()
        if not name:
            return
        f = sb.Filter(name, self.operator.currentText(), self.value.text(), self._types.get(name, "string"))
        try:
            sb.condition(f)  # validate before accepting
        except ValueError as exc:
            self.message.emit(str(exc))
            return
        self._filters.append(f)
        self.value.clear()
        self._render_chips()
        self._emit()

    def _remove_filter(self, idx: int) -> None:
        if 0 <= idx < len(self._filters):
            del self._filters[idx]
            self._render_chips()
            self._emit()

    def _render_chips(self) -> None:
        while self.chips.count():
            item = self.chips.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        for i, f in enumerate(self._filters):
            row = QWidget()
            h = QHBoxLayout(row)
            h.setContentsMargins(0, 0, 0, 0)
            lab = QLabel(f.describe())
            lab.setObjectName("BuilderChip")
            x = QToolButton()
            x.setText("✕")
            x.setToolTip("Remove filter")
            x.clicked.connect(lambda _=False, n=i: self._remove_filter(n))
            h.addWidget(lab)
            h.addWidget(x)
            h.addStretch(1)
            self.chips.addWidget(row)
        self.logic.setVisible(len(self._filters) > 1)

    # -- generation ----------------------------------------------------------------
    def spec(self) -> sb.QuerySpec:
        limit = self.limit.text().strip()
        return sb.QuerySpec(
            sobject=self.object_box.currentText().strip(),
            fields=self.fields.checked(),
            filters=list(self._filters),
            match_any=bool(self.logic.currentData()),
            order_by=self.sort_box.currentText().strip(),
            descending=bool(self.direction.currentData()),
            nulls_first=bool(self.nulls.currentData()),
            limit=int(limit) if limit else None,
        )

    def _emit(self, *_) -> None:
        if not self.object_box.currentText().strip():
            return
        try:
            self.query_changed.emit(sb.build(self.spec()))
        except ValueError as exc:
            self.message.emit(str(exc))
