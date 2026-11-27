"""Tests for the Open WebUI "Photo search" Pipe (config/openwebui/functions/photo_search.py), against a stub service.

Run with `uv run --with pytest pytest -q`.
"""
from __future__ import annotations

import asyncio
import importlib.util
import json
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

PIPE = Path(__file__).resolve().parents[1] / "config" / "openwebui" / "functions" / "photo_search.py"
spec = importlib.util.spec_from_file_location("photo_search_pipe", PIPE)
pipe_mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pipe_mod)

RESULT = {
    "took_ms": 812, "searched": 1234,
    "index": {"state": "idle", "pending": 0, "folders": 2},
    "notes": ["5 photos are on drive E:, which is not connected"],
    "groups": [
        {"kind": "exact", "label": "Exact copy or crop", "items": [
            {"thumb": "http://127.0.0.1:8190/t/t1.x.s", "details": "http://127.0.0.1:8190/d/d1.x.s", "open": "o", "score": 0.8, "kind": "exact", "inliers": 140}]},
        {"kind": "similar", "label": "Similar", "items": [
            {"thumb": f"http://127.0.0.1:8190/t/t{i}.x.s", "details": f"http://127.0.0.1:8190/d/d{i}.x.s", "open": "o", "score": 0.61, "kind": "similar"}
            for i in range(2, 8)]},
        {"kind": "object", "label": "Same object", "items": []},
    ],
}


class Stub(BaseHTTPRequestHandler):
    seen: list = []
    reply = (200, RESULT)

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        Stub.seen.append((self.headers.get("Authorization"), json.loads(self.rfile.read(n))))
        code, body = Stub.reply
        data = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *a):
        pass


class Messages(unittest.TestCase):
    def test_plain_text(self):
        self.assertEqual(pipe_mod.last_user_parts([{"role": "user", "content": " red bicycle "}]), ("red bicycle", None))

    def test_parts_with_an_image(self):
        msgs = [{"role": "user", "content": "old"},
                {"role": "assistant", "content": "x"},
                {"role": "user", "content": [{"type": "text", "text": "this mug"},
                                             {"type": "image_url", "image_url": {"url": "data:image/png;base64,AAA"}}]}]
        self.assertEqual(pipe_mod.last_user_parts(msgs), ("this mug", "data:image/png;base64,AAA"))

    def test_image_in_files(self):
        msgs = [{"role": "user", "content": "", "files": [{"type": "image", "url": "/api/v1/files/1234abcd-0000/content"}]}]
        self.assertEqual(pipe_mod.last_user_parts(msgs)[1], "/api/v1/files/1234abcd-0000/content")


class Render(unittest.TestCase):
    def test_groups_tables_and_no_paths(self):
        md = pipe_mod.render(RESULT, 24)
        self.assertIn("Searched 1,234 photos", md)
        self.assertIn("### Exact copy or crop (1)", md)
        self.assertIn("### Similar (6)", md)
        self.assertNotIn("Same object", md)  # empty groups are left out
        self.assertIn("[![match 1](http://127.0.0.1:8190/t/t1.x.s)](http://127.0.0.1:8190/d/d1.x.s)", md)
        self.assertIn("exact · 140 points", md)
        self.assertIn("> 5 photos are on drive E:", md)
        self.assertEqual(md.count("|:-:|:-:|:-:|:-:|"), 2)  # one table per group

    def test_no_folders_yet(self):
        md = pipe_mod.render({"searched": 0, "groups": [], "index": {"folders": 0}}, 24)
        self.assertIn("No folders are chosen yet", md)


class PipeCalls(unittest.TestCase):
    def setUp(self):
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), Stub)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.tmp = tempfile.TemporaryDirectory()
        key_file = Path(self.tmp.name) / "keys.json"
        key_file.write_text(json.dumps({"api": "secret-key", "link": "l"}))
        self.pipe = pipe_mod.Pipe()
        self.pipe.valves = self.pipe.Valves(service_url=f"http://127.0.0.1:{self.srv.server_address[1]}", key_file=str(key_file))
        Stub.seen, Stub.reply = [], (200, RESULT)

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()
        self.tmp.cleanup()

    def run_pipe(self, messages, **kw):
        events = []

        async def emit(e):
            events.append(e)

        out = asyncio.run(self.pipe.pipe({"messages": messages}, __event_emitter__=emit, **kw))
        return out, events

    def test_text_search_sends_the_key_from_the_file(self):
        out, events = self.run_pipe([{"role": "user", "content": "beach sunset after:2023"}])
        self.assertIn("Searched 1,234 photos", out)
        auth, body = Stub.seen[0]
        self.assertEqual(auth, "Bearer secret-key")
        self.assertEqual(body["text"], "beach sunset after:2023")
        self.assertNotIn("image", body)
        self.assertTrue(events[-1]["data"]["done"])

    def test_background_tasks_never_reach_the_service(self):
        out, _ = self.run_pipe([{"role": "user", "content": "x"}], __task__="title_generation")
        self.assertEqual(json.loads(out), {"title": "Photo search"})
        self.assertEqual(Stub.seen, [])

    def test_refusals_and_downtime_are_explained(self):
        Stub.reply = (403, {"error": "only Open WebUI's Photo search model may search"})
        out, _ = self.run_pipe([{"role": "user", "content": "x"}])
        self.assertIn("refused", out)
        self.pipe.valves.service_url = "http://127.0.0.1:9"  # nothing listens there
        out, _ = self.run_pipe([{"role": "user", "content": "x"}])
        self.assertIn("not running", out)

    def test_empty_message_asks_for_input(self):
        out, _ = self.run_pipe([{"role": "user", "content": "  "}])
        self.assertIn("Describe the photo", out)
        self.assertEqual(Stub.seen, [])


if __name__ == "__main__":
    unittest.main()
