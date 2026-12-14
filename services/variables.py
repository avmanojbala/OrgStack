"""``{{variable}}`` substitution for request fields."""

from __future__ import annotations

import re
from collections.abc import Mapping

_VAR = re.compile(r"\{\{\s*([A-Za-z_][\w.\-]*)\s*\}\}")


def find_variables(text: str) -> list[str]:
    return _VAR.findall(text)


def resolve(text: str, variables: Mapping[str, str], missing: set[str] | None = None) -> str:
    """Replace ``{{name}}`` with its value. Unknown names are left intact and added to ``missing``."""

    def sub(match: re.Match[str]) -> str:
        name = match.group(1)
        if name in variables:
            return variables[name]
        if missing is not None:
            missing.add(name)
        return match.group(0)

    return _VAR.sub(sub, text)
