"""Answering a search: a description, a photo (or crop), or both.

- Text: SigLIP text vector against every photo's SigLIP vector; scores are SigLIP's own probabilities.
- Photo: three signals, shown as three groups.
  Exact copy or crop: SIFT + RANSAC (verify.py) on the best candidates says the query is literally inside a photo (or
    the photo inside it), with the box where it sits.
  Same object: the query's DINOv2 vector against every tile of every photo, best tile per photo.
  Similar: SigLIP image vectors (and, when text came with the photo, the text vector too).
Filters narrow the photos searched: `after:` and `before:` compare the date taken (`after:2023-06 before:2023-09` is
June to August 2023; photos without a date are left out by a date filter), and `drive:E` keeps photos on that drive.
"""
from __future__ import annotations

import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

import numpy as np

from . import imageio, scanner, verify
from .catalog import Catalog
from .config import Settings
from .query import parse_query  # noqa: F401 - re-exported for callers of search
from .vectors import Store, topk

VERIFY_CANDIDATES = 16   # best "same object" candidates checked for an exact copy (each check reads the original)
VERIFY_SIMILAR = 4       # plus the best "similar" ones
VERIFY_WORKERS = 6


def _z(x: np.ndarray, mask: np.ndarray) -> np.ndarray:
    sel = x[mask]
    sd = float(sel.std()) if len(sel) > 1 else 1.0
    return (x - float(sel.mean())) / (sd or 1.0)


@dataclass
class Hit:
    index: int
    item_id: int
    content_id: int
    score: float
    kind: str
    inliers: int = 0
    box: tuple[float, float, float, float] | None = None


@dataclass
class Answer:
    groups: list[tuple[str, list[Hit]]] = field(default_factory=list)
    searched: int = 0
    took_ms: int = 0
    notes: list[str] = field(default_factory=list)


class Items:
    """Item metadata in index order, for masks: catalog ids, content ids, dates, and which volumes hold each photo."""

    def __init__(self):
        self.lock = threading.RLock()
        self.item_ids = np.zeros(0, np.int64)
        self.content_ids = np.zeros(0, np.int64)
        self.region_counts: list[int] = []
        self.taken: list[str | None] = []
        self.live: dict[int, list[int]] = {}

    def load(self, rows: list[tuple], live: dict[int, list[int]]) -> None:
        with self.lock:
            self.item_ids = np.array([r[0] for r in rows], np.int64)
            self.content_ids = np.array([r[1] for r in rows], np.int64)
            self.region_counts = [int(r[4]) for r in rows]
            self.taken = [r[5] for r in rows]
            self.live = live

    def extend(self, rows: list[tuple]) -> None:
        with self.lock:
            self.item_ids = np.concatenate([self.item_ids, np.array([r[0] for r in rows], np.int64)])
            self.content_ids = np.concatenate([self.content_ids, np.array([r[1] for r in rows], np.int64)])
            self.region_counts += [int(r[4]) for r in rows]
            self.taken += [r[5] for r in rows]

    def set_live(self, live: dict[int, list[int]]) -> None:
        with self.lock:
            self.live = live

    def __len__(self) -> int:
        return len(self.item_ids)

    def mask(self, filters: dict, volume_letters: dict[int, str]) -> np.ndarray:
        with self.lock:
            n = len(self.item_ids)
            m = np.fromiter((int(c) in self.live for c in self.content_ids), bool, count=n)
            after, before = filters.get("after"), filters.get("before")
            if after or before:
                dates = self.taken
                m &= np.fromiter((bool(d) and (not after or d >= after) and (not before or d < before) for d in dates), bool, count=n)
            drive = filters.get("drive")
            if drive:
                vids = {v for v, letter in volume_letters.items() if letter == drive}
                m &= np.fromiter((bool(set(self.live.get(int(c), [])) & vids) for c in self.content_ids), bool, count=n)
            return m


class Searcher:
    def __init__(self, settings: Settings, catalog: Catalog, store: Store, items: Items, encoders, log=print):
        self.s, self.catalog, self.store, self.items, self.enc, self.log = settings, catalog, store, items, encoders, log

    def _letters(self) -> dict[int, str]:
        return {v["id"]: (v["mount"] or "?")[0].upper() for v in self.catalog.volumes()}

    def _hit(self, i: int, score: float, kind: str, **kw) -> Hit:
        return Hit(int(i), int(self.items.item_ids[i]), int(self.items.content_ids[i]), float(score), kind, **kw)

    def text(self, query: str, filters: dict, top: int) -> Answer:
        t0 = time.time()
        mask = self.items.mask(filters, self._letters())
        ans = Answer(searched=int(mask.sum()))
        if not ans.searched or not query.strip():
            return ans
        cos = self.store.global_scores(self.enc.text_vectors([query])[0])[: len(mask)]
        prob = self.enc.probability(cos)
        prob[~mask] = -np.inf
        floor = float(self.s.thresholds.get("text", 0.0))
        hits = [self._hit(i, prob[i], "text") for i in topk(prob, top) if prob[i] >= floor]
        ans.groups.append(("text", hits))
        ans.took_ms = int((time.time() - t0) * 1000)
        return ans

    def image(self, img, text: str, filters: dict, top: int) -> Answer:
        t0 = time.time()
        th = self.s.thresholds
        mask = self.items.mask(filters, self._letters())
        ans = Answer(searched=int(mask.sum()))
        if not ans.searched:
            return ans
        device = self.enc.query_device()
        n = len(mask)
        sim = self.store.global_scores(self.enc.image_global([img], device)[0])[:n]
        w, h = img.size
        obj, best_row = self.store.region_scores(self.enc.tiles([(img, (0, 0, w, h))], device)[0])
        obj, best_row = obj[:n], best_row[:n]
        rank = sim.copy()
        if text.strip():
            # photo-to-photo and text-to-photo cosines live on different scales: rank Similar by the mean of z-scores
            tcos = self.store.global_scores(self.enc.text_vectors([text])[0])[:n]
            rank = 0.5 * _z(sim, mask) + 0.5 * _z(tcos, mask)
        for a in (sim, rank, obj):
            a[~mask] = -np.inf

        floor = 0.8 * float(th["object"])  # far below "same object" a crop of that photo is implausible
        best_obj = [i for i in topk(obj, VERIFY_CANDIDATES).tolist() if obj[i] >= floor] or topk(obj, 4).tolist()
        cands = list(dict.fromkeys([*best_obj, *topk(rank, VERIFY_SIMILAR).tolist()]))
        exact: list[Hit] = []
        if cands:
            qf = verify.features(img)
            mounted = scanner.mounted_volumes()
            boxes = {i: self.store.region_box(int(best_row[i])) for i in cands}
            with ThreadPoolExecutor(max_workers=VERIFY_WORKERS) as pool:
                for i, m in zip(cands, pool.map(lambda i: self._verify(qf, i, mounted, boxes[i]), cands)):
                    if m and m.inliers >= th["exact_inliers"] and m.ratio >= th["exact_ratio"]:
                        exact.append(self._hit(i, m.ratio, "exact", inliers=m.inliers, box=m.box))
            if any(self._unreachable(i, mounted) for i in cands):
                ans.notes.append("some candidates are on a drive that is not connected, so they were not checked for exact copies")
        exact.sort(key=lambda h: -h.inliers)
        taken = {h.index for h in exact}
        objects = [self._hit(i, obj[i], "object", box=self.store.region_box(int(best_row[i])))
                   for i in topk(obj, top + len(taken)) if i not in taken and obj[i] >= th["object"]][:top]
        taken |= {h.index for h in objects}
        similar = [self._hit(i, sim[i], "similar") for i in topk(rank, top + len(taken))
                   if i not in taken and sim[i] >= th["similar"]][:top]
        ans.groups = [("exact", exact[:top]), ("object", objects), ("similar", similar)]
        ans.took_ms = int((time.time() - t0) * 1000)
        return ans

    def _path(self, index: int, mounted: dict[str, str]) -> str | None:
        for f in self.catalog.files_of(int(self.items.content_ids[index])):
            mount = mounted.get(f["serial"])
            if mount:
                return scanner.full_path(mount, f["relpath"])
        return None

    def _unreachable(self, index: int, mounted: dict[str, str]) -> bool:
        return self._path(index, mounted) is None

    def _verify(self, qf, index: int, mounted: dict[str, str], tile: tuple[float, float, float, float] | None = None):
        """SIFT check of one candidate. When its best DINOv2 tile is a small part of the photo, look there first, at
        full keypoint density: a crop of a fifth of a photo is only ~200 px wide in a 1024 px view of the whole photo,
        too few points to prove anything. The box found is mapped back to the whole photo."""
        path = self._path(index, mounted)
        if not path:
            return None
        try:
            full = imageio.decode(imageio.read(path), max_side=2 * verify.MAX_SIDE, name=path).image
            regions = [(0.0, 0.0, 1.0, 1.0)]
            if tile and (tile[2] - tile[0]) * (tile[3] - tile[1]) < 0.6:
                cx, cy = (tile[0] + tile[2]) / 2, (tile[1] + tile[3]) / 2
                hw, hh = 0.8 * (tile[2] - tile[0]), 0.8 * (tile[3] - tile[1])
                regions.insert(0, (max(0.0, cx - hw), max(0.0, cy - hh), min(1.0, cx + hw), min(1.0, cy + hh)))
            best = None
            th = self.s.thresholds
            for l, t, r, b in regions:
                w, h = full.size
                part = full if (l, t, r, b) == (0.0, 0.0, 1.0, 1.0) else full.crop((int(l * w), int(t * h), int(r * w), int(b * h)))
                m = verify.match(qf, verify.features(part))
                if m.box:
                    m.box = (l + m.box[0] * (r - l), t + m.box[1] * (b - t), l + m.box[2] * (r - l), t + m.box[3] * (b - t))
                if best is None or m.inliers > best.inliers:
                    best = m
                if m.inliers >= th["exact_inliers"] and m.ratio >= th["exact_ratio"]:
                    break
            return best
        except Exception:  # noqa: BLE001 - an unreadable candidate is just not an exact match
            return None
