"""Putting the service together: index folder, catalog, vectors, models, indexer thread and HTTP server."""
from __future__ import annotations

import os
import shutil
import time
from pathlib import Path

from . import __version__, imageio, links, scanner
from .catalog import Catalog
from .config import Folders, Settings, load_keys
from .peer import PeerCheck
from .query import parse_query
from .search import Items, Searcher
from .server import GROUP_LABELS, details_html, main_error_hook, make_server

try:   # scripts/ is on PYTHONPATH when the stack starts the service (stacklib/photos.py); the self-test runs without it
    from stacklib import usage_log
except ImportError:
    usage_log = None


class PrivateLog:
    """<data_dir>/logs/index-errors.log: the only log that may name files and folders. Rotates at 5 MB."""

    def __init__(self, path: Path, limit: int = 5_000_000):
        self.path, self.limit = path, limit
        path.parent.mkdir(parents=True, exist_ok=True)

    def __call__(self, lines: list[str]) -> None:
        try:
            if self.path.exists() and self.path.stat().st_size > self.limit:
                os.replace(self.path, self.path.with_suffix(".1.log"))
            with open(self.path, "a", encoding="utf-8") as f:
                f.write("\n".join(lines) + "\n")
        except OSError:
            pass


class App:
    def __init__(self, settings: Settings, log=print, peer: PeerCheck | None = None, gate=None, use_gate: bool = True):
        from . import embed
        from .gpu import GpuGate
        from .indexer import Indexer
        from .vectors import Store

        self.s = settings
        self.log = log
        data = Path(settings.data_dir)
        data.mkdir(parents=True, exist_ok=True)
        self.keys = load_keys(data)
        self.private = PrivateLog(data / "logs" / "index-errors.log")
        self.catalog = Catalog(data / "catalog.sqlite")
        self.items = Items()
        self.ready, self.blocked = True, ""
        try:
            dims = embed.model_dims(settings)
        except Exception as e:  # noqa: BLE001 - models not downloaded yet
            self.ready = False
            self.blocked = "the models are not downloaded; run `uv run scripts/stack.py photos install`"
            self.private([f"model check failed: {type(e).__name__}: {e}"])
            dims = (1152, 768)
        self.model_version = embed.model_version(settings)
        self.store = Store(data / "vectors", *dims)
        rows = self.catalog.items()
        stored_version = self.catalog.meta("model_version")
        if self.ready and stored_version and stored_version != self.model_version and rows:
            self.blocked = "the index was built with other models; rebuild it with `uv run scripts/stack.py photos index --rebuild`"
        elif self.ready:
            self.catalog.set_meta("model_version", self.model_version)
        g_rows, r_rows = len(rows), sum(int(r[4]) for r in rows)
        if self.ready and not self.blocked:  # without the models the row widths are unknown: leave the files alone
            self.store.recover(g_rows, r_rows)
            problem = self.store.check_dims(g_rows, r_rows)
            if problem:
                self.blocked = problem
        if not self.blocked:
            self.store.load(g_rows, r_rows, [int(r[4]) for r in rows])
        self.items.load(rows, self.catalog.live_contents())
        self.enc = embed.Encoders(settings, log)
        self.gate = gate if gate is not None else (
            GpuGate(settings.ollama_url, settings.comfyui_url, settings.keep_alive, settings.traces_dir,
                    settings.yield_idle_minutes) if use_gate else None)
        self.indexer = Indexer(settings, self.catalog, self.store, self.items, self.enc, self.gate, self.model_version,
                               log=log, private_log=self.private)
        self.indexer.blocked = self.blocked
        self.searcher = Searcher(settings, self.catalog, self.store, self.items, self.enc, log)
        self.peer = peer or PeerCheck(settings.port, settings.open_webui_port, settings.open_webui_pidfile, settings.peer_check)
        self.base = f"http://127.0.0.1:{settings.port}"

    # ---------------------------------------------------------------- status and control
    def status(self) -> dict:
        st = self.catalog.stats()
        mounted = scanner.mounted_volumes()
        volumes = [{"letter": (v["mount"] or "?")[0].upper(), "online": v["serial"] in mounted,
                    "photos": st["per_volume"].get(v["id"], 0)} for v in self.catalog.volumes()]
        return {
            "version": __version__, "ready": self.ready, "blocked": self.blocked, "photos": st["photos"],
            "files": st["files"], "pending_now": self.catalog.count_pending(list(mounted)), "volumes": volumes,
            "folders": len(Folders.load(self.s.data_dir).roots), "indexing": self.indexer.status(),
            "models": self.enc.loaded(), "gpu": self.s.gpu,
        }

    def control(self, action: str) -> tuple[bool, str]:
        if action == "scan":
            self.indexer.request_scan()
            return True, "scanning the folders"
        if action == "pause":
            self.indexer.pause()
            return True, "paused"
        if action == "resume":
            self.indexer.resume()
            return True, "resumed"
        if action == "retry":
            n = self.catalog.retry_failed()
            self.indexer.request_scan()
            return True, f"{n} photos will be tried again"
        if action == "rebuild":
            return self.rebuild()
        return False, f"unknown action {action!r}"

    def rebuild(self) -> tuple[bool, str]:
        if not self.ready:
            return False, self.blocked
        self.indexer.pause()
        time.sleep(1)
        self.catalog.reset_index(self.model_version)
        self.store.reset()
        self.items.load([], {})
        self.blocked = self.indexer.blocked = ""
        self.indexer.resume()
        self.indexer.request_scan()
        return True, "the index is being rebuilt with the current models"

    # ---------------------------------------------------------------- search
    def search(self, body: dict) -> tuple[int, dict]:
        if self.blocked:
            return 503, {"error": self.blocked}
        text = str(body.get("text") or "")[:1000]
        query, filters = parse_query(text)
        top = int(filters.get("top") or body.get("top") or 24)
        top = max(1, min(100, top))
        photo = bool(body.get("image"))
        try:
            if photo:
                ans = self.searcher.image(imageio.from_data_uri(str(body["image"])), query, filters, top)
            elif query:
                ans = self.searcher.text(query, filters, top)
            else:
                return 400, {"error": "describe the photo, or attach a photo or a crop of one"}
        except ValueError as e:
            return 400, {"error": str(e)}
        if usage_log:   # one record per search: its kind, time and number of results; never the query or a path
            model = self.s.text_model.split("/")[-1]
            usage_log.record("photo-search", f"{model} + {self.s.region_model.split('/')[-1]}" if photo else model,
                             "embedding", client=self.s.usage_client or "Open WebUI", latency_ms=ans.took_ms,
                             images=1 if photo else 0,
                             detail={"query": "photo" if photo else "words",
                                     "results": sum(len(h) for _k, h in ans.groups)})
        groups = [{"kind": kind, "label": GROUP_LABELS[kind], "items": [self._links(h) for h in hits]}
                  for kind, hits in ans.groups]
        st = self.indexer.status()
        return 200, {"took_ms": ans.took_ms, "searched": ans.searched, "groups": groups,
                     "notes": ans.notes + self._notes(),
                     "index": {"state": st["state"], "pending": self.catalog.count_pending(list(scanner.mounted_volumes())),
                               "folders": len(Folders.load(self.s.data_dir).roots)}}

    def _links(self, h) -> dict:
        key, hours = self.keys["link"], self.s.link_hours
        out = {"thumb": f"{self.base}/t/{links.make(key, 't', h.item_id, hours)}",
               "open": f"{self.base}/o/{links.make(key, 'o', h.item_id, hours)}",
               "details": f"{self.base}/d/{links.make(key, 'd', h.item_id, hours, extra=links.box_extra(h.box))}",
               "score": round(h.score, 3), "kind": h.kind}
        if h.inliers:
            out["inliers"] = h.inliers
        return out

    def _notes(self) -> list[str]:
        st = self.catalog.stats()
        mounted = scanner.mounted_volumes()
        notes = []
        for v in self.catalog.volumes():
            n = st["per_volume"].get(v["id"], 0)
            if n and v["serial"] not in mounted:
                notes.append(f"{n} photos are on drive {(v['mount'] or '?')[0].upper()}:, which is not connected; "
                             "they are searched but cannot be opened or checked for exact copies")
        return notes

    # ---------------------------------------------------------------- links
    def thumbnail(self, item_id: int) -> bytes | None:
        from .indexer import thumb_path

        item = self.catalog.item(item_id)
        if not item:
            return None
        p = thumb_path(Path(self.s.data_dir) / "thumbs", item["hash"])
        return p.read_bytes() if p.exists() else None

    def _online_path(self, content_id: int) -> str | None:
        mounted = scanner.mounted_volumes()
        for f in self.catalog.files_of(content_id):
            if f["serial"] in mounted:
                path = scanner.full_path(mounted[f["serial"]], f["relpath"])
                if path and os.path.isfile(path):
                    return path
        return None

    def original(self, item_id: int) -> tuple[bytes, str] | None:
        item = self.catalog.item(item_id)
        path = self._online_path(item["content_id"]) if item else None
        return imageio.for_browser(path) if path else None

    def details_page(self, item_id: int, box) -> str:
        item = self.catalog.item(item_id) or {}
        files = self.catalog.files_of(item["content_id"]) if item else []
        key, hours = self.keys["link"], self.s.link_hours
        open_url = f"/o/{links.make(key, 'o', item_id, hours)}"
        img_url = open_url if self._online_path(item.get("content_id", 0)) else f"/t/{links.make(key, 't', item_id, hours)}"
        return details_html(item, files, scanner.mounted_volumes(), img_url, open_url, box)


def lower_priority() -> None:
    """Indexing must not make the desktop sluggish: below-normal priority, half the cores for torch."""
    try:
        import psutil

        p = psutil.Process()
        p.nice(psutil.BELOW_NORMAL_PRIORITY_CLASS if os.name == "nt" else 10)
    except Exception:  # noqa: BLE001
        pass
    try:
        import torch

        torch.set_num_threads(max(2, (os.cpu_count() or 4) // 2))
    except Exception:  # noqa: BLE001
        pass


def serve(settings: Settings) -> None:
    os.environ.setdefault("HF_HUB_OFFLINE", "1")
    os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")
    if settings.hf_home:
        os.environ["HF_HOME"] = settings.hf_home
    lower_priority()
    app = App(settings)
    main_error_hook(app.private)
    srv = make_server(app, settings.host, settings.port)
    print(f"[service] photo search {__version__} on http://{settings.host}:{settings.port}; "
          f"{len(app.items)} photos indexed; {'ready' if not app.blocked else 'blocked: ' + app.blocked}", flush=True)
    app.indexer.start()
    try:
        srv.serve_forever()
    finally:
        app.indexer.stop()
        srv.server_close()
        app.catalog.close()


def remove_index(data_dir: str) -> None:
    """Delete vectors and thumbnails (used by the self-test's temporary folders only)."""
    for sub in ("vectors", "thumbs"):
        shutil.rmtree(Path(data_dir) / sub, ignore_errors=True)
