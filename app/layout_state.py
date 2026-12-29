"""Persist panel proportions (never content) across restarts.

Persistence is off by default so tests and throwaway profiles never touch the user's real
settings; the real-profile ``MainWindow`` turns it on.
"""

from __future__ import annotations

from PySide6.QtCore import QSettings, Qt
from PySide6.QtWidgets import QSplitter

REQUEST_SPLIT_KEY = "layout/request_split"
SIDEBAR_WIDTH_KEY = "layout/sidebar_width"
DEFAULT_REQUEST_RATIO = 0.38  # share of the height given to the request config

_enabled = False


def set_persistence(enabled: bool) -> None:
    global _enabled
    _enabled = enabled


def _settings() -> QSettings:
    return QSettings("OrgStack", "OrgStack")


def load_ratio(default: float = DEFAULT_REQUEST_RATIO) -> float:
    if not _enabled:
        return default
    try:
        value = float(_settings().value(REQUEST_SPLIT_KEY, default))
    except (TypeError, ValueError):
        return default
    return value if 0.1 <= value <= 0.9 else default


def save_ratio(value: float) -> None:
    if _enabled and 0.1 <= value <= 0.9:
        _settings().setValue(REQUEST_SPLIT_KEY, round(value, 4))


def reset_layout() -> None:
    s = _settings()
    s.remove(REQUEST_SPLIT_KEY)
    s.remove(SIDEBAR_WIDTH_KEY)


def bind_request_splitter(splitter: QSplitter, top_min: int = 120, bottom_min: int = 160) -> None:
    """Vertical request/response splitter: ratio-based default, saved when the user drags it."""
    splitter.setOrientation(Qt.Orientation.Vertical)
    splitter.setChildrenCollapsible(False)
    splitter.widget(0).setMinimumHeight(top_min)
    splitter.widget(1).setMinimumHeight(bottom_min)
    ratio = load_ratio()
    splitter.setSizes([int(ratio * 1000), int((1 - ratio) * 1000)])

    def moved(*_a) -> None:
        a, b = splitter.sizes()
        if a + b > 0:
            save_ratio(a / (a + b))

    splitter.splitterMoved.connect(moved)


def load_sidebar_width(default: int) -> int:
    if not _enabled:
        return default
    try:
        value = int(_settings().value(SIDEBAR_WIDTH_KEY, default))
    except (TypeError, ValueError):
        return default
    return value if 200 <= value <= 700 else default


def save_sidebar_width(width: int) -> None:
    if _enabled and 200 <= width <= 700:
        _settings().setValue(SIDEBAR_WIDTH_KEY, int(width))
