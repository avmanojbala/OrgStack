"""Design tokens shared by Python code and the QSS theme (``@token@`` placeholders)."""

from __future__ import annotations

COLORS: dict[str, str] = {
    "bg_base": "#1e1f22",
    "bg_chrome": "#17181a",
    "bg_raised": "#2b2d31",
    "border": "#2b2d31",
    "text_muted": "#8b8f97",
    "accent": "#ff6c37",
    "ok": "#3fb950",
    "warn": "#e5a50a",
    "danger": "#f85149",
    "prod": "#f85149",
    "sandbox": "#3fb950",
    "scratch": "#58a6ff",
}

# Org type -> environment colour (production stands out on purpose).
ORG_TYPE_COLORS: dict[str, str] = {
    "Production": COLORS["prod"],
    "Sandbox": COLORS["sandbox"],
    "Developer": COLORS["scratch"],
    "Scratch": COLORS["scratch"],
}


def apply_tokens(qss: str) -> str:
    """Replace ``@name@`` placeholders with token values (unknown names are left alone)."""
    for name, value in COLORS.items():
        qss = qss.replace(f"@{name}@", value)
    return qss
