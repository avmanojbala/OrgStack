"""Settings sidebar panel: a few real preferences plus read-only security/info facts."""

from __future__ import annotations

from PySide6.QtCore import QSettings, Qt
from PySide6.QtGui import QColor, QFont, QIcon, QPixmap
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QColorDialog, QComboBox, QFontComboBox, QHBoxLayout, QInputDialog, QLabel,
    QLineEdit, QPushButton, QScrollArea, QSpinBox, QVBoxLayout, QWidget,
)

from app.config import APP_VERSION
from app.theme import apply_theme
from app.themes import (
    MODE_KEY, MODES, get_mode, set_mode,
    CUSTOM, CUSTOM_FIELDS, CUSTOM_KEY, DEFAULT_CUSTOM, DEFAULT_THEME, FONT_KEY, FONT_SIZE_KEY, PRESETS, THEME_KEY, export_code,
    get_custom, get_font, is_hex, normalise, parse_code, random_custom, set_custom, set_font,
)

RESTORE_KEY = "general/restore_session"


def restore_enabled(settings: QSettings) -> bool:
    return str(settings.value(RESTORE_KEY, "true")).lower() != "false"


class SettingsPanel(QWidget):
    def __init__(self, settings: QSettings, db_path: str = "", persist: bool = True, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._settings = settings
        title = QLabel("Settings")
        title.setObjectName("PanelTitle")
        self.restore_box = QCheckBox("Reopen my tabs on start")
        self.restore_box.setChecked(restore_enabled(settings))
        self.restore_box.setEnabled(persist)
        self.restore_box.toggled.connect(lambda on: self._settings.setValue(RESTORE_KEY, "true" if on else "false"))
        theme_title = QLabel("Appearance")
        theme_title.setObjectName("PanelTitle")
        mode_label = QLabel("Colour mode")
        mode_label.setObjectName("PanelHint")
        self.mode_combo = QComboBox()
        self.mode_combo.addItems(list(MODES))
        self.mode_combo.setCurrentText(get_mode())
        self.mode_combo.currentTextChanged.connect(self._on_mode)
        self.theme_combo = QComboBox()
        for name, colours in PRESETS.items():
            self.theme_combo.addItem(name)
            # colour chip: the preset's accent slot, shown beside the name
            from PySide6.QtGui import QColor, QIcon, QPixmap

            chip = QPixmap(14, 14)
            chip.fill(QColor(colours[6]))
            self.theme_combo.setItemIcon(self.theme_combo.count() - 1, QIcon(chip))
        saved = normalise(settings.value(THEME_KEY, DEFAULT_THEME))
        self.theme_combo.setCurrentText(saved)
        self._persist = persist
        self.theme_combo.currentTextChanged.connect(self._on_theme)
        theme_hint = QLabel(
            "Pick a colour theme; it applies immediately. System follows your computer's Light/Dark setting. "
            "Custom always uses your own colours."
        )
        theme_hint.setObjectName("PanelHint")
        theme_hint.setWordWrap(True)
        facts = QLabel(
            f"OrgStack v{APP_VERSION}\n"
            "TLS certificate verification: always on\n"
            "Secrets: stored in the OS keychain\n"
            "Access tokens: kept in memory only"
            + (f"\nData file: {db_path}" if db_path else "")
        )
        facts.setObjectName("PanelHint")
        facts.setWordWrap(True)
        facts.setMinimumWidth(0)

        # -- custom colours -------------------------------------------------------
        custom_title = QLabel("Custom theme colours")
        custom_title.setObjectName("PanelTitle")
        custom_hint = QLabel("Change any colour; the whole app updates live. Text is kept readable automatically.")
        custom_hint.setObjectName("PanelHint")
        custom_hint.setWordWrap(True)
        self._swatches: dict[str, QPushButton] = {}
        self._hex_edits: dict[str, QLineEdit] = {}
        rows = []
        for key, label in CUSTOM_FIELDS:
            row = QHBoxLayout()
            row.setSpacing(8)
            name = QLabel(label)
            name.setMinimumWidth(96)
            name.setWordWrap(False)
            swatch = QPushButton()
            swatch.setFixedSize(34, 24)
            swatch.setToolTip(f"Pick {label.lower()} colour")
            swatch.clicked.connect(lambda _=False, k=key: self._pick(k))
            edit = QLineEdit()
            edit.setMaxLength(7)
            edit.setFixedWidth(84)
            edit.editingFinished.connect(lambda k=key: self._hex_typed(k))
            self._swatches[key], self._hex_edits[key] = swatch, edit
            row.addWidget(name)
            row.addWidget(swatch)
            row.addWidget(edit)
            row.addStretch(1)
            rows.append(row)
        self.surprise_btn = QPushButton("Surprise me")
        self.surprise_btn.clicked.connect(lambda: self._set_custom(random_custom()))
        self.share_btn = QPushButton("Share")
        self.share_btn.setToolTip("Copy this theme as a short code")
        self.share_btn.clicked.connect(self._share)
        self.import_btn = QPushButton("Import")
        self.import_btn.setToolTip("Paste a theme code")
        self.import_btn.clicked.connect(self._import)
        self.reset_btn = QPushButton("Reset")
        self.reset_btn.clicked.connect(lambda: self._set_custom(dict(DEFAULT_CUSTOM)))
        buttons = QVBoxLayout()
        for pair in ((self.share_btn, self.import_btn), (self.surprise_btn, self.reset_btn)):
            line = QHBoxLayout()
            for b_ in pair:
                line.addWidget(b_)
            line.addStretch(1)
            buttons.addLayout(line)
        self.custom_status = QLabel("")
        self.custom_status.setObjectName("PanelHint")
        self.custom_status.setWordWrap(True)

        # -- font -----------------------------------------------------------------
        font_title = QLabel("Font")
        font_title.setObjectName("PanelTitle")
        self.font_combo = QFontComboBox()
        self.font_combo.setEditable(False)
        family, size = get_font()
        if family:
            self.font_combo.setCurrentFont(QFont(family))
        self.font_default = QCheckBox("Use the system font")
        self.font_default.setChecked(not family)
        self.font_combo.setEnabled(bool(family))
        self.font_size = QSpinBox()
        self.font_size.setRange(8, 22)
        self.font_size.setValue(size)
        self.font_size.setSuffix(" pt")
        self.font_default.toggled.connect(lambda _: self._on_font())
        self.font_combo.currentFontChanged.connect(lambda _: self._on_font())
        self.font_size.valueChanged.connect(lambda _: self._on_font())

        content = QWidget()
        layout = QVBoxLayout(content)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(10)
        layout.addWidget(title)
        layout.addWidget(self.restore_box)
        layout.addWidget(theme_title)
        layout.addWidget(mode_label)
        layout.addWidget(self.mode_combo)
        layout.addWidget(self.theme_combo)
        layout.addWidget(theme_hint)
        layout.addWidget(custom_title)
        layout.addWidget(custom_hint)
        for row in rows:
            layout.addLayout(row)
        layout.addLayout(buttons)
        layout.addWidget(self.custom_status)
        layout.addWidget(font_title)
        layout.addWidget(self.font_default)
        layout.addWidget(self.font_combo)
        layout.addWidget(self.font_size)
        layout.addWidget(facts)
        layout.addStretch(1)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidget(content)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(scroll)
        self._refresh_swatches()

    # -- custom colours ------------------------------------------------------------
    def _refresh_swatches(self) -> None:
        spec = get_custom()
        for key, _ in CUSTOM_FIELDS:
            self._swatches[key].setStyleSheet(f"background:{spec[key]}; border:1px solid #888; border-radius:4px;")
            self._hex_edits[key].setText(spec[key])

    def _set_custom(self, spec: dict[str, str]) -> None:
        set_custom(spec)
        self._refresh_swatches()
        self._refresh_custom_chip()
        if self.theme_combo.currentText() == CUSTOM:
            self._on_theme(CUSTOM)  # already selected: re-apply
        else:
            self.theme_combo.setCurrentText(CUSTOM)  # triggers _on_theme
        if self._persist:
            self._settings.setValue(CUSTOM_KEY, export_code())

    def _refresh_custom_chip(self) -> None:
        index = self.theme_combo.findText(CUSTOM)
        if index >= 0:
            chip = QPixmap(14, 14)
            chip.fill(QColor(PRESETS[CUSTOM][6]))
            self.theme_combo.setItemIcon(index, QIcon(chip))

    def _pick(self, key: str) -> None:
        colour = QColorDialog.getColor(QColor(get_custom()[key]), self, "Pick a colour")
        if colour.isValid():
            self._set_custom({key: colour.name()})

    def _hex_typed(self, key: str) -> None:
        text = self._hex_edits[key].text().strip()
        if text and not text.startswith("#"):
            text = "#" + text
        if is_hex(text):
            if text.lower() != get_custom()[key]:
                self._set_custom({key: text})
            self.custom_status.setText("")
        else:
            self.custom_status.setText("Use a 6-digit hex colour such as #ff6c37.")
            self._refresh_swatches()

    def _share(self) -> None:
        QApplication.clipboard().setText(export_code())
        self.custom_status.setText("Theme code copied. Paste it into Import on another machine.")

    def _import(self) -> None:
        text, ok = QInputDialog.getText(self, "Import theme", "Paste a theme code:")
        if ok:
            self.import_code(text)

    def import_code(self, text: str) -> bool:
        spec = parse_code(text)
        if spec is None:
            self.custom_status.setText("That is not a valid OrgStack theme code.")
            return False
        self._set_custom(spec)
        self.custom_status.setText("Theme imported.")
        return True

    # -- font ----------------------------------------------------------------------
    def _on_font(self) -> None:
        use_system = self.font_default.isChecked()
        self.font_combo.setEnabled(not use_system)
        family = "" if use_system else self.font_combo.currentFont().family()
        set_font(family, self.font_size.value())
        app = QApplication.instance()
        if app is not None:
            apply_theme(app, self.theme_combo.currentText())
        if self._persist:
            self._settings.setValue(FONT_KEY, family)
            self._settings.setValue(FONT_SIZE_KEY, self.font_size.value())

    def _on_mode(self, mode: str) -> None:
        set_mode(mode)
        app = QApplication.instance()
        if app is not None:
            apply_theme(app, self.theme_combo.currentText())
        if self._persist:
            self._settings.setValue(MODE_KEY, mode)

    def _on_theme(self, name: str) -> None:
        app = QApplication.instance()
        if app is not None:
            apply_theme(app, name)
        if self._persist:
            self._settings.setValue(THEME_KEY, name)
