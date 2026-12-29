"""Colour presets. Each preset recolours the base dark theme; the default is the stock look."""

from __future__ import annotations

import re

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
CUSTOM = "Custom"
CUSTOM_KEY = "appearance/custom"
FONT_KEY = "appearance/font"
FONT_SIZE_KEY = "appearance/font_size"
DEFAULT_FONT_SIZE = 12

# The five colours a user picks; every other slot of the theme is derived from them.
CUSTOM_FIELDS = (
    ("background", "Background"),
    ("chrome", "Top bars"),
    ("accent", "Accent"),
    ("primary", "Buttons"),
    ("text", "Text"),
)
DEFAULT_CUSTOM = {
    "background": "#1e1f22", "chrome": "#17181a", "accent": "#f472b6", "primary": "#1f6feb", "text": "#dfe1e5",
}
CODE_PREFIX = "orgstack-theme:"

_HEX = re.compile(r"^#[0-9a-fA-F]{6}$")


def is_hex(value: object) -> bool:
    return isinstance(value, str) and bool(_HEX.match(value))


def _rgb(h: str) -> tuple[int, int, int]:
    return int(h[1:3], 16), int(h[3:5], 16), int(h[5:7], 16)


def _hex(rgb) -> str:
    return "#{:02x}{:02x}{:02x}".format(*(max(0, min(255, round(v))) for v in rgb))


def mix(a: str, b: str, t: float) -> str:
    """Blend ``a`` toward ``b`` by ``t`` (0..1)."""
    return _hex(tuple(x * (1 - t) + y * t for x, y in zip(_rgb(a), _rgb(b))))


def _lum(h: str) -> float:
    def lin(c: float) -> float:
        c /= 255
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4

    r, g, b = (lin(v) for v in _rgb(h))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a: str, b: str) -> float:
    la, lb = sorted((_lum(a), _lum(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def readable(text: str, background: str, minimum: float = 4.5) -> str:
    """Return ``text`` if it reads on ``background``; otherwise white or black, whichever does."""
    if contrast(text, background) >= minimum:
        return text
    return "#f5f5f5" if contrast("#f5f5f5", background) >= contrast("#101010", background) else "#101010"


def derive(spec: dict[str, str]) -> tuple[str, ...]:
    """Build the full 16-slot theme from the five picked colours (text is kept readable)."""
    bg, chrome, accent, primary = spec["background"], spec["chrome"], spec["accent"], spec["primary"]
    text = readable(spec["text"], bg)
    return (
        chrome, bg, mix(bg, text, 0.05), mix(bg, text, 0.035), mix(bg, text, 0.09), mix(bg, text, 0.17),
        accent, mix(accent, "#ffffff", 0.22),
        primary, mix(primary, "#ffffff", 0.2),
        mix(primary, "#ffffff", 0.3), mix(bg, accent, 0.28), mix(bg, accent, 0.36),
        text, mix(text, bg, 0.45), mix(text, bg, 0.36),
    )


_custom: dict[str, str] = dict(DEFAULT_CUSTOM)


def get_custom() -> dict[str, str]:
    return dict(_custom)


def set_custom(spec: dict[str, str]) -> None:
    """Validate and install the custom theme into PRESETS (invalid fields keep their old value)."""
    for key, _ in CUSTOM_FIELDS:
        if is_hex(spec.get(key)):
            _custom[key] = str(spec[key]).lower()
    PRESETS[CUSTOM] = derive(_custom)


def export_code() -> str:
    return CODE_PREFIX + ",".join(_custom[k] for k, _ in CUSTOM_FIELDS)


def parse_code(text: str) -> dict[str, str] | None:
    text = (text or "").strip()
    if not text.startswith(CODE_PREFIX):
        return None
    parts = [p.strip() for p in text[len(CODE_PREFIX):].split(",")]
    if len(parts) != len(CUSTOM_FIELDS) or not all(is_hex(p) for p in parts):
        return None
    return {k: p.lower() for (k, _), p in zip(CUSTOM_FIELDS, parts)}


def random_custom() -> dict[str, str]:
    import colorsys
    import random

    h = random.random()

    def col(hue: float, sat: float, light: float) -> str:
        r, g, b = colorsys.hls_to_rgb(hue % 1.0, light, sat)
        return _hex((r * 255, g * 255, b * 255))

    return {
        "background": col(h, random.uniform(0.15, 0.3), 0.11),
        "chrome": col(h, random.uniform(0.15, 0.3), 0.08),
        "accent": col(h + random.choice((0.0, 0.08, 0.5)), 0.7, 0.62),
        "primary": col(h, 0.65, 0.5),
        "text": col(h, 0.15, 0.9),
    }


def load_custom(settings) -> None:
    raw = settings.value(CUSTOM_KEY, "")
    set_custom(parse_code(str(raw)) or {})


# Font: family ("" = system default) and point size, applied by app.theme.load_theme.
_font: list = ["", DEFAULT_FONT_SIZE]


def get_font() -> tuple[str, int]:
    return _font[0], _font[1]


def set_font(family: str, size: int) -> None:
    _font[0] = family if isinstance(family, str) else ""
    _font[1] = size if isinstance(size, int) and 8 <= size <= 22 else DEFAULT_FONT_SIZE


def load_font(settings) -> None:
    try:
        size = int(settings.value(FONT_SIZE_KEY, DEFAULT_FONT_SIZE))
    except (TypeError, ValueError):
        size = DEFAULT_FONT_SIZE
    set_font(str(settings.value(FONT_KEY, "") or ""), size)


set_custom({})


def normalise(name: object) -> str:
    return name if isinstance(name, str) and name in PRESETS else DEFAULT_THEME


# ---- Colour mode (Dark / Light / System) -------------------------------------------------
MODE_KEY = "appearance/mode"
MODES = ("Dark", "Light", "System")
DEFAULT_MODE = "Dark"
_mode: list = [DEFAULT_MODE]
_light: list = [False]  # whether the *applied* theme is light (drives colours picked in code)
_listeners: list = []


def get_mode() -> str:
    return _mode[0]


def set_mode(mode: object) -> None:
    _mode[0] = mode if isinstance(mode, str) and mode in MODES else DEFAULT_MODE


def load_mode(settings) -> None:
    set_mode(str(settings.value(MODE_KEY, DEFAULT_MODE) or DEFAULT_MODE))


def is_light() -> bool:
    return _light[0]


def system_is_light(app=None) -> bool:
    """True when the operating system is in Light Mode (False if it cannot be told)."""
    try:
        from PySide6.QtCore import Qt
        from PySide6.QtGui import QGuiApplication

        return QGuiApplication.styleHints().colorScheme() == Qt.ColorScheme.Light
    except Exception:  # noqa: BLE001 - older Qt or no display: stay dark
        return False


def _darken_for(colour: str, against: str, minimum: float) -> str:
    """Mix ``colour`` toward black until it has ``minimum`` contrast against ``against``."""
    out = colour
    for step in range(1, 21):
        if contrast(out, against) >= minimum:
            break
        out = mix(colour, "#000000", step * 0.05)
    return out


LIGHT_BG = "#f6f7f9"
_LIGHT_TEXT = "#1f2328"


def light_slots(dark: tuple[str, ...]) -> tuple[str, ...]:
    """A light counterpart of a dark preset: keeps its accent and button colours."""
    accent = _darken_for(dark[6], "#ffffff", 4.0)
    primary = _darken_for(dark[8], "#ffffff", 4.5)
    return (
        "#e9ecf0", LIGHT_BG, "#ffffff", "#f0f2f5", "#dde1e7", "#c4cad3",
        accent, mix(accent, "#000000", 0.15), primary, mix(primary, "#000000", 0.12), primary,
        mix("#ffffff", primary, 0.22), mix("#ffffff", primary, 0.14), _LIGHT_TEXT, "#5b616b", "#4b515a",
    )


def _light_extras(slots: tuple[str, ...]) -> dict[str, str]:
    """Hard-coded dark greys / bright accents in theme.qss that have no slot of their own."""
    return {
        "#ffffff": "#0d1117", "#0b5cad": slots[11], "#6b6f76": "#9aa1ab", "#2f3237": "#f1f3f6",
        "#383b41": "#e4e8ee", "#232529": "#dde1e7", "#50545b": "#a8afb9", "#1f2023": "#ffffff",
        "#26282c": "#eceff3", "#23252a": "#e9ecf0", "#2a3a52": slots[12], "#e3b341": "#9a6700",
        "#58a6ff": "#0969da", "#bc8cff": "#8250df", "#39c5cf": "#0a7f8a", "#db61a2": "#bf3989",
        "#3fb950": "#1a7f37", "#f85149": "#cf222e", "#e5a50a": "#9a6700",
    }


def resolve(name: object) -> None:
    """Decide light vs dark for this theme and mode; call before ``slots``/``recolour``."""
    n = normalise(name)
    mode = _mode[0]
    if n == CUSTOM:  # the user's own colours: light only if they chose a light background
        _light[0] = _lum(PRESETS[CUSTOM][1]) > 0.4
    else:
        _light[0] = mode == "Light" or (mode == "System" and system_is_light())


def slots(name: object) -> tuple[str, ...]:
    n = normalise(name)
    if _light[0] and n != CUSTOM:
        return light_slots(PRESETS[n])
    return PRESETS[n]


def fg(colour: str, minimum: float = 4.0) -> str:
    """A foreground colour for code-set text: unchanged on dark, darkened to stay readable on light."""
    if not _light[0]:
        return colour
    return _darken_for(colour, LIGHT_BG, minimum)


def on_theme_change(callback) -> None:
    """Register ``callback()`` to run after the theme (or mode) is re-applied."""
    _listeners.append(callback)


def notify_theme_changed() -> None:
    for cb in list(_listeners):
        try:
            cb()
        except RuntimeError:  # the widget behind it was deleted
            _listeners.remove(cb)


def recolour(qss: str, name: str) -> str:
    """Swap the base colours in ``qss`` for the named preset (case-insensitive hex match)."""
    new = slots(name)
    if new is _BASE:
        return qss
    mapping = {a.lower(): b for a, b in zip(_BASE, new)}
    if _light[0] and normalise(name) != CUSTOM:
        mapping.update(_light_extras(new))
    return re.sub(r"#[0-9a-fA-F]{6}\b", lambda m: mapping.get(m.group(0).lower(), m.group(0)), qss)
