"""Tests for the photo-search HTTP layer (photosearch/server.py) with a fake app: keys, the caller check, the Host
check, signed links and the details page. No models, no numpy.

Run with `uv run --with pytest pytest -q`.
"""
from __future__ import annotations

import json
import sys
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from photosearch import links, server  # noqa: E402


class FakePeer:
    def __init__(self):
        self.ok = True

    def allowed(self, client):
        return (True, "open-webui") if self.ok else (False, "only Open WebUI's Photo search model may search")


class FakeIndexer:
    def __init__(self):
        self.scans = 0

    def request_scan(self):
        self.scans += 1


class FakeApp:
    def __init__(self):
        self.keys = {"api": "api-key", "link": "link-key"}
        self.peer = FakePeer()
        self.indexer = FakeIndexer()
        self.private_lines = []
        self.searches = []

    def private(self, lines):
        self.private_lines += lines

    def status(self):
        return {"photos": 3}

    def control(self, action):
        return (action in ("scan", "pause"), action)

    def search(self, body):
        self.searches.append(body)
        return 200, {"groups": []}

    def thumbnail(self, item_id):
        return b"\xff\xd8jpeg" if item_id == 7 else None

    def original(self, item_id):
        return (b"\xff\xd8orig", "image/jpeg") if item_id == 7 else None

    def details_page(self, item_id, box):
        return f"<p>item {item_id} box {box}</p>"


class ServerTests(unittest.TestCase):
    def setUp(self):
        self.app = FakeApp()
        self.srv = server.make_server(self.app, "127.0.0.1", 0)
        self.port = self.srv.server_address[1]
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()

    def call(self, method, path, body=None, key="api-key", headers=None):
        url = f"http://127.0.0.1:{self.port}{path}"
        data = json.dumps(body).encode() if body is not None else (b"{}" if method == "POST" else None)
        h = {"Content-Type": "application/json", **({"Authorization": f"Bearer {key}"} if key else {}), **(headers or {})}
        req = urllib.request.Request(url, data=data, method=method, headers=h)
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return r.status, r.read(), dict(r.headers)
        except urllib.error.HTTPError as e:
            return e.code, e.read(), dict(e.headers)

    def test_health_needs_no_key(self):
        code, body, _ = self.call("GET", "/healthz", key=None)
        self.assertEqual((code, json.loads(body)["ok"]), (200, True))

    def test_status_and_control_need_the_key(self):
        self.assertEqual(self.call("GET", "/v1/status", key=None)[0], 401)
        self.assertEqual(self.call("GET", "/v1/status", key="wrong")[0], 401)
        self.assertEqual(self.call("GET", "/v1/status")[0], 200)
        self.assertEqual(self.call("POST", "/v1/index", {"action": "scan"})[0], 200)
        self.assertEqual(self.call("POST", "/v1/index", {"action": "nope"})[0], 400)
        self.assertEqual(self.call("POST", "/v1/config/reload", {})[0], 200)
        self.assertEqual(self.app.indexer.scans, 1)

    def test_search_needs_the_key_and_open_webui(self):
        self.assertEqual(self.call("POST", "/v1/search", {"text": "x"}, key=None)[0], 401)
        self.app.peer.ok = False
        code, body, _ = self.call("POST", "/v1/search", {"text": "x"})
        self.assertEqual(code, 403)
        self.assertIn("only Open WebUI", json.loads(body)["error"])
        self.assertEqual(self.app.searches, [])
        self.app.peer.ok = True
        self.assertEqual(self.call("POST", "/v1/search", {"text": "x"})[0], 200)

    def test_foreign_host_header_is_refused(self):
        self.assertEqual(self.call("GET", "/healthz", key=None, headers={"Host": "evil.example:8190"})[0], 403)

    def test_signed_links(self):
        key = self.app.keys["link"]
        code, body, h = self.call("GET", f"/t/{links.make(key, 't', 7, 1)}", key=None)
        self.assertEqual((code, h["Content-Type"]), (200, "image/jpeg"))
        self.assertEqual(self.call("GET", f"/t/{links.make(key, 't', 8, 1)}", key=None)[0], 404)
        self.assertEqual(self.call("GET", f"/t/{links.make('other', 't', 7, 1)}", key=None)[0], 404)
        self.assertEqual(self.call("GET", f"/t/{links.make(key, 'o', 7, 1)}", key=None)[0], 404)  # wrong kind
        code, body, h = self.call("GET", f"/d/{links.make(key, 'd', 7, 1, extra=links.box_extra((0.1, 0.2, 0.3, 0.4)))}", key=None)
        self.assertEqual(code, 200)
        self.assertIn(b"box (0.1, 0.2, 0.3, 0.4)", body)
        self.assertIn("default-src 'none'", h["Content-Security-Policy"])
        self.assertEqual(self.call("GET", f"/d/{links.make(key, 'd', 7, -1)}", key=None)[0], 410)  # expired

    def test_responses_never_carry_cors_headers(self):
        _, _, h = self.call("GET", "/healthz", key=None)
        self.assertNotIn("Access-Control-Allow-Origin", h)


class DetailsPage(unittest.TestCase):
    def test_escapes_paths_and_marks_unplugged_drives(self):
        item = {"taken_at": "2023-07-14T18:22:05", "camera": "<b>cam</b>", "width": 4000, "height": 3000, "bytes": 5_000_000}
        files = [{"serial": "AAAA", "mount": "D:\\", "relpath": "trip\\<img>.jpg"}, {"serial": "BBBB", "mount": "E:\\", "relpath": "x.jpg"}]
        page = server.details_html(item, files, {"AAAA": "D:\\"}, "/o/tok", "/o/tok", (0.1, 0.1, 0.5, 0.5))
        self.assertIn("&lt;img&gt;.jpg", page)
        self.assertIn("&lt;b&gt;cam&lt;/b&gt;", page)
        self.assertIn("drive not connected", page)
        self.assertIn("outline:3px solid", page)


if __name__ == "__main__":
    unittest.main()
