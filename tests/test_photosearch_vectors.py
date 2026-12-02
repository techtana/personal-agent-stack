"""Tests for the vector files and exact search (photosearch/vectors.py). Needs numpy, which the project venv does not
have: run with `uv run --with numpy --with pytest pytest -q tests/test_photosearch_vectors.py` (skipped otherwise)."""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
try:
    import numpy as np

    from photosearch import vectors
except ImportError:  # pragma: no cover - the project venv has no numpy
    np = None


def unit(rng, n, d):
    x = rng.normal(size=(n, d)).astype(np.float32)
    return x / np.linalg.norm(x, axis=1, keepdims=True)


@unittest.skipIf(np is None, "numpy not installed (uv run --with numpy ...)")
class StoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.rng = np.random.default_rng(0)

    def tearDown(self):
        self.tmp.cleanup()

    def store(self):
        return vectors.Store(Path(self.tmp.name) / "vectors", 8, 6)

    def add(self, s, n_items, tiles_per_item):
        g = unit(self.rng, n_items, 8)
        r = unit(self.rng, n_items * tiles_per_item, 6)
        items = np.repeat(np.arange(s.items, s.items + n_items), tiles_per_item)
        boxes = np.tile([[0, 0, 1, 1]], (len(r), 1))
        s.append(g, r, items, boxes)
        s.extend(g, r, [tiles_per_item] * n_items, s.items)
        return g, r

    def test_best_tile_per_item_and_its_row(self):
        s = self.store()
        s.load(0, 0, [])
        g, r = self.add(s, 5, 3)
        best, row = s.region_scores(r[7])  # tile 1 of item 2
        self.assertEqual(int(np.argmax(best)), 2)
        self.assertEqual(int(row[2]), 7)
        self.assertAlmostEqual(float(best[2]), 1.0, places=2)
        self.assertEqual(int(np.argmax(s.global_scores(g[4]))), 4)

    def test_recover_cuts_uncommitted_rows_and_reload_matches(self):
        s = self.store()
        s.load(0, 0, [])
        g, r = self.add(s, 4, 2)
        self.add(s, 3, 2)  # appended but never committed
        s2 = self.store()
        s2.recover(4, 8)
        self.assertEqual(s2.check_dims(4, 8), "")
        s2.load(4, 8, [2] * 4)
        self.assertEqual(s2.items, 4)
        best, _ = s2.region_scores(r[5])
        self.assertEqual(int(np.argmax(best)), 2)

    def test_check_dims_reports_a_short_file(self):
        s = self.store()
        s.load(0, 0, [])
        self.add(s, 2, 2)
        self.assertIn("does not match", s.check_dims(3, 6))

    def test_pca_whitening_keeps_the_nearest_tile(self):
        with mock.patch.object(vectors, "PCA_MIN_ROWS", 50), mock.patch.object(vectors, "PCA_DIM", 4):
            s = vectors.Store(Path(self.tmp.name) / "v2", 8, 6)
            s.rp = vectors.Shard(s.dir / "regions_pca.f16", 4, np.float16)
            s.load(0, 0, [])
            g, r = self.add(s, 30, 2)
            self.assertTrue(s.maybe_fit_pca())
            self.assertEqual(s.R.data.shape[1], 4)
            best, _ = s.region_scores(r[21])
            self.assertEqual(int(np.argmax(best)), 10)
            self.assertFalse(s.maybe_fit_pca())  # not again until the rows grow fourfold

    def test_topk_skips_masked_rows(self):
        x = np.array([0.1, np.inf * -1, 0.9, 0.5], np.float32)
        self.assertEqual(vectors.topk(x, 2).tolist(), [2, 3])
        self.assertEqual(vectors.topk(np.full(3, -np.inf, np.float32), 2).tolist(), [])

    def test_reset_empties_everything(self):
        s = self.store()
        s.load(0, 0, [])
        self.add(s, 2, 2)
        s.reset()
        self.assertEqual((s.items, s.g.rows(), s.r.rows()), (0, 0, 0))


if __name__ == "__main__":
    unittest.main()
