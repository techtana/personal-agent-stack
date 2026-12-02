"""Tile boxes for the "same object" vectors.

Each photo gets one vector for the whole frame plus one per square tile. For grid k the tile side is 1/k of the photo's
short side and tiles overlap by half, so k=2 gives a 3 x 3 grid on a square photo and k=3 a 5 x 5 grid; a wide photo
gets more tiles along its long side. An object that fills roughly a third of the frame or more lands mostly inside one
tile, so its vector can match a photo of the same object taken elsewhere.
"""
from __future__ import annotations

import math


def positions(length: float, side: float, stride: float) -> list[float]:
    if length - side < 1:
        return [0.0]
    n = math.ceil((length - side) / stride) + 1
    return [i * (length - side) / (n - 1) for i in range(n)]


def boxes(width: int, height: int, grids: list[int]) -> list[tuple[int, int, int, int]]:
    """(left, top, right, bottom) pixel boxes: the whole photo first, then each grid's tiles row by row."""
    out = [(0, 0, width, height)]
    short = min(width, height)
    for k in grids:
        side = short / k
        stride = side / 2
        for y in positions(height, side, stride):
            for x in positions(width, side, stride):
                box = (round(x), round(y), min(width, round(x + side)), min(height, round(y + side)))
                if box not in out:
                    out.append(box)
    return out


def count(width: int, height: int, grids: list[int]) -> int:
    return len(boxes(width, height, grids))


def normalised(box: tuple[int, int, int, int], width: int, height: int) -> tuple[float, float, float, float]:
    l, t, r, b = box
    return l / width, t / height, r / width, b / height
