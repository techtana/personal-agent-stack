"""Vector files and exact search (numpy only).

Files in <data_dir>/vectors, all append-only with fixed-width rows:
  global.f16        one SigLIP vector per item (text queries and "Similar")
  regions.f16       one DINOv2 vector per tile, raw width, kept for refits
  region_item.i32   the item index each tile row belongs to
  region_box.u16    the tile box in thousandths of the photo (left, top, right, bottom)
  regions_pca.f16   the tile rows after PCA whitening (pca.npz), what searches read once the index is large

Tile rows of one item are contiguous, so the best tile per photo is one `np.maximum.reduceat`. Searches are exact
(a matrix-vector product in float32 chunks); at 50k photos and ~35 tiles each that is ~1.75M rows, well under a second
on the CPU once whitened to 256 dimensions. Rows are appended and fsynced before the catalog commits the items that
point at them; `recover()` cuts every file back to the committed counts after a crash.
"""
from __future__ import annotations

import os
import threading
from pathlib import Path

import numpy as np

PCA_DIM = 256
PCA_MIN_ROWS = 100_000     # below this (~3k photos) the raw tile rows are searched directly
PCA_SAMPLE = 100_000
CHUNK = 262_144


class Shard:
    def __init__(self, path: Path, dim: int, dtype):
        self.path = Path(path)
        self.dim = dim
        self.dtype = np.dtype(dtype)
        self.row_bytes = dim * self.dtype.itemsize
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.touch(exist_ok=True)

    def rows(self) -> int:
        return self.path.stat().st_size // self.row_bytes

    def truncate(self, n: int) -> None:
        if self.rows() > n:
            with open(self.path, "r+b") as f:
                f.truncate(n * self.row_bytes)

    def append(self, arr: np.ndarray) -> int:
        start = self.rows()
        arr = np.ascontiguousarray(arr, dtype=self.dtype).reshape(-1, self.dim)
        with open(self.path, "ab") as f:
            f.write(arr.tobytes())
            f.flush()
            os.fsync(f.fileno())
        return start

    def read(self, start: int = 0, stop: int | None = None) -> np.ndarray:
        stop = self.rows() if stop is None else stop
        n = max(0, stop - start)
        if not n:
            return np.zeros((0, self.dim), self.dtype)
        with open(self.path, "rb") as f:
            f.seek(start * self.row_bytes)
            return np.fromfile(f, dtype=self.dtype, count=n * self.dim).reshape(n, self.dim)


class Grow:
    """A row-growable array (capacity doubles), so appending a batch does not copy the whole matrix."""

    def __init__(self, dim: int, dtype, initial: np.ndarray | None = None):
        self.dim, self.dtype = dim, np.dtype(dtype)
        data = np.zeros((0, dim), self.dtype) if initial is None else np.asarray(initial, self.dtype).reshape(-1, dim)
        self.buf = np.zeros((max(1024, len(data) * 2), dim), self.dtype)
        self.buf[: len(data)] = data
        self.n = len(data)

    def extend(self, rows: np.ndarray) -> None:
        rows = np.asarray(rows, self.dtype).reshape(-1, self.dim)
        need = self.n + len(rows)
        if need > len(self.buf):
            bigger = np.zeros((max(need, len(self.buf) * 2), self.dim), self.dtype)
            bigger[: self.n] = self.buf[: self.n]
            self.buf = bigger
        self.buf[self.n : need] = rows
        self.n = need

    @property
    def data(self) -> np.ndarray:
        return self.buf[: self.n]


def normalise(x: np.ndarray) -> np.ndarray:
    x = np.asarray(x, np.float32)
    n = np.linalg.norm(x, axis=-1, keepdims=True)
    return x / np.maximum(n, 1e-12)


def fit_pca(sample: np.ndarray, dim: int = PCA_DIM, eps: float = 1e-6) -> tuple[np.ndarray, np.ndarray]:
    """Mean and whitening matrix (d x dim) from a sample of L2-normalised rows."""
    x = np.asarray(sample, np.float64)
    mean = x.mean(axis=0)
    cov = np.cov(x - mean, rowvar=False)
    vals, vecs = np.linalg.eigh(cov)
    order = np.argsort(vals)[::-1][:dim]
    w = vecs[:, order] / np.sqrt(vals[order] + eps)
    return mean.astype(np.float32), w.astype(np.float32)


def project(x: np.ndarray, mean: np.ndarray, w: np.ndarray) -> np.ndarray:
    return normalise((np.asarray(x, np.float32) - mean) @ w)


def dot_chunks(m: np.ndarray, q: np.ndarray) -> np.ndarray:
    q = np.asarray(q, np.float32).reshape(-1)
    out = np.empty(len(m), np.float32)
    for s in range(0, len(m), CHUNK):
        out[s : s + CHUNK] = m[s : s + CHUNK].astype(np.float32) @ q
    return out


def topk(scores: np.ndarray, k: int) -> np.ndarray:
    """Indices of the k best scores, best first (non-finite scores never chosen)."""
    valid = np.flatnonzero(np.isfinite(scores))
    if not len(valid):
        return valid
    k = min(k, len(valid))
    part = valid[np.argpartition(-scores[valid], k - 1)[:k]]
    return part[np.argsort(-scores[part], kind="stable")]


class Store:
    def __init__(self, folder: Path, dim_global: int, dim_region: int):
        self.dir = Path(folder)
        self.dim_global, self.dim_region = dim_global, dim_region
        self.g = Shard(self.dir / "global.f16", dim_global, np.float16)
        self.r = Shard(self.dir / "regions.f16", dim_region, np.float16)
        self.ri = Shard(self.dir / "region_item.i32", 1, np.int32)
        self.rb = Shard(self.dir / "region_box.u16", 4, np.uint16)
        self.rp = Shard(self.dir / "regions_pca.f16", PCA_DIM, np.float16)
        self.pca_file = self.dir / "pca.npz"
        self.lock = threading.RLock()
        self.mean: np.ndarray | None = None
        self.w: np.ndarray | None = None
        self.G = Grow(dim_global, np.float16)
        self.R = Grow(dim_region, np.float16)
        self.region_starts = Grow(1, np.int64)
        self.region_items = Grow(1, np.int32)

    # ---------------------------------------------------------------- files
    def recover(self, global_rows: int, region_rows: int) -> None:
        """Cut every file back to what the catalog committed (a crash between append and commit leaves extra rows)."""
        self.g.truncate(global_rows)
        for s in (self.r, self.ri, self.rb):
            s.truncate(region_rows)
        if self.pca_file.exists():
            with np.load(self.pca_file) as z:
                self.mean, self.w = z["mean"], z["w"]
            self.rp.truncate(region_rows)
        else:
            self.rp.truncate(0)

    def reset(self) -> None:
        """Forget every vector (a model change): empty files, no whitening, empty matrices."""
        with self.lock:
            for s in (self.g, self.r, self.ri, self.rb, self.rp):
                s.truncate(0)
            self.pca_file.unlink(missing_ok=True)
            self.mean = self.w = None
            self.load(0, 0, [])

    def check_dims(self, global_rows: int, region_rows: int) -> str:
        """After recover(): '' when every file holds exactly the committed rows, else why not."""
        for shard, want in ((self.g, global_rows), (self.r, region_rows), (self.ri, region_rows), (self.rb, region_rows)):
            if shard.path.stat().st_size != want * shard.row_bytes:
                return (f"the vector file {shard.path.name} does not match the catalog; rebuild the index with "
                        "`uv run scripts/stack.py photos index --rebuild`")
        return ""

    def append(self, global_vecs: np.ndarray, region_vecs: np.ndarray, region_items: np.ndarray,
               region_boxes: np.ndarray) -> tuple[int, int]:
        """Append one batch; returns the first new global row and the first new region row."""
        with self.lock:
            gs = self.g.append(np.asarray(global_vecs, np.float16))
            rs = self.r.append(np.asarray(region_vecs, np.float16))
            self.ri.append(np.asarray(region_items, np.int32).reshape(-1, 1))
            self.rb.append(np.clip(np.round(np.asarray(region_boxes, np.float32) * 1000), 0, 1000).astype(np.uint16))
            if self.w is not None:
                self.rp.append(project(region_vecs, self.mean, self.w).astype(np.float16))
            return gs, rs

    # ---------------------------------------------------------------- in-memory search matrices
    def load(self, global_rows: int, region_rows: int, region_counts: list[int]) -> None:
        """Read the committed rows into memory. `region_counts` is each item's tile count, in item order."""
        with self.lock:
            self.G = Grow(self.dim_global, np.float16, self.g.read(0, global_rows))
            if self.w is not None and self.rp.rows() < region_rows:
                self._project_missing(region_rows)
            if self.w is not None:
                self.R = Grow(PCA_DIM, np.float16, self.rp.read(0, region_rows))
            else:
                self.R = Grow(self.dim_region, np.float16, self.r.read(0, region_rows))
            starts = np.zeros(len(region_counts), np.int64)
            if region_counts:
                starts[1:] = np.cumsum(region_counts)[:-1]
            self.region_starts = Grow(1, np.int64, starts.reshape(-1, 1))
            self.region_items = Grow(1, np.int32, self.ri.read(0, region_rows))

    def extend(self, global_vecs: np.ndarray, region_vecs: np.ndarray, region_counts: list[int], first_item: int) -> None:
        """Add a committed batch to the in-memory matrices."""
        with self.lock:
            self.G.extend(np.asarray(global_vecs, np.float16))
            rows = project(region_vecs, self.mean, self.w) if self.w is not None else region_vecs
            start = self.R.n
            self.R.extend(np.asarray(rows, np.float16))
            offs = start + np.concatenate([[0], np.cumsum(region_counts)[:-1]]) if region_counts else np.zeros(0)
            self.region_starts.extend(np.asarray(offs, np.int64).reshape(-1, 1))
            self.region_items.extend(np.repeat(np.arange(first_item, first_item + len(region_counts)), region_counts).reshape(-1, 1))

    def maybe_fit_pca(self) -> bool:
        """Fit the whitening once the tile rows outgrow PCA_MIN_ROWS, and again whenever they have grown fourfold
        since, then project every row (read in chunks, so RAM never holds the raw rows). True when it fitted."""
        with self.lock:
            n = self.r.rows()
            fitted_on = int(self._fit_rows()) if self.w is not None else 0
            if n < PCA_MIN_ROWS or (fitted_on and n < 4 * fitted_on):
                return False
            rng = np.random.default_rng(0)
            idx = np.sort(rng.choice(n, size=min(PCA_SAMPLE, n), replace=False))
            sample = []
            for s in range(0, n, CHUNK):
                part = idx[(idx >= s) & (idx < s + CHUNK)] - s
                if len(part):
                    sample.append(self.r.read(s, min(n, s + CHUNK))[part].astype(np.float32))
            mean, w = fit_pca(np.concatenate(sample), PCA_DIM)
            np.savez(self.pca_file, mean=mean, w=w, rows=np.array([n]))
            self.mean, self.w = mean, w
            self.rp.truncate(0)
            for s in range(0, n, CHUNK):
                self.rp.append(project(self.r.read(s, min(n, s + CHUNK)), mean, w).astype(np.float16))
            self.R = Grow(PCA_DIM, np.float16, self.rp.read(0, n))
            return True

    def _fit_rows(self) -> int:
        try:
            with np.load(self.pca_file) as z:
                return int(z["rows"][0]) if "rows" in z else 0
        except (OSError, ValueError, KeyError):
            return 0

    def _project_missing(self, region_rows: int) -> None:
        have = self.rp.rows()
        for s in range(have, region_rows, CHUNK):
            self.rp.append(project(self.r.read(s, min(region_rows, s + CHUNK)), self.mean, self.w).astype(np.float16))

    def query_region(self, q: np.ndarray) -> np.ndarray:
        q = normalise(q)
        return project(q, self.mean, self.w) if self.w is not None else q

    @property
    def items(self) -> int:
        return self.G.n

    def global_scores(self, q: np.ndarray) -> np.ndarray:
        with self.lock:
            return dot_chunks(self.G.data, normalise(q))

    def region_scores(self, q: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """(best tile score per item, the region row of that tile)."""
        with self.lock:
            m, starts = self.R.data, self.region_starts.data.reshape(-1)
            if not len(m):
                return np.zeros(0, np.float32), np.zeros(0, np.int64)
            s = dot_chunks(m, self.query_region(q))
            best = np.maximum.reduceat(s, starts)
            # argmax per block: mark positions equal to their block max, take the first in each block
            block = np.repeat(np.arange(len(starts)), np.diff(np.append(starts, len(s))))
            hit = np.flatnonzero(s == best[block])
            first = np.full(len(starts), -1, np.int64)
            first[block[hit[::-1]]] = hit[::-1]
            return best, first

    def region_box(self, row: int) -> tuple[float, float, float, float]:
        b = self.rb.read(row, row + 1)[0]
        return tuple(float(v) / 1000 for v in b)  # type: ignore[return-value]
