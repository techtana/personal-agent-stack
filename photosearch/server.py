"""The HTTP side: a small JSON API on 127.0.0.1 plus the signed thumbnail, original and details links.

  GET  /healthz             no data; the stack's health check
  GET  /v1/status           key: counts, progress, drives by letter (no paths, labels or file names)
  POST /v1/index            key: {"action": "scan" | "pause" | "resume" | "retry" | "rebuild"}
  POST /v1/config/reload    key: the owner changed the folders in the tray
  POST /v1/search           key + caller is Open WebUI (peer.py): {"text"?, "image"?: data URI, "top"?}
  GET  /t/<token>           thumbnail        (links are signed and expire after link_hours; links.py)
  GET  /o/<token>           original photo (HEIC and TIFF converted to JPEG)
  GET  /d/<token>           details page: where the photo is, its date and camera, the match box

Requests whose Host header is not this machine's loopback address are refused (DNS rebinding), there are no CORS
headers, and the request log names only the route family and status, never a token or a path.
"""
from __future__ import annotations

import hmac
import html
import json
import sys
import time
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

from . import __version__, imageio, links, scanner
from .query import parse_query

MAX_BODY = 48 * 1024 * 1024
GROUP_LABELS = {"exact": "Exact copy or crop", "object": "Same object", "similar": "Similar", "text": "Matches"}


class PhotoServer(ThreadingHTTPServer):
    daemon_threads = True
    app = None

    def handle_error(self, request, client_address):  # tracebacks carry paths: private log only
        if self.app:
            self.app.private(["request error:", traceback.format_exc()])
        print("[http] request failed (details in the private log)", flush=True)


def make_server(app, host: str, port: int) -> PhotoServer:
    srv = PhotoServer((host, port), Handler)
    srv.app = app
    return srv


class Handler(BaseHTTPRequestHandler):
    server_version = "photosearch"
    sys_version = ""
    protocol_version = "HTTP/1.1"

    @property
    def app(self):
        return self.server.app

    # ---------------------------------------------------------------- plumbing
    def log_message(self, fmt, *args):
        pass  # replaced by _log, which never prints a path or token

    def _log(self, code: int, t0: float) -> None:
        family = "/" + (urlsplit(self.path).path.strip("/").split("/")[0] or "")
        print(f"[http] {self.command} {family} {code} {int((time.time() - t0) * 1000)} ms", flush=True)

    def _host_ok(self) -> bool:
        host = (self.headers.get("Host") or "").lower()
        port = self.server.server_address[1]
        return not host or host in {f"127.0.0.1:{port}", f"localhost:{port}", f"[::1]:{port}"}

    def _send(self, code: int, body: bytes, ctype: str, extra: dict | None = None) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, code: int, obj) -> None:
        self._send(code, json.dumps(obj).encode(), "application/json", {"Cache-Control": "no-store"})

    def _authorised(self) -> bool:
        got = self.headers.get("Authorization", "")
        want = f"Bearer {self.app.keys['api']}"
        return hmac.compare_digest(got.encode(), want.encode())

    def _body(self) -> dict | None:
        n = int(self.headers.get("Content-Length") or 0)
        if n > MAX_BODY:
            return None
        raw = self.rfile.read(n) if n else b"{}"
        try:
            return json.loads(raw or b"{}")
        except ValueError:
            return None

    # ---------------------------------------------------------------- routes
    def do_GET(self):
        t0 = time.time()
        code = self._route_get()
        self._log(code, t0)

    def do_POST(self):
        t0 = time.time()
        code = self._route_post()
        self._log(code, t0)

    def _route_get(self) -> int:
        if not self._host_ok():
            self._json(403, {"error": "bad host"})
            return 403
        path = urlsplit(self.path).path
        if path == "/healthz":
            self._json(200, {"ok": True, "version": __version__})
            return 200
        if path == "/v1/status":
            if not self._authorised():
                self._json(401, {"error": "key required"})
                return 401
            self._json(200, self.app.status())
            return 200
        parts = path.strip("/").split("/")
        if len(parts) == 2 and parts[0] in ("t", "o", "d"):
            return self._link(parts[0], parts[1])
        self._json(404, {"error": "not found"})
        return 404

    def _route_post(self) -> int:
        if not self._host_ok():
            self._json(403, {"error": "bad host"})
            return 403
        path = urlsplit(self.path).path
        if not self._authorised():
            self._json(401, {"error": "key required"})
            return 401
        body = self._body()
        if body is None:
            self._json(400, {"error": "bad or oversized body"})
            return 400
        if path == "/v1/index":
            ok, msg = self.app.control(str(body.get("action", "")))
            self._json(200 if ok else 400, {"ok": ok, "message": msg})
            return 200 if ok else 400
        if path == "/v1/config/reload":
            self.app.indexer.request_scan()
            self._json(200, {"ok": True})
            return 200
        if path == "/v1/search":
            allowed, why = self.app.peer.allowed(self.client_address[:2])
            if not allowed:
                self._json(403, {"error": why})
                return 403
            code, obj = self.app.search(body)
            self._json(code, obj)
            return code
        self._json(404, {"error": "not found"})
        return 404

    def _link(self, kind: str, token: str) -> int:
        got = links.check(self.app.keys["link"], token, kind)
        if not got:
            self._send(410 if kind == "d" else 404, EXPIRED.encode(), "text/html; charset=utf-8")
            return 410
        item_id, extra = got
        try:
            if kind == "t":
                data = self.app.thumbnail(item_id)
                if data is None:
                    self._send(404, b"", "image/jpeg")
                    return 404
                self._send(200, data, "image/jpeg", {"Cache-Control": "private, max-age=3600"})
                return 200
            if kind == "o":
                got = self.app.original(item_id)
                if got is None:
                    self._send(404, NOT_CONNECTED.encode(), "text/html; charset=utf-8")
                    return 404
                self._send(200, got[0], got[1], {"Cache-Control": "private, max-age=600"})
                return 200
            page = self.app.details_page(item_id, links.parse_box(extra) if extra else None)
            self._send(200, page.encode(), "text/html; charset=utf-8",
                       {"Cache-Control": "no-store", "Content-Security-Policy": "default-src 'none'; img-src 'self'; style-src 'unsafe-inline'"})
            return 200
        except Exception:  # noqa: BLE001
            self.app.private(["link error:", traceback.format_exc()])
            self._send(500, b"", "text/plain")
            return 500


EXPIRED = ("<!doctype html><meta charset=utf-8><title>Link expired</title><body style='font:15px system-ui;margin:2em'>"
           "<p>This photo link has expired. Search again in Open WebUI's Photo search to get fresh links.</p>")
NOT_CONNECTED = ("<!doctype html><meta charset=utf-8><title>Not connected</title><body style='font:15px system-ui;margin:2em'>"
                 "<p>The drive that holds this photo is not connected.</p>")


def details_html(item: dict, files: list[dict], mounted: dict[str, str], img_url: str, open_url: str,
                 box: tuple[float, float, float, float] | None) -> str:
    """The details page. Everything personal shown here is served live by this process and never stored in a chat."""
    e = html.escape
    rows = []
    for f in files:
        mount = mounted.get(f["serial"])
        where = scanner.full_path(mount, f["relpath"]) if mount else f"{(f['mount'] or '?:')}{f['relpath']}"
        rows.append(f"<li><code>{e(where)}</code>{'' if mount else ' <em>(drive not connected)</em>'}</li>")
    facts = []
    if item.get("taken_at"):
        facts.append(("Taken", item["taken_at"].replace("T", " ")))
    if item.get("camera"):
        facts.append(("Camera", item["camera"]))
    if item.get("width"):
        facts.append(("Size", f"{item['width']} x {item['height']} px, {item.get('bytes', 0) / 1e6:.1f} MB"))
    if item.get("gps_lat") is not None:
        facts.append(("Location", f"{item['gps_lat']:.5f}, {item['gps_lon']:.5f}"))
    overlay = ""
    if box:
        l, t, r, b = box
        overlay = (f"<div style='position:absolute;left:{l * 100:.1f}%;top:{t * 100:.1f}%;width:{(r - l) * 100:.1f}%;"
                   f"height:{(b - t) * 100:.1f}%;outline:3px solid #f5b400;box-shadow:0 0 0 9999px rgba(0,0,0,.35)'></div>")
    return f"""<!doctype html><html lang=en><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1">
<title>Photo details</title>
<style>
:root{{color-scheme:light dark;--ink:#1b1b1a;--muted:#5d5c57;--bg:#f6f6f4;--card:#fff;--line:#deddd6}}
@media (prefers-color-scheme:dark){{:root{{--ink:#eeede9;--muted:#a9a8a0;--bg:#151514;--card:#1e1e1d;--line:#34342f}}}}
body{{margin:0;background:var(--bg);color:var(--ink);font:15px/1.5 system-ui,"Segoe UI",sans-serif}}
main{{max-width:960px;margin:0 auto;padding:16px}}
.photo{{position:relative;display:inline-block;max-width:100%}} .photo img{{display:block;max-width:100%;max-height:70vh;border-radius:6px}}
.card{{background:var(--card);border:1px solid var(--line);border-radius:8px;padding:12px 16px;margin-top:14px}}
dt{{color:var(--muted)}} dd{{margin:0 0 6px}} code{{word-break:break-all}} a{{color:inherit}}
</style>
<main>
<div class=photo><img src="{e(img_url)}" alt="Matched photo">{overlay}</div>
<p><a href="{e(open_url)}">Open full size</a></p>
<div class=card><strong>Where it is</strong><ul>{''.join(rows) or '<li>No copy found any more.</li>'}</ul></div>
<div class=card><dl>{''.join(f'<dt>{e(k)}</dt><dd>{e(v)}</dd>' for k, v in facts) or '<dd>No date or camera recorded.</dd>'}</dl></div>
<p style="color:var(--muted)">This page is served by your own computer; the chat holds only an expiring link to it.</p>
</main></html>"""


def main_error_hook(private) -> None:
    """Uncaught exceptions (with paths) go to the private log; stdout gets one line."""
    import threading

    def hook(exc_type, exc, tb):
        private(["uncaught:", "".join(traceback.format_exception(exc_type, exc, tb))])
        print(f"[service] error {exc_type.__name__} (details in the private log)", flush=True)

    sys.excepthook = hook
    threading.excepthook = lambda a: hook(a.exc_type, a.exc_value, a.exc_traceback)


__all__ = ["make_server", "details_html", "GROUP_LABELS", "parse_query", "main_error_hook"]
