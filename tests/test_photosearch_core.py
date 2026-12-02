"""Tests for the photo-search modules that need only the standard library and Pillow (photosearch/).

Fixtures are generated here (temporary folders, drawn images); nothing reads the owner's photos or D:\\photo-index.
Run with `uv run --with pytest pytest -q`.
"""
from __future__ import annotations

import io
import json
import os
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PIL import Image  # noqa: E402

from photosearch import catalog as cat  # noqa: E402
from photosearch import config, gpu, imageio, links, peer, scanner, tiles  # noqa: E402


def jpeg_bytes(w=800, h=600, color=(200, 30, 30), exif=None) -> bytes:
    img = Image.new("RGB", (w, h), color)
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=90, exif=exif or b"")
    return buf.getvalue()


class Settings(unittest.TestCase):
    def test_from_dict_normalises_and_ignores_unknown_keys(self):
        s = config.Settings.from_dict({"data_dir": "X", "extensions": ["JPG", ".Png"], "tiles": [3, 1, 1, 0],
                                       "unknown": 1, "thresholds": {"object": 0.5}})
        self.assertEqual(s.extensions, [".jpg", ".png"])
        self.assertEqual(s.tiles, [1, 3])
        self.assertEqual(s.thresholds["object"], 0.5)
        self.assertIn("exact_inliers", s.thresholds)

    def test_round_trip_through_json(self):
        s = config.Settings.from_dict({"data_dir": "X", "port": 9999})
        self.assertEqual(config.Settings.from_dict(json.loads(s.to_json())).port, 9999)

    def test_folders_and_keys_live_in_the_data_dir(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(config.Folders.load(d).roots, [])
            config.Folders(roots=[r"C:\Photos"], exclude=["raw"]).save(d)
            self.assertEqual(config.Folders.load(d).roots, [r"C:\Photos"])
            self.assertEqual(config.load_keys(d, create=False), {})
            keys = config.load_keys(d)
            self.assertEqual(config.load_keys(d), keys)  # stable once created
            self.assertNotEqual(keys["api"], keys["link"])


class CatalogTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.c = cat.Catalog(Path(self.tmp.name) / "catalog.sqlite")
        self.vid = self.c.volume_id("ABCD1234", "Data", "D:\\")

    def tearDown(self):
        self.c.close()
        self.tmp.cleanup()

    def item(self, h=b"h1", files=(), row=0):
        return cat.NewItem(hash=h, file_ids=list(files), width=10, height=10, taken_at=None, gps_lat=None, gps_lon=None,
                           camera=None, size=1, global_row=row, region_start=row * 2, region_count=2)

    def test_new_changed_and_unchanged_files(self):
        s1 = self.c.begin_scan()
        self.assertEqual(self.c.sync_files(self.vid, [("a.jpg", 10, 1), ("b.jpg", 20, 2)], s1), {"added": 2, "changed": 0})
        ids = [f.id for f in self.c.pending()]
        self.c.commit_items([self.item(files=ids)], 1, 2, "m1")
        s2 = self.c.begin_scan()
        self.assertEqual(self.c.sync_files(self.vid, [("a.jpg", 10, 1), ("b.jpg", 21, 3)], s2), {"added": 0, "changed": 1})
        self.assertEqual([f.relpath for f in self.c.pending()], ["b.jpg"])

    def test_gone_only_below_the_scanned_folder(self):
        s1 = self.c.begin_scan()
        self.c.sync_files(self.vid, [(os.path.join("p", "a.jpg"), 1, 1), (os.path.join("q", "b.jpg"), 1, 1)], s1)
        s2 = self.c.begin_scan()
        self.assertEqual(self.c.mark_gone(self.vid, "p", s2), 1)
        self.assertEqual(self.c.count_by_state()["gone"], 1)
        self.assertEqual(self.c.count_by_state()["pending"], 1)

    def test_gone_prefix_treats_like_wildcards_literally(self):
        s1 = self.c.begin_scan()
        self.c.sync_files(self.vid, [(os.path.join("a_b", "1.jpg"), 1, 1), (os.path.join("axb", "2.jpg"), 1, 1)], s1)
        s2 = self.c.begin_scan()
        self.assertEqual(self.c.mark_gone(self.vid, "a_b", s2), 1)

    def test_commit_moves_row_counts_and_dedupes_by_hash(self):
        s = self.c.begin_scan()
        self.c.sync_files(self.vid, [("a.jpg", 1, 1), ("copy.jpg", 1, 1)], s)
        a, b = (f.id for f in self.c.pending())
        (cid,) = self.c.commit_items([self.item(files=[a])], 1, 2, "m1")
        self.assertEqual(self.c.committed_rows(), (1, 2))
        self.assertEqual(self.c.content_by_hash(b"h1"), cid)
        self.c.link_files([b], cid)
        self.assertEqual(len(self.c.files_of(cid)), 2)
        self.assertEqual(self.c.stats()["photos"], 1)

    def test_failed_files_are_not_pending(self):
        s = self.c.begin_scan()
        self.c.sync_files(self.vid, [("bad.jpg", 1, 1)], s)
        self.c.fail_file(self.c.pending()[0].id, "failed", "broken")
        self.assertEqual(self.c.pending(), [])
        self.assertEqual(self.c.failures()[0][2:], ("failed", "broken"))

    def test_rollback_leaves_counts(self):
        s = self.c.begin_scan()
        self.c.sync_files(self.vid, [("a.jpg", 1, 1)], s)
        bad = self.item(files=[self.c.pending()[0].id])
        bad.global_row = None  # NOT NULL: the insert fails inside the transaction
        with self.assertRaises(Exception):
            self.c.commit_items([bad], 5, 10, "m1")
        self.assertEqual(self.c.committed_rows(), (0, 0))


class ScannerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / "photos"
        (self.root / "trip").mkdir(parents=True)
        (self.root / "node_modules").mkdir()
        (self.root / "trip" / "a.jpg").write_bytes(jpeg_bytes())
        (self.root / "trip" / "notes.txt").write_text("x")
        (self.root / "tiny.jpg").write_bytes(b"x" * 10)
        (self.root / "node_modules" / "icon.jpg").write_bytes(jpeg_bytes())
        self.settings = config.Settings.from_dict({"data_dir": str(Path(self.tmp.name) / "index"), "min_bytes": 100})
        self.c = cat.Catalog(Path(self.tmp.name) / "index" / "catalog.sqlite")

    def tearDown(self):
        self.c.close()
        self.tmp.cleanup()

    def test_walk_filters_extensions_sizes_and_excluded_folders(self):
        found = [Path(p).name for p, _, _ in scanner.walk(str(self.root), self.settings)]
        self.assertEqual(found, ["a.jpg"])

    def test_walk_skips_the_index_folder_itself(self):
        idx = Path(self.settings.data_dir)
        (idx / "thumbs").mkdir(parents=True, exist_ok=True)
        (idx / "thumbs" / "1.jpg").write_bytes(jpeg_bytes())
        found = [Path(p).name for p, _, _ in scanner.walk(self.tmp.name, self.settings)]
        self.assertNotIn("1.jpg", found)

    def test_scan_records_then_marks_deleted_files_gone(self):
        res, errors = scanner.scan(self.c, self.settings, [str(self.root)])
        self.assertEqual((res.seen, res.added, errors), (1, 1, []))
        (self.root / "trip" / "a.jpg").unlink()
        res, _ = scanner.scan(self.c, self.settings, [str(self.root)])
        self.assertEqual(res.gone, 1)

    def test_missing_folder_is_offline_and_keeps_entries(self):
        scanner.scan(self.c, self.settings, [str(self.root)])
        res, _ = scanner.scan(self.c, self.settings, [str(Path(self.tmp.name) / "unplugged")])
        self.assertEqual(len(res.offline_roots), 1)
        self.assertEqual(self.c.count_by_state()["gone"], 0)

    def test_nested_roots_are_walked_once(self):
        self.assertEqual(scanner.unique_roots([str(self.root), str(self.root / "trip"), str(self.root)]), [str(self.root)])

    def test_owner_exclusions_by_name_and_path(self):
        res, _ = scanner.scan(self.c, self.settings, [str(self.root)], exclude=["trip"])
        self.assertEqual(res.seen, 0)
        res, _ = scanner.scan(self.c, self.settings, [str(self.root)], exclude=[str(self.root / "trip")])
        self.assertEqual(res.seen, 0)

    @unittest.skipUnless(os.name == "nt", "Windows junctions")
    def test_junctions_are_not_followed(self):
        import subprocess

        outside = Path(self.tmp.name) / "outside"
        outside.mkdir()
        (outside / "secret.jpg").write_bytes(jpeg_bytes())
        r = subprocess.run(["cmd", "/c", "mklink", "/J", str(self.root / "link"), str(outside)], capture_output=True)
        if r.returncode:
            self.skipTest("could not create a junction")
        found = [Path(p).name for p, _, _ in scanner.walk(str(self.root), self.settings)]
        self.assertNotIn("secret.jpg", found)


class ImageIOTests(unittest.TestCase):
    def test_decode_scales_and_reads_size(self):
        d = imageio.decode(jpeg_bytes(3000, 2000), max_side=1024)
        self.assertEqual((d.width, d.height), (3000, 2000))
        self.assertLessEqual(max(d.image.size), 1024)
        self.assertEqual(d.image.mode, "RGB")

    def test_orientation_swaps_reported_size(self):
        exif = Image.Exif()
        exif[0x0112] = 6  # rotate 90
        d = imageio.decode(jpeg_bytes(400, 300, exif=exif.tobytes()))
        self.assertEqual((d.width, d.height), (300, 400))
        self.assertEqual(d.image.size, (300, 400))

    def test_exif_date_and_camera(self):
        exif = Image.Exif()
        exif[0x010F] = "Canon"
        exif[0x0110] = "Canon EOS R6"
        exif[0x0132] = "2023:07:14 18:22:05"
        d = imageio.decode(jpeg_bytes(exif=exif.tobytes()))
        self.assertEqual(d.taken_at, "2023-07-14T18:22:05")
        self.assertEqual(d.camera, "Canon EOS R6")

    def test_small_and_broken_files_are_unsupported(self):
        with self.assertRaises(imageio.Unsupported):
            imageio.decode(jpeg_bytes(100, 100), min_side=320)
        with self.assertRaises(imageio.Unsupported):
            imageio.decode(b"not an image")

    def test_transparent_png_goes_onto_white(self):
        img = Image.new("RGBA", (400, 400), (0, 0, 0, 0))
        buf = io.BytesIO()
        img.save(buf, "PNG")
        d = imageio.decode(buf.getvalue())
        self.assertEqual(d.image.getpixel((5, 5)), (255, 255, 255))

    def test_thumbnail_and_data_uri(self):
        import base64

        d = imageio.decode(jpeg_bytes(1200, 900))
        t = Image.open(io.BytesIO(imageio.thumbnail(d.image)))
        self.assertEqual(max(t.size), 256)
        uri = "data:image/jpeg;base64," + base64.b64encode(jpeg_bytes()).decode()
        self.assertEqual(imageio.from_data_uri(uri).size, (800, 600))
        with self.assertRaises(ValueError):
            imageio.from_data_uri("https://example.com/a.jpg")

    def test_digest_is_stable(self):
        self.assertEqual(imageio.digest(b"abc"), imageio.digest(b"abc"))
        self.assertEqual(len(imageio.digest(b"abc")), 16)


class TileTests(unittest.TestCase):
    def test_square_photo_grid_counts(self):
        self.assertEqual(tiles.count(900, 900, [1]), 1)       # the k=1 tile is the whole photo
        self.assertEqual(tiles.count(900, 900, [2]), 1 + 9)
        self.assertEqual(tiles.count(900, 900, [1, 2, 3]), 1 + 9 + 25)

    def test_wide_photo_gets_more_tiles_along_its_long_side(self):
        b = tiles.boxes(1600, 900, [2])
        xs = {x for x, _, _, _ in b[1:]}
        ys = {y for _, y, _, _ in b[1:]}
        self.assertGreater(len(xs), len(ys))
        for l, t, r, bt in b:
            self.assertTrue(0 <= l < r <= 1600 and 0 <= t < bt <= 900)


class LinkTests(unittest.TestCase):
    def test_round_trip_expiry_and_tamper(self):
        tok = links.make("k", "t", 42, hours=1, now=1000)
        self.assertEqual(links.check("k", tok, "t", now=1001), (42, ""))
        self.assertIsNone(links.check("k", tok, "o", now=1001))        # wrong kind
        self.assertIsNone(links.check("other", tok, "t", now=1001))    # wrong key
        self.assertIsNone(links.check("k", tok, "t", now=1000 + 3601))  # expired
        forged = tok.replace("t2a", "t2b", 1)
        self.assertIsNone(links.check("k", forged, "t", now=1001))

    def test_box_extra(self):
        extra = links.box_extra((0.1, 0.2, 0.5, 0.75))
        tok = links.make("k", "d", 7, hours=1, extra=extra)
        _, got = links.check("k", tok, "d")
        self.assertEqual(links.parse_box(got), (0.1, 0.2, 0.5, 0.75))


class PeerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.pidfile = Path(self.tmp.name) / "open_webui.pid"
        filetime = int((1_700_000_000 + peer.FILETIME_EPOCH) * 1e7)
        self.pidfile.write_text(f"100\nC:\\uv\\python.exe\n{filetime}\n")

    def tearDown(self):
        self.tmp.cleanup()

    def proc(self, pid, parents=(), created=1_700_000_000.4):
        p = SimpleNamespace(pid=pid, create_time=lambda: created)
        p.parents = lambda: list(parents)
        return p

    def conns(self, client_pid, listener_pid):
        return [SimpleNamespace(laddr=("127.0.0.1", 5555), raddr=("127.0.0.1", 9999), pid=1, status="ESTABLISHED"),
                SimpleNamespace(laddr=("127.0.0.1", 5555), raddr=("127.0.0.1", 8190), pid=client_pid, status="ESTABLISHED"),
                SimpleNamespace(laddr=("127.0.0.1", 8190), raddr=("127.0.0.1", 5555), pid=9, status="ESTABLISHED"),
                SimpleNamespace(laddr=("127.0.0.1", 3000), raddr=None, pid=listener_pid, status="LISTEN")]

    def test_filetime_token(self):
        self.assertAlmostEqual(peer.epoch_from_token(str(int((1_700_000_000 + peer.FILETIME_EPOCH) * 1e7))), 1_700_000_000, places=3)

    def test_client_pid_matches_both_ends(self):
        self.assertEqual(peer.client_pid(("127.0.0.1", 5555), 8190, self.conns(2, 200)), 2)

    def test_open_webui_listener_started_by_the_stack_is_allowed(self):
        launcher = self.proc(100)
        procs = {200: self.proc(200, parents=[launcher])}  # the interpreter is the venv launcher's child
        ok, why = peer.check(("127.0.0.1", 5555), 8190, 3000, self.pidfile, self.conns(200, 200), procs.__getitem__)
        self.assertTrue(ok, why)

    def test_child_of_open_webui_is_refused(self):
        procs = {500: self.proc(500, parents=[self.proc(200, parents=[self.proc(100)])])}
        ok, _ = peer.check(("127.0.0.1", 5555), 8190, 3000, self.pidfile, self.conns(500, 200), procs.__getitem__)
        self.assertFalse(ok)

    def test_other_process_is_refused(self):
        procs = {300: self.proc(300, parents=[self.proc(1)]), 200: self.proc(200, parents=[self.proc(100)])}
        ok, why = peer.check(("127.0.0.1", 5555), 8190, 3000, self.pidfile, self.conns(300, 200), procs.__getitem__)
        self.assertFalse(ok)
        self.assertIn("only Open WebUI", why)

    def test_stand_in_on_the_port_is_refused_when_a_pid_file_exists(self):
        procs = {400: self.proc(400, parents=[self.proc(1)])}  # listens on 3000, but is not the recorded process
        ok, why = peer.check(("127.0.0.1", 5555), 8190, 3000, self.pidfile, self.conns(400, 400), procs.__getitem__)
        self.assertFalse(ok)
        reused = {200: self.proc(200, parents=[self.proc(100, created=1_800_000_000)])}  # recorded pid reused later
        self.assertFalse(peer.check(("127.0.0.1", 5555), 8190, 3000, self.pidfile, self.conns(200, 200), reused.__getitem__)[0])

    def test_scheduled_task_mode_without_pid_file_checks_the_listener_only(self):
        procs = {200: self.proc(200)}
        ok, _ = peer.check(("127.0.0.1", 5555), 8190, 3000, None, self.conns(200, 200), procs.__getitem__)
        self.assertTrue(ok)
        self.assertFalse(peer.check(("127.0.0.1", 5555), 8190, 3000, None, self.conns(200, None), procs.__getitem__)[0])

    def test_real_tcp_table_names_this_process(self):
        try:
            import psutil
        except ImportError:
            self.skipTest("psutil missing")
        srv = ThreadingHTTPServer(("127.0.0.1", 0), BaseHTTPRequestHandler)
        port = srv.server_address[1]
        import socket

        s = socket.create_connection(("127.0.0.1", port))
        try:
            conns = psutil.net_connections(kind="tcp")
            self.assertEqual(peer.client_pid(s.getsockname()[:2], port, conns), os.getpid())
            self.assertIn(os.getpid(), peer.listeners(port, conns))
            # this process is both the listener and the client, as Open WebUI is for its Pipe
            ok, why = peer.check(s.getsockname()[:2], port, port, None, conns, psutil.Process)
            self.assertTrue(ok, why)
        finally:
            s.close()
            srv.server_close()


class _Ollama(BaseHTTPRequestHandler):
    models: list = []
    unloaded: list = []

    def do_GET(self):
        body = json.dumps({"models": self.models} if self.path == "/api/ps" else {}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        _Ollama.unloaded.append(json.loads(self.rfile.read(n)))
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"{}")

    def log_message(self, *a):
        pass


class GpuTests(unittest.TestCase):
    def test_durations(self):
        self.assertEqual(gpu.parse_duration("4h"), 14400)
        self.assertEqual(gpu.parse_duration("1h30m"), 5400)
        self.assertEqual(gpu.parse_duration("300"), 300)
        self.assertEqual(gpu.parse_duration("-1"), -1)
        self.assertEqual(gpu.parse_duration("-1m"), -1)
        self.assertIsNone(gpu.parse_duration("soon"))

    def test_nanosecond_times(self):
        self.assertIsNotNone(gpu.parse_time("2026-11-07T14:03:27.123456789+07:00"))

    def test_idle_rules(self):
        now = 10_000.0
        self.assertTrue(gpu.chat_idle(now, [], None, 600, None))
        self.assertFalse(gpu.chat_idle(now, [{}], now - 60, 600, None))
        self.assertTrue(gpu.chat_idle(now, [{}], now - 700, 600, None))
        self.assertFalse(gpu.chat_idle(now, [{}], None, 600, now - 100))
        self.assertTrue(gpu.chat_idle(now, [{}], None, 600, now - 900))

    def test_last_activity_from_expiry(self):
        exp = "2026-11-07T14:00:00+00:00"
        act = gpu.last_activity([{"expires_at": exp}], 3600, None)
        self.assertEqual(act, gpu.parse_time(exp) - 3600)

    def test_gate_unloads_idle_chat_model(self):
        _Ollama.models = [{"name": "qwen3.5:9b", "expires_at": "2000-01-01T00:00:00+00:00"}]
        _Ollama.unloaded = []
        srv = ThreadingHTTPServer(("127.0.0.1", 0), _Ollama)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            gate = gpu.GpuGate(f"http://127.0.0.1:{srv.server_address[1]}", "", "4h", "", 10)
            ok, _ = gate.may_take()
            self.assertTrue(ok)
            self.assertEqual(_Ollama.unloaded, [{"model": "qwen3.5:9b", "keep_alive": 0}])
            self.assertTrue(gate.gave_back())  # the fake still lists the model: chat came back
            self.assertEqual(gate.release(), ["qwen3.5:9b"])
        finally:
            srv.shutdown()
            srv.server_close()

    def test_recent_chat_blocks_the_gate(self):
        future = time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime(time.time() + 4 * 3600 - 60))
        _Ollama.models = [{"name": "qwen3.5:9b", "expires_at": future}]  # used a minute ago
        srv = ThreadingHTTPServer(("127.0.0.1", 0), _Ollama)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            gate = gpu.GpuGate(f"http://127.0.0.1:{srv.server_address[1]}", "", "4h", "", 10)
            self.assertEqual(gate.may_take(), (False, "chat in use"))
        finally:
            srv.shutdown()
            srv.server_close()


if __name__ == "__main__":
    unittest.main()
