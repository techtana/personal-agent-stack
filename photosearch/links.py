"""Signed, expiring links for thumbnails (/t), originals (/o) and details pages (/d).

Open WebUI keeps every chat in its own database, which sits inside the repository checkout. So a search answer carries
only these opaque links: no path, date or camera. A link names an item, an expiry time and optionally a match box, and is
signed with the link key from <data_dir>/keys.json; after `link_hours` it stops working.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import re
import time

KINDS = ("t", "o", "d")
_EXTRA = re.compile(r"^[0-9a-z_-]{0,40}$")


def _sig(key: str, payload: str) -> str:
    mac = hmac.new(key.encode(), payload.encode(), hashlib.sha256).digest()[:12]
    return base64.urlsafe_b64encode(mac).decode().rstrip("=")


def make(key: str, kind: str, item_id: int, hours: float, extra: str = "", now: float | None = None) -> str:
    if kind not in KINDS or not _EXTRA.match(extra):
        raise ValueError("bad link")
    exp = int((now or time.time()) + hours * 3600)
    payload = f"{kind}{item_id:x}.{exp:x}" + (f".{extra}" if extra else "")
    return f"{payload}.{_sig(key, payload)}"


def check(key: str, token: str, kind: str, now: float | None = None) -> tuple[int, str] | None:
    """(item_id, extra) when the token is genuine, of this kind and not expired; else None."""
    parts = token.split(".")
    if len(parts) not in (3, 4) or not parts[0] or parts[0][0] != kind:
        return None
    payload, sig = ".".join(parts[:-1]), parts[-1]
    if not hmac.compare_digest(_sig(key, payload), sig):
        return None
    try:
        item_id = int(parts[0][1:], 16)
        exp = int(parts[1], 16)
    except ValueError:
        return None
    if exp < (now or time.time()):
        return None
    return item_id, (parts[2] if len(parts) == 4 else "")


def box_extra(box: tuple[float, float, float, float] | None) -> str:
    """A match box (fractions of the photo) as a link extra: four values in thousandths, joined by '_'."""
    if not box:
        return ""
    return "_".join(str(max(0, min(1000, round(v * 1000)))) for v in box)


def parse_box(extra: str) -> tuple[float, float, float, float] | None:
    try:
        vals = [int(x) / 1000 for x in extra.split("_")]
    except ValueError:
        return None
    return tuple(vals) if len(vals) == 4 else None  # type: ignore[return-value]
