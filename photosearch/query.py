"""Filter words in a query (standard library only, so the HTTP layer and the tests need no numpy).

`after:` and `before:` compare the date taken: `after:2023-06 before:2023-09` is June to August 2023, and a photo
without a date is left out by a date filter. `drive:E` keeps photos on that drive; `top:48` shows more per group.
"""
from __future__ import annotations

import re

_FILTER = re.compile(r"\b(after|before|drive|top):(\S+)", re.IGNORECASE)


def parse_query(text: str) -> tuple[str, dict]:
    """Split filter words out of a query: ("red bicycle", {"after": "2023"})."""
    filters: dict = {}
    for m in _FILTER.finditer(text or ""):
        key, val = m.group(1).lower(), m.group(2).strip(",;")
        if key in ("after", "before") and re.fullmatch(r"\d{4}(-\d{2}(-\d{2})?)?", val):
            filters[key] = val
        elif key == "drive" and re.fullmatch(r"[A-Za-z]:?", val):
            filters["drive"] = val[0].upper()
        elif key == "top" and val.isdigit():
            filters["top"] = max(1, min(100, int(val)))
    return " ".join(_FILTER.sub(" ", text or "").split()), filters
