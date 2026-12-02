"""The indexer thread: scan the chosen folders, then turn pending photos into vectors, batch by batch.

States: idle, scanning, indexing (cpu or cuda), waiting (many photos pending, waiting for chat to be idle so it can
take the GPU), paused (by the owner), yielded (chat or media came back while it held the GPU), error.

Policy (owner decision P3): a backlog of `bulk_threshold` photos or more is indexed on the GPU once chat has been idle
for `yield_idle_minutes`; taking the GPU unloads Ollama's models. Between batches the indexer checks whether chat or
ComfyUI came back and, if so, frees its GPU memory and waits for the next idle stretch. Smaller backlogs run on the
CPU. When a bulk run ends, the chat model it unloaded is loaded again with the gateway's options.

Each batch: read and hash (copies of an indexed photo are only linked), decode, thumbnail, embed, append the vectors,
then commit the catalog rows. Per-file problems are recorded in the catalog and written, with paths, only to
<data_dir>/logs/index-errors.log; the service log gets counts and timings.
"""
from __future__ import annotations

import json
import os
import threading
import time
import traceback
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

from . import imageio, scanner, tiles
from .catalog import Catalog, FileRow, NewItem
from .config import Folders, Settings
from .gpu import GpuGate
from .search import Items
from .vectors import Store

try:   # scripts/ is on PYTHONPATH when the stack starts the service (stacklib/photos.py); the self-test runs without it
    from stacklib import usage_log
except ImportError:
    usage_log = None

DECODE_WORKERS = 4


class Indexer(threading.Thread):
    def __init__(self, settings: Settings, catalog: Catalog, store: Store, items: Items, encoders, gate: GpuGate | None,
                 model_version: str, log=print, private_log=None):
        super().__init__(name="indexer", daemon=True)
        self.s, self.catalog, self.store, self.items, self.enc, self.gate = settings, catalog, store, items, encoders, gate
        self.model_version = model_version
        self.log = log
        self.private_log = private_log or (lambda lines: None)
        self.wake = threading.Event()
        self.stop_flag = threading.Event()
        self.paused = False
        self.scan_requested = True
        self.state = "idle"
        self.why = ""
        self.device = ""
        self.run_done = 0
        self.run_total = 0
        self.rate = 0.0
        self.last_scan_at = 0.0
        self.last_scan: dict = {}
        self.error = ""
        self.blocked = ""   # set when the index cannot be used with these models (dimension mismatch)
        self.online: list[str] = []  # serials of the volumes connected now
        # The models as the Usage tab names them: SigLIP 2 for the whole photo, DINOv2 for its tiles.
        self.model_names = (f"{settings.text_model.split('/')[-1]} + {settings.region_model.split('/')[-1]}")

    # ---------------------------------------------------------------- control
    def request_scan(self) -> None:
        self.scan_requested = True
        self.wake.set()

    def pause(self) -> None:
        self.paused = True
        self.wake.set()

    def resume(self) -> None:
        self.paused = False
        self.wake.set()

    def stop(self) -> None:
        self.stop_flag.set()
        self.wake.set()

    def status(self) -> dict:
        return {"state": self.state, "why": self.why, "device": self.device, "done": self.run_done, "total": self.run_total,
                "rate": round(self.rate, 2), "paused": self.paused, "last_scan": self.last_scan,
                "last_scan_at": self.last_scan_at, "error": self.error or self.blocked}

    def _set(self, state: str, why: str = "") -> None:
        if (state, why) != (self.state, self.why):
            self.state, self.why = state, why
            self.log(f"[index] {state}{': ' + why if why else ''}")

    # ---------------------------------------------------------------- loop
    def run(self) -> None:
        while not self.stop_flag.is_set():
            try:
                self._step()
            except Exception as e:  # noqa: BLE001 - keep the service up; the private log has the trace
                self.error = f"{type(e).__name__}"
                self._set("error", self.error)
                self.private_log(["indexer error:", traceback.format_exc()])
                self._release_gpu()
                self.wake.wait(60)
                self.wake.clear()

    def _step(self) -> None:
        if self.blocked:
            self._set("error", self.blocked)
            self.wake.wait(300)
            self.wake.clear()
            return
        if self.paused:
            self._release_gpu()
            self._set("paused")
            self.wake.wait(60)
            self.wake.clear()
            return
        due = time.time() - self.last_scan_at >= self.s.rescan_minutes * 60
        if self.scan_requested or due:
            self.scan_requested = False
            self._scan()
        self.online = list(scanner.mounted_volumes())
        pending = self.catalog.count_pending(self.online)
        if not pending:
            self._release_gpu()
            self.enc.unload_if_idle()
            self._set("idle")
            self.wake.wait(min(300, max(30, self.s.rescan_minutes * 60 - (time.time() - self.last_scan_at))))
            self.wake.clear()
            return
        device = self._choose_device(pending)
        if not device:
            self.wake.wait(60)  # waiting for chat to be idle
            self.wake.clear()
            return
        self._index(device, pending)

    def _scan(self) -> None:
        folders = Folders.load(self.s.data_dir)
        if not folders.roots:
            self.last_scan_at = time.time()
            self.last_scan = {"roots": 0}
            return
        self._set("scanning")
        t = time.time()
        res, errors = scanner.scan(self.catalog, self.s, folders.roots, folders.exclude,
                                   should_stop=lambda: self.stop_flag.is_set() or self.paused)
        self.last_scan_at = time.time()
        self.last_scan = {**res.as_dict(), "roots": len(folders.roots), "seconds": round(time.time() - t, 1)}
        self.items.set_live(self.catalog.live_contents())
        if errors or res.offline_roots:
            self.private_log([f"scan {time.strftime('%Y-%m-%d %H:%M:%S')}:", *errors,
                              *[f"not connected: {r}" for r in res.offline_roots]])
        self.log(f"[scan] {res.seen} files seen, {res.added} new, {res.changed} changed, {res.gone} gone, "
                 f"{res.errors} unreadable, {res.cloud_only} cloud-only skipped, {len(res.offline_roots)} folders not connected "
                 f"({time.time() - t:.0f} s)")

    def _choose_device(self, pending: int) -> str:
        import torch

        if self.device == "cuda" and self.gate and self.gate.taken_at:
            return "cuda"
        gpu_ok = self.s.gpu != "never" and torch.cuda.is_available()
        if gpu_ok and self.gate is None:  # self-test: no gate, use the GPU when it has room
            from .embed import cuda_free_gb

            return "cuda" if cuda_free_gb() >= self.s.gpu_budget_gb else "cpu"
        if gpu_ok and pending >= self.s.bulk_threshold:
            ok, why = self.gate.may_take()
            if ok:
                self.log(f"[gpu] taken ({why}); unloaded {', '.join(self.gate.unloaded) or 'nothing'}")
                return "cuda"
            self._set("waiting", f"{pending} photos to index; waiting for the GPU ({why})")
            return ""
        return "cpu"

    def _release_gpu(self, rewarm: bool = True) -> None:
        """Free the indexer's VRAM. After a finished bulk run the chat model it unloaded is loaded again; after a
        yield it is not (chat is already bringing it back)."""
        if self.device != "cuda":
            return
        self.enc.free_gpu()
        self.device = ""
        if self.gate and self.gate.taken_at:
            names = self.gate.release()
            self.log("[gpu] given back")
            if rewarm:
                self._rewarm(names)

    def _rewarm(self, names: list[str]) -> None:
        if not self.s.warm_model or self.s.warm_model not in names:
            return
        body = {"model": self.s.warm_model, "prompt": "", "keep_alive": self.s.keep_alive or "4h",
                "options": dict(self.s.warm_options)}
        t = time.time()
        try:
            req = urllib.request.Request(f"{self.s.ollama_url}/api/generate", data=json.dumps(body).encode(),
                                         headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=600):
                pass
            self.log(f"[gpu] loaded {self.s.warm_model} again")
            ok = True
        except OSError:
            self.log("[gpu] could not load the chat model again; the next chat loads it")
            ok = False
        if usage_log:   # the tray's Usage tab counts this load of the chat model
            usage_log.record("photo-search", self.s.warm_model, "load", client=self.s.usage_client or "Photo search",
                             status="success" if ok else "failure", latency_ms=(time.time() - t) * 1000,
                             detail={"why": "after indexing"})

    def _index(self, device: str, pending: int) -> None:
        self.online = list(scanner.mounted_volumes())
        self.device = device
        self.run_done, self.run_total = 0, pending
        self._set("indexing", f"on {device}")
        files_per_batch = 32 if device == "cuda" else 4
        sig_batch, tile_batch = (16, 128) if device == "cuda" else (2, 16)
        t_run = time.time()
        with ThreadPoolExecutor(max_workers=DECODE_WORKERS) as pool:
            while not self.stop_flag.is_set() and not self.paused and not self.scan_requested:
                if device == "cuda" and self.gate and self.gate.gave_back():
                    self._release_gpu(rewarm=False)
                    self._set("yielded", "chat or media is using the GPU")
                    return
                rows = self.catalog.pending(files_per_batch, self.online)
                if not rows:
                    break
                try:
                    self._batch(rows, device, pool, sig_batch, tile_batch)
                except Exception as e:  # noqa: BLE001
                    from .embed import is_oom

                    if device == "cuda" and is_oom(e):
                        if files_per_batch > 1:
                            files_per_batch = max(1, files_per_batch // 2)
                            sig_batch, tile_batch = max(1, sig_batch // 2), max(4, tile_batch // 2)
                            self.log(f"[index] GPU memory full; batch now {files_per_batch}")
                            continue
                        self.log("[index] GPU memory full even for one photo; continuing on the CPU")
                        self._release_gpu()
                        return
                    raise
                elapsed = max(1e-3, time.time() - t_run)
                self.rate = self.run_done / elapsed
                if self.store.maybe_fit_pca():
                    self.log(f"[index] tile vectors whitened (PCA) at {self.store.r.rows()} tiles")
        self.log(f"[index] {self.run_done} photos in {time.time() - t_run:.0f} s on {device} ({self.rate:.1f}/s)")
        if not self.catalog.count_pending(self.online):
            self._release_gpu()

    def _read(self, row: FileRow, mounted: dict[str, str]):
        path = scanner.full_path(mounted.get(row.serial), row.relpath)
        if not path:
            return row, None, None, "drive not connected"
        try:
            data = imageio.read(path)
        except OSError as e:
            return row, None, None, f"unreadable: {e.strerror or type(e).__name__}"
        digest = imageio.digest(data)
        if self.catalog.content_by_hash(digest):
            return row, digest, None, ""
        try:
            return row, digest, imageio.decode(data, max_side=1536, min_side=self.s.min_side, name=row.relpath), ""
        except imageio.Unsupported as e:
            return row, digest, None, f"unsupported: {e}"
        except Exception as e:  # noqa: BLE001 - a broken file must not stop the batch
            return row, digest, None, f"failed: {type(e).__name__}: {e}"

    def _batch(self, rows: list[FileRow], device: str, pool, sig_batch: int, tile_batch: int) -> None:
        t_batch = time.time()
        mounted = scanner.mounted_volumes()
        decoded = list(pool.map(lambda r: self._read(r, mounted), rows))
        errors: list[str] = []
        fresh: dict[bytes, tuple[list[int], object, int]] = {}
        for row, digest, dec, problem in decoded:
            if problem == "drive not connected":
                continue  # stays pending until the drive is back
            if problem:
                state = "unsupported" if problem.startswith("unsupported") else "failed"
                self.catalog.fail_file(row.id, state, problem)
                errors.append(f"{state}: {row.mount}{row.relpath}: {problem}")
                continue
            existing = self.catalog.content_by_hash(digest)
            if existing:
                self.catalog.link_files([row.id], existing)
                continue
            if digest in fresh:
                fresh[digest][0].append(row.id)
            else:
                fresh[digest] = ([row.id], dec, row.size)
        if errors:
            self.private_log(errors)
        if not fresh:
            self.run_done += len(rows)
            return
        entries = list(fresh.items())
        images = [dec.image for _, (_, dec, _) in entries]
        gvecs = self.enc.image_global(images, device, batch=sig_batch)
        crops, counts, boxes_norm = [], [], []
        for img in images:
            bx = tiles.boxes(img.size[0], img.size[1], self.s.tiles)
            crops += [(img, b) for b in bx]
            counts.append(len(bx))
            boxes_norm += [tiles.normalised(b, *img.size) for b in bx]
        rvecs = self.enc.tiles(crops, device, batch=tile_batch)
        thumbs_dir = Path(self.s.data_dir) / "thumbs"
        for digest, (_, dec, _) in entries:
            write_thumb(thumbs_dir, digest, imageio.thumbnail(dec.image))
        first_item = self.store.items
        region_items = np.repeat(np.arange(first_item, first_item + len(entries)), counts)
        g0, r0 = self.store.append(gvecs, rvecs, region_items, np.array(boxes_norm, np.float32))
        new, r = [], r0
        for k, (digest, (file_ids, dec, size)) in enumerate(entries):
            new.append(NewItem(hash=digest, file_ids=file_ids, width=dec.width, height=dec.height, taken_at=dec.taken_at,
                               gps_lat=dec.gps_lat, gps_lon=dec.gps_lon, camera=dec.camera, size=size,
                               global_row=g0 + k, region_start=r, region_count=counts[k]))
            r += counts[k]
        content_ids = self.catalog.commit_items(new, g0 + len(entries), r, self.model_version)
        ids = self.catalog.item_ids_from(g0)
        item_rows = [(ids[it.global_row], cid, it.global_row, it.region_start, it.region_count, it.taken_at)
                     for cid, it in zip(content_ids, new)]
        self.store.extend(gvecs, rvecs, counts, first_item)
        self.items.extend(item_rows)
        self.items.set_live(self.catalog.live_contents())
        self.run_done += len(rows)
        if usage_log:   # one record per batch: how many photos and tiles, on which device, how long; never a path
            usage_log.record("photo-search", self.model_names, "embedding",
                             client=self.s.usage_client or "Photo search (indexing)",
                             latency_ms=(time.time() - t_batch) * 1000, images=len(entries),
                             detail={"device": device, "tiles": int(sum(counts))})


def thumb_path(thumbs_dir: Path, digest: bytes) -> Path:
    h = digest.hex()
    return thumbs_dir / h[:2] / f"{h}.jpg"


def write_thumb(thumbs_dir: Path, digest: bytes, data: bytes) -> None:
    p = thumb_path(thumbs_dir, digest)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_bytes(data)
    os.replace(tmp, p)
