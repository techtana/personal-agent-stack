"""End-to-end self-test on generated pictures only: never the owner's photos, never the real index.

`python -m photosearch selftest [--dir FOLDER] [--device cpu|cuda]` (or `uv run scripts/stack.py photos selftest`)
draws a small set of pictures, indexes them into a throwaway index folder with the real models, starts the real HTTP
server and checks, through it:
  - a crop of one picture comes back as "Exact copy or crop", with a box where the crop was taken;
  - a pattern pasted (warped and recoloured) into two different scenes finds both scenes first;
  - the description "a red circle" ranks the red circle first among simple shapes;
  - a search without the key is refused (401), a search from another process is refused (403);
  - thumbnail and details links work, and a tampered link does not.
Prints one JSON report; exit code 0 when every check passed.
"""
from __future__ import annotations

import argparse
import base64
import io
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

from .config import Folders, Settings


# ---------------------------------------------------------------- pictures
def scene(seed: int, size=(1600, 1200)) -> Image.Image:
    rng = np.random.default_rng(seed)
    w, h = size
    y = np.linspace(0, 1, h)[:, None]
    x = np.linspace(0, 1, w)[None, :]
    c0, c1 = rng.integers(0, 255, 3), rng.integers(0, 255, 3)
    base = (c0[None, None, :] * (1 - (x + y)[..., None] / 2) + c1[None, None, :] * ((x + y)[..., None] / 2))
    img = Image.fromarray(np.clip(base + rng.normal(0, 6, (h, w, 3)), 0, 255).astype(np.uint8))
    d = ImageDraw.Draw(img)
    for _ in range(160):
        col = tuple(int(v) for v in rng.integers(0, 255, 3))
        x0, y0 = int(rng.integers(0, w)), int(rng.integers(0, h))
        s = int(rng.integers(10, 160))
        kind = rng.integers(0, 4)
        if kind == 0:
            d.rectangle([x0, y0, x0 + s, y0 + int(s * rng.uniform(0.3, 1.5))], fill=col)
        elif kind == 1:
            d.ellipse([x0, y0, x0 + s, y0 + s], fill=col, outline=(0, 0, 0))
        elif kind == 2:
            d.line([x0, y0, x0 + int(rng.integers(-200, 200)), y0 + int(rng.integers(-200, 200))], fill=col, width=int(rng.integers(2, 9)))
        else:
            pts = [(x0 + int(rng.integers(-s, s)), y0 + int(rng.integers(-s, s))) for _ in range(5)]
            d.polygon(pts, fill=col)
    return img


def pattern(seed: int = 99, size: int = 360) -> Image.Image:
    """A distinctive 'object': a striped, dotted badge."""
    rng = np.random.default_rng(seed)
    img = Image.new("RGB", (size, size), (240, 230, 60))
    d = ImageDraw.Draw(img)
    for i in range(0, size, 24):
        d.line([0, i, size, i + 60], fill=(30, 30, 160), width=7)
    for _ in range(70):
        x, y, r = int(rng.integers(0, size)), int(rng.integers(0, size)), int(rng.integers(6, 22))
        d.ellipse([x - r, y - r, x + r, y + r], fill=tuple(int(v) for v in rng.integers(0, 255, 3)), outline=(0, 0, 0))
    d.rectangle([4, 4, size - 5, size - 5], outline=(0, 0, 0), width=8)
    return img


def place(base: Image.Image, obj: Image.Image, at: tuple[int, int], scale: float, angle: float, tint: tuple) -> Image.Image:
    o = obj.resize((int(obj.width * scale), int(obj.height * scale)), Image.Resampling.BICUBIC)
    o = Image.blend(o, Image.new("RGB", o.size, tint), 0.15).rotate(angle, expand=True, fillcolor=(0, 0, 0))
    mask = Image.new("L", o.size, 0)
    ImageDraw.Draw(mask).rectangle([2, 2, o.width - 3, o.height - 3], fill=255)
    out = base.copy()
    out.paste(o, at, mask if angle == 0 else o.convert("L").point(lambda v: 255 if v > 8 else 0))
    return out.filter(ImageFilter.GaussianBlur(0.6))


def shape(kind: str) -> Image.Image:
    img = Image.new("RGB", (800, 800), (255, 255, 255))
    d = ImageDraw.Draw(img)
    if kind == "red circle":
        d.ellipse([200, 200, 600, 600], fill=(220, 20, 30))
    elif kind == "blue square":
        d.rectangle([200, 200, 600, 600], fill=(20, 60, 220))
    else:
        d.polygon([(400, 170), (650, 630), (150, 630)], fill=(30, 170, 60))
    return img


def write_fixtures(folder: Path) -> dict:
    folder.mkdir(parents=True, exist_ok=True)
    names = {}
    for i in range(8):
        p = folder / f"scene{i}.jpg"
        scene(i).save(p, quality=90)
        names[f"scene{i}"] = p
    obj = pattern()
    for i, (at, scale, angle, tint, seed) in enumerate([((220, 300), 1.0, 0, (255, 0, 0), 101), ((900, 520), 0.8, 12, (0, 0, 255), 102)]):
        p = folder / f"object_scene{i}.jpg"
        place(scene(seed), obj, at, scale, angle, tint).save(p, quality=88)
        names[f"object_scene{i}"] = p
    for k in ("red circle", "blue square", "green triangle"):
        p = folder / f"{k.replace(' ', '_')}.jpg"
        shape(k).save(p, quality=92)
        names[k] = p
    return names


def data_uri(img: Image.Image) -> str:
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=92)
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()


# ---------------------------------------------------------------- run
def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _post(url: str, body: dict, key: str | None, timeout: float = 300) -> tuple[int, dict]:
    headers = {"Content-Type": "application/json", **({"Authorization": f"Bearer {key}"} if key else {})}
    req = urllib.request.Request(url, data=json.dumps(body).encode(), headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


def _get(url: str) -> tuple[int, bytes, str]:
    try:
        with urllib.request.urlopen(url, timeout=60) as r:
            return r.status, r.read(), r.headers.get("Content-Type", "")
    except urllib.error.HTTPError as e:
        return e.code, b"", ""


def run(folder: Path, device: str | None, base: Settings | None) -> dict:
    from .server import make_server
    from .service import App

    report: dict = {"checks": [], "timings": {}}

    def rec(name: str, ok: bool, detail: str = "") -> None:
        report["checks"].append({"name": name, "ok": bool(ok), "detail": detail})

    pics = folder / "pictures"
    index = folder / "index"
    shutil.rmtree(index, ignore_errors=True)
    names = write_fixtures(pics)
    owui = socket.socket()  # stands in for Open WebUI's port: the caller check accepts this process only
    owui.bind(("127.0.0.1", 0))
    owui.listen(1)
    port = _free_port()
    d = json.loads(base.to_json()) if base else {}
    d.update(data_dir=str(index), port=port, open_webui_port=owui.getsockname()[1], open_webui_pidfile="",
             peer_check=True, min_bytes=1000, min_side=200, gpu="never" if device == "cpu" else "auto",
             usage_client="Stack scripts",   # the Usage tab shows these runs as the stack's own checks
             exclude_paths=[], thresholds={**(d.get("thresholds") or {})})
    s = Settings.from_dict(d)
    os.environ.setdefault("HF_HUB_OFFLINE", "1")
    if s.hf_home:
        os.environ["HF_HOME"] = s.hf_home
    Folders(roots=[str(pics)]).save(index)
    t = time.time()
    app = App(s, log=lambda m: None, use_gate=False)
    if app.blocked:
        rec("models", False, app.blocked)
        return report
    app.indexer._scan()
    app.indexer.scan_requested = False  # the loop in _index stops for a pending scan request
    pending = app.catalog.count_pending()
    dev = device or app.indexer._choose_device(pending)
    report["device"] = dev
    t_idx = time.time()
    app.indexer._index(dev, pending)
    report["timings"]["index_s"] = round(time.time() - t_idx, 1)
    report["timings"]["photos_per_s"] = round(len(names) / max(1e-3, time.time() - t_idx), 2)
    rec("indexed every picture", app.catalog.stats()["photos"] == len(names), f"{app.catalog.stats()['photos']} of {len(names)}")

    srv = make_server(app, "127.0.0.1", port)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{port}"
    key = app.keys["api"]
    try:
        by_item = {}
        for iid, cid, *_ in app.catalog.items():
            by_item[iid] = Path(app.catalog.files_of(cid)[0]["relpath"]).stem

        def stems(group) -> list[str]:
            out = []
            for it in group["items"]:
                tok = it["details"].rsplit("/", 1)[1]
                from . import links

                out.append(by_item[links.check(app.keys["link"], tok, "d")[0]])
            return out

        # 1. crop
        crop_box = (0.35, 0.30, 0.75, 0.70)
        src = Image.open(names["scene3"])
        w, h = src.size
        crop = src.crop((int(crop_box[0] * w), int(crop_box[1] * h), int(crop_box[2] * w), int(crop_box[3] * h)))
        crop = crop.resize((int(crop.width * 0.7), int(crop.height * 0.7)))
        t0 = time.time()
        code, res = _post(f"{url}/v1/search", {"image": data_uri(crop)}, key)
        report["timings"]["photo_query_ms"] = int((time.time() - t0) * 1000)
        exact = next((g for g in res.get("groups", []) if g["kind"] == "exact"), {"items": []})
        got = stems(exact)
        ok = code == 200 and got[:1] == ["scene3"]
        detail = f"exact: {got}"
        if ok:
            from . import links

            box = links.parse_box(links.check(app.keys["link"], exact["items"][0]["details"].rsplit("/", 1)[1], "d")[1])
            ok = box is not None and all(abs(a - b) < 0.05 for a, b in zip(box, crop_box))
            detail += f"; box {box}"
        rec("crop found as exact copy with its box", ok, detail)

        # 2. same object in different scenes
        code, res = _post(f"{url}/v1/search", {"image": data_uri(pattern())}, key)
        found = [x for g in res.get("groups", []) if g["kind"] in ("exact", "object") for x in stems(g)]
        rec("object found in both scenes first", code == 200 and set(found[:2]) == {"object_scene0", "object_scene1"},
            f"exact+object: {found[:5]}")

        # 3. text
        t0 = time.time()
        code, res = _post(f"{url}/v1/search", {"text": "a red circle"}, key)
        report["timings"]["text_query_ms"] = int((time.time() - t0) * 1000)
        top = stems(res["groups"][0])[:3] if code == 200 and res.get("groups") else []
        rec("text query ranks the red circle first", top[:1] == ["red_circle"], f"top: {top}")

        # 4. refusals
        code, _ = _post(f"{url}/v1/search", {"text": "a red circle"}, None)
        rec("search without the key is refused", code == 401, str(code))
        probe = ("import json, urllib.request, urllib.error, sys\n"
                 f"r = urllib.request.Request('{url}/v1/search', data=b'{{\"text\": \"x\"}}', "
                 f"headers={{'Authorization': 'Bearer {key}', 'Content-Type': 'application/json'}})\n"
                 "try:\n    urllib.request.urlopen(r, timeout=30); print(200)\n"
                 "except urllib.error.HTTPError as e:\n    print(e.code)\n")
        other = subprocess.run([sys.executable, "-c", probe], capture_output=True, text=True, timeout=120).stdout.strip()
        rec("search from another process is refused", other == "403", other or "no answer")

        # 5. links
        code, res = _post(f"{url}/v1/search", {"text": "a blue square"}, key)
        item = res["groups"][0]["items"][0]
        c1, body, ctype = _get(item["thumb"])
        rec("thumbnail link", c1 == 200 and ctype == "image/jpeg" and len(body) > 1000, f"{c1} {ctype}")
        c2, page, _ = _get(item["details"])
        rec("details link names the file", c2 == 200 and b"blue_square" in page, str(c2))
        bad = item["thumb"][:-2] + ("AA" if not item["thumb"].endswith("AA") else "BB")
        rec("tampered link refused", _get(bad)[0] in (404, 410), str(_get(bad)[0]))
        report["timings"]["total_s"] = round(time.time() - t, 1)
    finally:
        srv.shutdown()
        srv.server_close()
        owui.close()
        app.indexer.stop()
        app.catalog.close()
    return report


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(prog="photosearch selftest")
    ap.add_argument("--dir", help="working folder (default: a new temporary folder)")
    ap.add_argument("--device", choices=["cpu", "cuda"])
    ap.add_argument("--keep", action="store_true", help="keep the working folder")
    a = ap.parse_args(argv)
    base = Settings.from_env() if os.environ.get("PHOTO_SEARCH_SETTINGS") else None
    folder = Path(a.dir) if a.dir else Path(tempfile.mkdtemp(prefix="photosearch-selftest-"))
    try:
        report = run(folder, a.device, base)
    finally:
        if not a.keep:
            shutil.rmtree(folder, ignore_errors=True)
    report["ok"] = bool(report["checks"]) and all(c["ok"] for c in report["checks"])
    print(json.dumps(report, indent=1))
    return 0 if report["ok"] else 1
