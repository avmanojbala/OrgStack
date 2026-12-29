"""Colour presets. Each preset recolours the base dark theme; the default is the stock look."""

from __future__ import annotations

# Colours used by theme.qss, in a fixed order; every preset supplies a replacement per slot:
# chrome, base, raised, panel, border-soft, border, accent, accent-hover, primary, primary-hover,
# focus, selection, selection-alt, text, muted, muted-alt
_BASE = (
    "#17181a", "#1e1f22", "#25272b", "#232529", "#2b2d31", "#3c3f45", "#ff6c37", "#ff8a5c",
    "#1f6feb", "#388bfd", "#4a9eff", "#1c3a5e", "#2a3a52", "#dfe1e5", "#8b8f97", "#9a9ea6",
)

PRESETS: dict[str, tuple[str, ...]] = {
    "Default": _BASE,
    "Midnight Blue": (
        "#0d1117", "#12171f", "#161c26", "#1a212d", "#222b3a", "#2f3b4f", "#58a6ff", "#79b8ff",
        "#2f81f7", "#4c97f8", "#58a6ff", "#17304f", "#1d3a5f", "#e6edf3", "#8b98a9", "#9aa7b8",
    ),
    "Graphite Teal": (
        "#141516", "#1a1c1d", "#202324", "#232728", "#2c3133", "#3b4244", "#2dd4bf", "#5eead4",
        "#0d9488", "#14b8a6", "#2dd4bf", "#123a38", "#17413f", "#e2e8e8", "#8a9697", "#9aa7a8",
    ),
    "Warm Amber": (
        "#1a1816", "#211f1c", "#272420", "#2a2723", "#332f2a", "#47423a", "#f59e0b", "#fbbf24",
        "#d97706", "#f59e0b", "#fbbf24", "#3d2e12", "#4a3814", "#ece7df", "#9b9488", "#aaa397",
    ),
    "Violet Dusk": (
        "#16141c", "#1c1a24", "#221f2d", "#262332", "#2e2a3d", "#413c57", "#a78bfa", "#c4b5fd",
        "#7c3aed", "#8b5cf6", "#a78bfa", "#2b2152", "#352a63", "#e9e6f5", "#938fa8", "#a29eb7",
    ),
    "Forest Green": (
        "#0f1512", "#141b17", "#19211c", "#1c2520", "#25302a", "#34433a", "#4ade80", "#86efac",
        "#16a34a", "#22c55e", "#4ade80", "#12351f", "#183f27", "#e4ece7", "#8a9a90", "#9aaaa0",
    ),
}
DEFAULT_THEME = "Default"
THEME_KEY = "appearance/theme"


def normalise(name: object) -> str:
    return name if isinstance(name, str) and name in PRESETS else DEFAULT_THEME


def recolour(qss: str, name: str) -> str:
    """Swap the base colours in ``qss`` for the named preset (case-insensitive hex match)."""
    new = PRESETS[normalise(name)]
    if new is _BASE:
        return qss
    import re

    mapping = {a.lower(): b for a, b in zip(_BASE, new)}
    return re.sub(r"#[0-9a-fA-F]{6}\b", lambda m: mapping.get(m.group(0).lower(), m.group(0)), qss)
