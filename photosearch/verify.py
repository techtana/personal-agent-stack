"""Confirming "Exact copy or crop" with local features (OpenCV SIFT, ratio test, RANSAC homography).

Embeddings say two photos look alike; a geometric check says one is literally inside the other. For each candidate the
query's SIFT keypoints are matched to the candidate's, and a homography is fitted with RANSAC. Enough inliers with a
sane homography means the query is a copy or crop of that photo (or contains it), and the query's corners mapped into
the candidate give the box where it sits.
"""
from __future__ import annotations

import threading
from dataclasses import dataclass

import cv2
import numpy as np
from PIL import Image

MAX_SIDE = 1024


@dataclass
class Features:
    points: np.ndarray       # (n, 2) float32
    desc: np.ndarray | None  # (n, 128) float32
    size: tuple[int, int]    # (width, height) of the image the points are in


@dataclass
class Match:
    inliers: int
    good: int
    box: tuple[float, float, float, float] | None  # in the candidate, fractions of its size

    @property
    def ratio(self) -> float:
        return self.inliers / self.good if self.good else 0.0


_local = threading.local()


def _sift():
    if not hasattr(_local, "sift"):
        _local.sift = cv2.SIFT_create(nfeatures=2500)
        _local.matcher = cv2.BFMatcher(cv2.NORM_L2)
    return _local.sift, _local.matcher


def features(img: Image.Image, max_side: int = MAX_SIDE) -> Features:
    g = img.convert("L")
    if max(g.size) > max_side:
        g.thumbnail((max_side, max_side), Image.Resampling.BILINEAR)
    sift, _ = _sift()
    kps, desc = sift.detectAndCompute(np.asarray(g), None)
    pts = np.float32([k.pt for k in kps]).reshape(-1, 2)
    return Features(pts, desc, g.size)


def match(q: Features, c: Features, ratio: float = 0.75) -> Match:
    if q.desc is None or c.desc is None or len(q.desc) < 8 or len(c.desc) < 8:
        return Match(0, 0, None)
    _, matcher = _sift()
    pairs = matcher.knnMatch(q.desc, c.desc, k=2)
    good = [p[0] for p in pairs if len(p) == 2 and p[0].distance < ratio * p[1].distance]
    if len(good) < 8:
        return Match(0, len(good), None)
    src = q.points[[m.queryIdx for m in good]].reshape(-1, 1, 2)
    dst = c.points[[m.trainIdx for m in good]].reshape(-1, 1, 2)
    h, mask = cv2.findHomography(src, dst, cv2.RANSAC, 5.0)
    if h is None or mask is None:
        return Match(0, len(good), None)
    inliers = int(mask.sum())
    det = float(np.linalg.det(h[:2, :2]))
    if not (1e-3 < abs(det) < 1e3) or det < 0:  # degenerate, or a mirror image
        return Match(0, len(good), None)
    w, ht = q.size
    corners = cv2.perspectiveTransform(np.float32([[0, 0], [w, 0], [w, ht], [0, ht]]).reshape(-1, 1, 2), h).reshape(-1, 2)
    if not cv2.isContourConvex(corners.astype(np.float32)):
        return Match(0, len(good), None)
    cw, ch = c.size
    x0, y0 = corners.min(axis=0)
    x1, y1 = corners.max(axis=0)
    box = (max(0.0, x0 / cw), max(0.0, y0 / ch), min(1.0, x1 / cw), min(1.0, y1 / ch))
    if box[2] - box[0] <= 0.01 or box[3] - box[1] <= 0.01:
        return Match(0, len(good), None)
    return Match(inliers, len(good), box)
