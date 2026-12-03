"""Anti-aliased shapes for the ttk theme, drawn in pure Python and handed to Tk as PNG data with an alpha channel.

ttk has no rounded corners of its own. Image elements do: a small picture of a rounded rectangle, stretched with a
border (9-slice), draws a button, field or card of any size. Each pixel's coverage comes from a signed distance
(no supersampling), so a whole theme of images takes a few milliseconds and needs no Pillow.
"""
from __future__ import annotations

import base64
import math
import struct
import zlib

RGBA = tuple[float, float, float, float]


def rgb(hex_colour: str, alpha: float = 1.0) -> RGBA:
    h = hex_colour.lstrip("#")
    return int(h[0:2], 16) / 255, int(h[2:4], 16) / 255, int(h[4:6], 16) / 255, alpha


CLEAR: RGBA = (0.0, 0.0, 0.0, 0.0)


def mix(a: str, b: str, share: float) -> str:
    """`share` of colour b over colour a, as #rrggbb."""
    ra, rb = rgb(a), rgb(b)
    return "#" + "".join(f"{round(255 * (x + (y - x) * share)):02x}" for x, y in zip(ra[:3], rb[:3]))


def _over(top: RGBA, bottom: RGBA) -> RGBA:
    """Porter-Duff `over` on straight (not premultiplied) alpha."""
    ta, ba = top[3], bottom[3]
    a = ta + ba * (1 - ta)
    if a <= 0:
        return CLEAR
    return (*((t * ta + b * ba * (1 - ta)) / a for t, b in zip(top[:3], bottom[:3])), a)


def _cover(d: float) -> float:
    """Pixel coverage from the signed distance (pixels) of its centre to a shape's edge."""
    return 0.0 if d >= 0.5 else 1.0 if d <= -0.5 else 0.5 - d


def _rrect_dist(x: float, y: float, x0: float, y0: float, x1: float, y1: float, r: float) -> float:
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    hx, hy = (x1 - x0) / 2, (y1 - y0) / 2
    r = max(0.0, min(r, hx, hy))
    qx, qy = abs(x - cx) - (hx - r), abs(y - cy) - (hy - r)
    return math.hypot(max(qx, 0.0), max(qy, 0.0)) + min(max(qx, qy), 0.0) - r


def _seg_dist(px: float, py: float, ax: float, ay: float, bx: float, by: float) -> float:
    dx, dy = bx - ax, by - ay
    t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy or 1)))
    return math.hypot(px - ax - t * dx, py - ay - t * dy)


class Canvas:
    """A w x h RGBA picture; shapes are painted over what is already there."""

    def __init__(self, w: int, h: int) -> None:
        self.w, self.h = w, h
        self.px: list[RGBA] = [CLEAR] * (w * h)

    def _paint(self, shade) -> None:
        """shade(x, y) -> (colour, coverage) for each pixel centre; painted over the picture."""
        for j in range(self.h):
            for i in range(self.w):
                colour, cov = shade(i + 0.5, j + 0.5)
                if cov > 0:
                    k = j * self.w + i
                    self.px[k] = _over((*colour[:3], colour[3] * cov), self.px[k])

    def rrect(self, box: tuple[float, float, float, float], r: float, fill: RGBA | None = None,
              border: RGBA | None = None, width: float = 1.0) -> "Canvas":
        """A rounded rectangle: `fill` inside, then a `border` of `width` pixels along its inner edge."""
        x0, y0, x1, y1 = box
        if fill is not None:
            self._paint(lambda x, y: (fill, _cover(_rrect_dist(x, y, x0, y0, x1, y1, r))))
        if border is not None and width > 0:
            def ring(x, y):
                d = _rrect_dist(x, y, x0, y0, x1, y1, r)
                return border, max(0.0, _cover(d) - _cover(d + width))
            self._paint(ring)
        return self

    def circle(self, cx: float, cy: float, rad: float, fill: RGBA) -> "Canvas":
        self._paint(lambda x, y: (fill, _cover(math.hypot(x - cx, y - cy) - rad)))
        return self

    def polyline(self, points: list[tuple[float, float]], width: float, colour: RGBA) -> "Canvas":
        """A stroke with round ends and joins through `points`."""
        segs = list(zip(points, points[1:]))
        self._paint(lambda x, y: (colour, _cover(min(_seg_dist(x, y, *a, *b) for a, b in segs) - width / 2)))
        return self

    def flatten(self, bg: str) -> "Canvas":
        """Composite every partly covered pixel over `bg` and make it opaque; clear pixels stay clear.

        Tk draws a photo with partial alpha by reading the screen back for every blit (XGetImage), which made a
        stretched card take minutes to draw; with only on/off transparency it draws through a mask instead."""
        back = rgb(bg)
        self.px = [p if p[3] <= 0 or p[3] >= 1 else (*_over(p, back)[:3], 1.0) for p in self.px]
        return self

    def grow(self, left: int, top: int, mid_w: int, mid_h: int) -> "Canvas":
        """Repeat the column at x=left and the row at y=top until the middle is mid_w x mid_h pixels. A 9-slice
        picture with a wide middle needs few tiles to fill a large widget."""
        rows = [self.px[j * self.w:(j + 1) * self.w] for j in range(self.h)]
        if mid_w > 1:
            rows = [r[:left] + [r[left]] * mid_w + r[left + 1:] for r in rows]
        if mid_h > 1:
            rows = rows[:top] + [rows[top]] * mid_h + rows[top + 1:]
        self.h, self.w = len(rows), len(rows[0])
        self.px = [p for r in rows for p in r]
        return self

    def png(self) -> bytes:
        raw = bytearray()
        for j in range(self.h):
            raw.append(0)
            for r, g, b, a in self.px[j * self.w:(j + 1) * self.w]:
                raw += bytes((round(r * 255), round(g * 255), round(b * 255), round(a * 255)))

        def chunk(kind: bytes, data: bytes) -> bytes:
            return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)

        return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", self.w, self.h, 8, 6, 0, 0, 0))
                + chunk(b"IDAT", zlib.compress(bytes(raw), 9)) + chunk(b"IEND", b""))

    def b64(self) -> str:
        """The picture as base64 PNG data, which tk.PhotoImage(data=...) reads."""
        return base64.b64encode(self.png()).decode("ascii")
