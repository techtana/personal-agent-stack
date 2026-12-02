"""Sharing the GPU with chat and media (owner decision P3): bulk indexing takes the card only after chat has been idle.

Before a bulk run the indexer asks `GpuGate.may_take()`. Chat counts as idle when Ollama holds no model, or when the
newest sign of chat activity is older than `yield_idle_minutes`. Activity comes from Ollama's /api/ps (each model's
expiry minus the keep-alive is its last use) and from the newest gateway trace file, which every chat request touches.
ComfyUI with a queued or running job counts as busy. Taking the card unloads Ollama's models (keep_alive 0) and asks
ComfyUI to free its memory; `gave_back()` reports chat activity that started since, so the indexer can step aside.
"""
from __future__ import annotations

import json
import re
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path

_DUR = re.compile(r"(\d+(?:\.\d+)?)(ms|h|m|s)")


def parse_duration(text: str | None) -> float | None:
    """Seconds in an Ollama keep-alive ("4h", "30m", "1h30m", "300", "-1"); -1 means forever, None when unreadable."""
    if text is None:
        return None
    t = str(text).strip().lower()
    if not t:
        return None
    if t.lstrip("-").replace(".", "", 1).isdigit():
        v = float(t)
        return -1.0 if v < 0 else v
    if t.startswith("-"):
        return -1.0
    total, pos = 0.0, 0
    for m in _DUR.finditer(t):
        if m.start() != pos:
            return None
        n, unit = float(m.group(1)), m.group(2)
        total += n * {"h": 3600, "m": 60, "s": 1, "ms": 0.001}[unit]
        pos = m.end()
    return total if pos == len(t) else None


def parse_time(text: str | None) -> float | None:
    """Epoch seconds from Ollama's RFC 3339 times, which carry up to nine fractional digits."""
    if not text:
        return None
    t = re.sub(r"(\.\d{6})\d+", r"\1", text.strip()).replace("Z", "+00:00")
    try:
        return datetime.fromisoformat(t).timestamp()
    except ValueError:
        return None


def _get(url: str, timeout: float = 5.0):
    with urllib.request.urlopen(url, timeout=timeout) as r:
        return json.load(r)


def _post(url: str, body: dict, timeout: float = 60.0) -> None:
    req = urllib.request.Request(url, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout):
        pass


def ollama_loaded(url: str) -> list[dict] | None:
    """Models Ollama holds now; None when Ollama does not answer."""
    try:
        return list(_get(f"{url}/api/ps").get("models") or [])
    except (urllib.error.URLError, OSError, ValueError):
        return None


def unload_ollama(url: str, models: list[dict]) -> list[str]:
    names = []
    for m in models:
        name = m.get("name") or m.get("model")
        try:
            _post(f"{url}/api/generate", {"model": name, "keep_alive": 0})
            names.append(name)
        except (urllib.error.URLError, OSError):
            pass
    return names


def comfy_busy(url: str) -> bool:
    if not url:
        return False
    try:
        q = _get(f"{url}/queue", timeout=3)
    except (urllib.error.URLError, OSError, ValueError):
        return False
    return bool(q.get("queue_running") or q.get("queue_pending"))


def comfy_free(url: str) -> bool:
    if not url:
        return False
    try:
        _post(f"{url}/free", {"unload_models": True, "free_memory": True}, timeout=30)
        return True
    except (urllib.error.URLError, OSError):
        return False


def traces_last_write(traces_dir: str) -> float | None:
    if not traces_dir:
        return None
    try:
        return max((p.stat().st_mtime for p in Path(traces_dir).glob("*.jsonl")), default=None)
    except OSError:
        return None


def last_activity(models: list[dict], keep_alive_s: float | None, traces_mtime: float | None) -> float | None:
    """Newest sign of chat use: a loaded model's expiry minus the keep-alive, or the newest trace write."""
    seen = [traces_mtime] if traces_mtime else []
    if keep_alive_s and keep_alive_s > 0:
        for m in models:
            exp = parse_time(m.get("expires_at"))
            if exp:
                seen.append(exp - keep_alive_s)
    return max(seen) if seen else None


def chat_idle(now: float, models: list[dict], activity: float | None, window_s: float, steady_since: float | None) -> bool:
    """Idle when nothing is loaded and nothing happened lately, or when the newest activity is older than the window.
    With no activity signal at all (keep-alive -1 and no traces), a loaded set unchanged for the window counts."""
    if activity is not None:
        return now - activity >= window_s
    if not models:
        return True
    return steady_since is not None and now - steady_since >= window_s


class GpuGate:
    def __init__(self, ollama_url: str, comfyui_url: str, keep_alive: str, traces_dir: str, window_minutes: float):
        self.ollama_url = ollama_url
        self.comfyui_url = comfyui_url
        self.keep_alive_s = parse_duration(keep_alive)
        self.traces_dir = traces_dir
        self.window_s = window_minutes * 60
        self._signature: tuple | None = None
        self._steady_since: float | None = None
        self.taken_at: float | None = None
        self.unloaded: list[str] = []

    def _observe(self, models: list[dict], now: float) -> None:
        sig = tuple(sorted((m.get("name") or "", m.get("expires_at") or "") for m in models))
        if sig != self._signature:
            self._signature, self._steady_since = sig, now

    def state(self, now: float | None = None) -> tuple[bool, str]:
        """(idle, why) for the status line."""
        now = now or time.time()
        models = ollama_loaded(self.ollama_url)
        if models is None:
            models = []
        self._observe(models, now)
        if comfy_busy(self.comfyui_url):
            return False, "ComfyUI is working"
        act = last_activity(models, self.keep_alive_s, traces_last_write(self.traces_dir))
        if chat_idle(now, models, act, self.window_s, self._steady_since):
            return True, "chat idle"
        return False, "chat in use"

    def may_take(self) -> tuple[bool, str]:
        idle, why = self.state()
        if not idle:
            return False, why
        models = ollama_loaded(self.ollama_url) or []
        self.unloaded = unload_ollama(self.ollama_url, models) if models else []
        comfy_free(self.comfyui_url)
        self.taken_at = time.time()
        return True, why

    def gave_back(self) -> bool:
        """True when chat or media started using the GPU after we took it: the indexer then frees its memory."""
        if self.taken_at is None:
            return False
        models = ollama_loaded(self.ollama_url)
        if models:
            return True
        if comfy_busy(self.comfyui_url):
            return True
        t = traces_last_write(self.traces_dir)
        return bool(t and t > self.taken_at + 1)

    def release(self) -> list[str]:
        """Done with the card. Returns the chat models that were loaded when we took it (for re-warming)."""
        self.taken_at = None
        names, self.unloaded = self.unloaded, []
        return names
