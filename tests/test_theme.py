"""The shared window theme (stacklib/theme.py) and its pictures (stacklib/shapes.py)."""
from __future__ import annotations

import base64
import struct
import sys
import unittest
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from stacklib import shapes, theme  # noqa: E402


def decode(b64: str) -> tuple[int, int, list[tuple[int, int, int, int]]]:
    """(width, height, RGBA pixels) of a PNG written by shapes.Canvas.png (8-bit RGBA, filter 0 on every row)."""
    data = base64.b64decode(b64)
    assert data[:8] == b"\x89PNG\r\n\x1a\n"
    pos, idat, w, h = 8, b"", 0, 0
    while pos < len(data):
        n = struct.unpack(">I", data[pos:pos + 4])[0]
        kind, body = data[pos + 4:pos + 8], data[pos + 8:pos + 8 + n]
        if kind == b"IHDR":
            w, h = struct.unpack(">II", body[:8])
        elif kind == b"IDAT":
            idat += body
        pos += 12 + n
    raw = zlib.decompress(idat)
    px = []
    for j in range(h):
        row = raw[j * (4 * w + 1) + 1:(j + 1) * (4 * w + 1)]
        px += [tuple(row[i:i + 4]) for i in range(0, 4 * w, 4)]
    return w, h, px


class ShapesTest(unittest.TestCase):
    def test_rounded_rect_is_antialiased_and_filled(self):
        c = shapes.Canvas(20, 20).rrect((0, 0, 20, 20), 6, shapes.rgb("#2368c0"))
        w, h, px = decode(c.b64())
        self.assertEqual((w, h), (20, 20))
        self.assertEqual(px[0][3], 0)                      # the corner is clear
        self.assertEqual(px[10 * 20 + 10], (0x23, 0x68, 0xC0, 255))   # the middle is the fill
        self.assertTrue(any(0 < p[3] < 255 for p in px))   # the curve is smoothed

    def test_flatten_leaves_only_clear_or_opaque_pixels(self):
        c = shapes.Canvas(20, 20).rrect((0, 0, 20, 20), 6, shapes.rgb("#ffffff")).flatten("#000000")
        _w, _h, px = decode(c.b64())
        self.assertTrue(all(p[3] in (0, 255) for p in px))
        self.assertEqual(px[0][3], 0)

    def test_grow_repeats_the_middle(self):
        c = shapes.Canvas(6, 6).rrect((0, 0, 6, 6), 2, shapes.rgb("#ff0000")).grow(2, 2, 10, 4)
        self.assertEqual((c.w, c.h), (6 - 1 + 10, 6 - 1 + 4))
        self.assertEqual(len(c.px), c.w * c.h)

    def test_mix(self):
        self.assertEqual(shapes.mix("#000000", "#ffffff", 0.5), "#808080")


class PicturesTest(unittest.TestCase):
    def test_every_theme_and_scale_draws(self):
        for name, t in theme.THEMES.items():
            for u in (1.0, 1.5, 2.0):
                with self.subTest(theme=name, scale=u):
                    pics = theme._pictures(t, u)
                    self.assertIn("btn.focus", pics)
                    self.assertIn("switch.on", pics)

    def test_stretched_pictures_draw_fast_in_tk(self):
        """Tk draws a photo with partial alpha by reading the screen back for each tile, and tiles a 9-slice
        picture's middle once per middle-sized step: a stretched picture with soft edges and a 2-pixel middle took
        minutes to draw one card. Stretched pictures must be clear-or-opaque with a wide middle."""
        for name, (data, opts) in theme._pictures(theme.THEMES["dark"], 1.0).items():
            if "border" not in opts:
                continue   # drawn once at its own size (check box, switch, chevron)
            w, h, px = decode(data)
            with self.subTest(picture=name):
                self.assertTrue(all(p[3] in (0, 255) for p in px), "partial alpha")
                b = opts["border"]
                left, top, right, bottom = (b, b, b, b) if isinstance(b, int) else b
                if left or right:   # stretched sideways too (not the scrollbar's fixed-width pieces)
                    self.assertGreaterEqual(w - left - right, theme.MIDDLE)
                self.assertGreaterEqual(h - top - bottom, theme.MIDDLE)
                # The element asks for the small size, not the grown picture's.
                self.assertLessEqual(opts["height"], 2 * top + 3)

    def test_badge_text_contrast(self):
        def lum(hex_colour):
            r, g, b = (shapes.rgb(hex_colour)[i] for i in range(3))
            lin = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in (r, g, b)]
            return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]

        for name, t in theme.THEMES.items():
            for state in ("good", "warn", "bad", "off"):
                a, b = lum(t[f"{state}_ink"]), lum(t[f"{state}_bg"])
                ratio = (max(a, b) + 0.05) / (min(a, b) + 0.05)
                with self.subTest(theme=name, state=state):
                    self.assertGreaterEqual(ratio, 4.5)


class ApplyTest(unittest.TestCase):
    def setUp(self):
        import tkinter as tk

        try:
            self.root = tk.Tk()
        except tk.TclError as e:
            self.skipTest(f"no display: {e}")
        self.root.withdraw()
        self.addCleanup(self.root.destroy)

    def test_apply_twice_switches_theme(self):
        from tkinter import ttk

        theme.apply(self.root, "dark")
        t = theme.apply(self.root, "light")   # the elements exist already: the pictures are recoloured
        self.assertEqual(ttk.Style(self.root).lookup("CardBox.TFrame", "background"), t["page"])

    def test_widgets_draw_and_keep_a_normal_size(self):
        from tkinter import ttk

        theme.apply(self.root, "dark")
        frame = ttk.Frame(self.root, style="CardBox.TFrame", padding=16)
        frame.pack()
        btn = ttk.Button(frame, text="Open")
        btn.pack()
        ttk.Checkbutton(frame, text="On", style="Switch.TCheckbutton").pack()
        ttk.Label(frame, text="Running", style="Badge.Good.TLabel").pack()
        bar = ttk.Progressbar(frame, mode="indeterminate")   # an image bar made Tk 9.0.4 loop forever here
        bar.pack()
        bar.start(10)
        self.root.update_idletasks()
        self.assertLess(btn.winfo_reqheight(), 40)
        bar.stop()


if __name__ == "__main__":
    unittest.main()
