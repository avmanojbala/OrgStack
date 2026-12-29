"""Settings sidebar panel: a few real preferences plus read-only security/info facts."""

from __future__ import annotations

from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication, QCheckBox, QComboBox, QLabel, QVBoxLayout, QWidget

from app.config import APP_VERSION
from app.theme import apply_theme
from app.themes import DEFAULT_THEME, PRESETS, THEME_KEY, normalise

RESTORE_KEY = "general/restore_session"


def restore_enabled(settings: QSettings) -> bool:
    return str(settings.value(RESTORE_KEY, "true")).lower() != "false"


class SettingsPanel(QWidget):
    def __init__(self, settings: QSettings, db_path: str = "", persist: bool = True, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._settings = settings
        title = QLabel("Settings")
        title.setObjectName("PanelTitle")
        self.restore_box = QCheckBox("Reopen my tabs when OrgStack starts")
        self.restore_box.setChecked(restore_enabled(settings))
        self.restore_box.setEnabled(persist)
        self.restore_box.toggled.connect(lambda on: self._settings.setValue(RESTORE_KEY, "true" if on else "false"))
        theme_title = QLabel("Appearance")
        theme_title.setObjectName("PanelTitle")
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
        theme_hint = QLabel("Pick a colour theme. It applies immediately.")
        theme_hint.setObjectName("PanelHint")
        facts = QLabel(
            f"OrgStack v{APP_VERSION}\n"
            "TLS certificate verification: always on\n"
            "Secrets: stored in the OS keychain\n"
            "Access tokens: kept in memory only"
            + (f"\nData file: {db_path}" if db_path else "")
        )
        facts.setObjectName("PanelHint")
        facts.setWordWrap(True)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(10)
        layout.addWidget(title)
        layout.addWidget(self.restore_box)
        layout.addWidget(theme_title)
        layout.addWidget(self.theme_combo)
        layout.addWidget(theme_hint)
        layout.addWidget(facts)
        layout.addStretch(1)

    def _on_theme(self, name: str) -> None:
        app = QApplication.instance()
        if app is not None:
            apply_theme(app, name)
        if self._persist:
            self._settings.setValue(THEME_KEY, name)
