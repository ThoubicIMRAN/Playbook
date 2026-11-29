"""``{{variable}}`` placeholders for prompt, email and text templates.

Rendering is a single regex pass: values are inserted literally and are never
re-scanned, so a value containing ``{{other}}`` cannot trigger further expansion.
"""

from __future__ import annotations

import re
from collections.abc import Mapping

from .errors import ValidationError

_VARIABLE = re.compile(r"\{\{\s*([A-Za-z_][A-Za-z0-9_]*)\s*\}\}")


def extract_variables(*texts: str) -> tuple[str, ...]:
    """Unique variable names across ``texts`` in first-seen order."""
    found: dict[str, None] = {}
    for text in texts:
        for name in _VARIABLE.findall(text or ""):
            found.setdefault(name)
    return tuple(found)


def render(text: str, values: Mapping[str, str], *, strict: bool = True) -> str:
    """Substitute variables. With ``strict`` a missing/blank value is an error."""
    if strict:
        missing = [n for n in extract_variables(text) if not values.get(n, "").strip()]
        if missing:
            raise ValidationError("Missing value for: " + ", ".join(missing))
    return _VARIABLE.sub(lambda m: values.get(m.group(1), m.group(0)), text)
