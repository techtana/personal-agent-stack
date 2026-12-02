"""
title: Photo search
author: personal-agent-stack
version: 0.1.0
description: Search your own photos by description, or by a photo or a crop of one. Runs on this computer; the photo-search service answers only Open WebUI. Results are thumbnails with expiring links; where a photo is shows on its details page, not in the chat.
"""
# Hand-written (not generated). Installed into Open WebUI by `uv run scripts/stack.py photos provision`, which also sets
# the valves. Plan: docs/design/plans/2026-11-07-photo-search.md.
#
# Privacy notes for whoever edits this file:
# - The valves hold the PATH of the key file, never the key: any program the owner runs can read Open WebUI's database.
# - The reply holds only expiring links and scores: no file name, folder, date or camera (owner decision P6).
# - Open WebUI's background tasks (chat title, tags, follow-ups) are answered here with fixed text, so a photo chat is
#   never sent to another model for them.

from __future__ import annotations

import asyncio
import base64
import json
import re
import urllib.error
import urllib.request

from pydantic import BaseModel, Field

TASK_ANSWERS = {
    "title_generation": json.dumps({"title": "Photo search"}),
    "tags_generation": json.dumps({"tags": ["Photos"]}),
    "follow_up_generation": json.dumps({"follow_ups": []}),
    "query_generation": json.dumps({"queries": []}),
    "emoji_generation": "📷",
}
FILE_URL = re.compile(r"/api/v1/files/([0-9a-fA-F-]{8,})")


def last_user_parts(messages: list) -> tuple[str, str | None]:
    """(text, image) of the newest user message; the image is a data URI or a /api/v1/files/<id> address."""
    for msg in reversed(messages or []):
        if msg.get("role") != "user":
            continue
        content = msg.get("content")
        if isinstance(content, str):
            return content.strip(), _image_from_files(msg)
        texts, image = [], None
        for part in content or []:
            if not isinstance(part, dict):
                continue
            if part.get("type") == "text":
                texts.append(str(part.get("text") or ""))
            elif part.get("type") == "image_url":
                url = (part.get("image_url") or {}).get("url") if isinstance(part.get("image_url"), dict) else part.get("image_url")
                image = url or image
        return " ".join(t.strip() for t in texts if t.strip()), image or _image_from_files(msg)
    return "", None


def _image_from_files(msg: dict) -> str | None:
    for f in msg.get("files") or msg.get("images") or []:
        if isinstance(f, str) and (f.startswith("data:image/") or FILE_URL.search(f)):
            return f
        if isinstance(f, dict):
            url = f.get("url") or ""
            if f.get("type") == "image" and url:
                return url
    return None


def resolve_image(image: str | None) -> str | None:
    """A data URI for the service. Open WebUI normally inlines uploaded images before a pipe sees them; when it does
    not, the file is read from Open WebUI's own storage (this code runs inside Open WebUI)."""
    if not image or image.startswith("data:"):
        return image
    m = FILE_URL.search(image)
    if not m:
        return None
    try:
        from open_webui.models.files import Files  # type: ignore
        from open_webui.storage.provider import Storage  # type: ignore

        f = Files.get_file_by_id(m.group(1))
        path = Storage.get_file(f.path)
        ctype = (f.meta or {}).get("content_type") or "image/jpeg"
        with open(path, "rb") as fh:
            return f"data:{ctype};base64," + base64.b64encode(fh.read()).decode()
    except Exception:  # noqa: BLE001 - the reply then asks to attach the photo again
        return None


def caption(item: dict) -> str:
    kind, score = item.get("kind"), float(item.get("score") or 0)
    if kind == "exact":
        return f"exact · {item.get('inliers', 0)} points"
    if kind == "text":
        return f"{score * 100:.0f}%"
    return f"{score:.2f}"


def render(res: dict, top: int) -> str:
    groups = [g for g in res.get("groups") or [] if g.get("items")]
    idx = res.get("index") or {}
    lines = []
    head = f"Searched {res.get('searched', 0):,} photos in {res.get('took_ms', 0) / 1000:.1f} s."
    if idx.get("pending"):
        head += f" Still indexing: {idx['pending']:,} photos to go, so some matches may be missing."
    lines.append(head)
    for note in res.get("notes") or []:
        lines.append(f"\n> {note}")
    if not groups:
        if not idx.get("folders"):
            lines.append("\nNo folders are chosen yet. Open the Agent Stack tray, Photos tab, and add the folders to index.")
        else:
            lines.append("\nNo matching photos. Try other words, a larger crop, or `top:48` for more results.")
        return "\n".join(lines)
    for g in groups:
        items = g["items"][:top]
        lines.append(f"\n### {g.get('label') or g.get('kind')} ({len(items)})\n")
        for start in range(0, len(items), 4):
            row = items[start:start + 4]
            cells = [f"[![match {start + i + 1}]({it['thumb']})]({it['details']})" for i, it in enumerate(row)]
            caps = [caption(it) for it in row]
            pad = [""] * (4 - len(row))
            if start == 0:
                lines.append("| " + " | ".join(cells + pad) + " |")
                lines.append("|:-:|:-:|:-:|:-:|")
            else:
                lines.append("| " + " | ".join(cells + pad) + " |")
            lines.append("| " + " | ".join(caps + pad) + " |")
    lines.append("\nOpen a thumbnail to see where the photo is. These links stop working after a day.")
    return "\n".join(lines)


class Pipe:
    class Valves(BaseModel):
        service_url: str = Field(default="http://127.0.0.1:8190", description="The photo-search service on this computer.")
        key_file: str = Field(default="", description="Path of keys.json in the private photo index (not the key itself).")
        top: int = Field(default=24, description="Most photos shown per group.")
        timeout_s: int = Field(default=300, description="Seconds to wait for a search (the first one loads the models).")

    def __init__(self):
        self.valves = self.Valves()
        self.name = "Photo search"

    def _key(self) -> str:
        try:
            with open(self.valves.key_file, encoding="utf-8") as f:
                return json.load(f).get("api", "")
        except (OSError, ValueError):
            return ""

    def _call(self, body: dict) -> tuple[int, dict]:
        req = urllib.request.Request(self.valves.service_url.rstrip("/") + "/v1/search", data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json", "Authorization": f"Bearer {self._key()}"})
        try:
            with urllib.request.urlopen(req, timeout=self.valves.timeout_s) as r:
                return r.status, json.loads(r.read() or b"{}")
        except urllib.error.HTTPError as e:
            try:
                return e.code, json.loads(e.read() or b"{}")
            except ValueError:
                return e.code, {}
        except (urllib.error.URLError, OSError) as e:
            return 0, {"error": str(getattr(e, "reason", e))}

    async def pipe(self, body: dict, __event_emitter__=None, __task__=None, __user__=None) -> str:
        if __task__:
            return TASK_ANSWERS.get(str(__task__), "")
        text, image = last_user_parts(body.get("messages") or [])
        if image and not image.startswith("data:"):
            image = resolve_image(image)
            if not image:
                return "I could not read the attached photo. Please attach it again."
        if not text and not image:
            return "Describe the photo you are looking for, or attach a photo or a crop of one."

        async def status(desc: str, done: bool = False) -> None:
            if __event_emitter__:
                await __event_emitter__({"type": "status", "data": {"description": desc, "done": done}})

        await status("Searching your photos..." if not image else "Comparing with your photos...")
        payload = {"text": text, "top": self.valves.top, **({"image": image} if image else {})}
        code, res = await asyncio.to_thread(self._call, payload)
        await status("Done", True)
        if code == 0:
            return "Photo search is not running. Start it from the Agent Stack tray (Overview, Photo search, Start)."
        if code == 401:
            return ("Photo search refused the key. In Admin Panel > Functions > Photo search > Valves, key_file must "
                    "point at keys.json in the photo index folder (`uv run scripts/stack.py photos provision` sets it).")
        if code == 403:
            return f"Photo search refused this request: {res.get('error', 'not allowed')}."
        if code != 200:
            return f"Photo search could not answer: {res.get('error') or code}."
        return render(res, self.valves.top)
