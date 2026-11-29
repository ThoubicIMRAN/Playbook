"""Safe rendering of user-supplied text inside Markdown contexts (labels, captions, messages)."""

from __future__ import annotations

import re

# Backslash-escape everything Streamlit's Markdown treats specially, including :emoji: and $math$.
_SPECIAL = re.compile(r"([\\`*_{}\[\]()#+\-.!|~<>$:])")


def plain(text: str) -> str:
    """Make ``text`` render literally, so shared titles/names can't inject links, images or styling."""
    return _SPECIAL.sub(r"\\\1", text)
