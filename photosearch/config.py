"""Settings for the photo-search service, the owner's folder choice and the service keys.

Two sources, on purpose:
- `Settings` come from the machine profile (scripts/stacklib/photos.py passes them as JSON in PHOTO_SEARCH_SETTINGS).
  Nothing personal is in there, so it may live in the public repository's machines/<HOST>.yaml.
- `Folders` (the folders to index and extra exclusions) are personal: they live in <data_dir>/config.json, written by
  the tray, and never in the repository.
"""
from __future__ import annotations

import json
import os
import secrets
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path

DEFAULT_EXTENSIONS = (".jpg", ".jpeg", ".png", ".webp", ".heic", ".heif", ".tif", ".tiff", ".bmp")
VIDEO_EXTENSIONS = (".mp4", ".mov", ".m4v", ".mkv", ".avi", ".webm")  # indexed by a later package (videos: true)
# Folder names skipped anywhere below a chosen folder (compared case-insensitively). Program, system and cache folders
# hold icons and textures, not photos; a folder the owner wants anyway can be chosen directly.
DEFAULT_EXCLUDE_NAMES = (
    "$recycle.bin", "system volume information", "windows", "program files", "program files (x86)", "programdata",
    "appdata", "node_modules", ".git", ".svn", ".hg", ".venv", "venv", "site-packages", "__pycache__", ".cache",
    "steamapps", ".thumbnails", ".trash",
)
# Match thresholds: tuned by the spike (plan step S0) and the owner's first searches; editable in the profile.
DEFAULT_THRESHOLDS = {
    "exact_inliers": 12,      # SIFT/RANSAC inliers for "Exact copy or crop" (look-alikes scored 0 in the bench)
    "exact_ratio": 0.3,       # inliers / good matches
    "object": 0.45,           # cosine of PCA-whitened DINOv2 tile vectors for "Same object"
    "similar": 0.55,          # cosine of SigLIP image vectors for "Similar"
    "text": 0.0,              # SigLIP text-to-image probability floor (0 shows the best matches whatever they score)
}


@dataclass
class Settings:
    data_dir: str
    port: int = 8190
    host: str = "127.0.0.1"
    text_model: str = "google/siglip2-so400m-patch14-384"
    text_revision: str = "main"
    region_model: str = "facebook/dinov2-with-registers-base"
    region_revision: str = "main"
    hf_home: str = ""
    tiles: list[int] = field(default_factory=lambda: [1, 2, 3])
    gpu: str = "auto"                 # auto | never
    gpu_budget_gb: float = 2.5        # VRAM the indexer may hold, so a chat model loading meanwhile still fits
    bulk_threshold: int = 50          # pending photos that justify taking the GPU
    yield_idle_minutes: float = 10.0  # chat idle this long before indexing takes the GPU (back)
    rescan_minutes: float = 60.0
    idle_unload_minutes: float = 10.0
    link_hours: float = 24.0
    peer_check: bool = True
    videos: bool = False
    min_bytes: int = 30_000
    min_side: int = 320
    extensions: list[str] = field(default_factory=lambda: list(DEFAULT_EXTENSIONS))
    exclude_names: list[str] = field(default_factory=lambda: list(DEFAULT_EXCLUDE_NAMES))
    exclude_paths: list[str] = field(default_factory=list)   # absolute: model stores, the index itself, media folders
    ollama_url: str = "http://127.0.0.1:11434"
    comfyui_url: str = ""
    keep_alive: str = "4h"            # OLLAMA_KEEP_ALIVE, to tell when a chat model was last used
    traces_dir: str = ""              # gateway traces: their newest write time is the last chat activity
    open_webui_port: int = 3000       # searches come only from the process listening here (peer.py)
    open_webui_pidfile: str = ""      # .run/pids/open_webui.pid: when present, that listener must be this process
    warm_model: str = ""              # chat model to load again after a bulk run unloaded it ...
    warm_options: dict = field(default_factory=dict)  # ... with the gateway's num_ctx and options (no second runner)
    thresholds: dict = field(default_factory=lambda: dict(DEFAULT_THRESHOLDS))
    log_file: str = ""                # content-free service log is stdout; paths go to <data_dir>/logs only
    usage_client: str = ""            # the Usage tab's client for this process's records; "" = Open WebUI / indexing

    @classmethod
    def from_dict(cls, d: dict) -> Settings:
        known = {f.name for f in fields(cls)}
        s = cls(**{k: v for k, v in d.items() if k in known})
        s.thresholds = {**DEFAULT_THRESHOLDS, **(d.get("thresholds") or {})}
        s.extensions = [e.lower() if e.startswith(".") else f".{e.lower()}" for e in s.extensions]
        s.exclude_names = [n.lower() for n in s.exclude_names]
        s.tiles = sorted({int(t) for t in s.tiles if int(t) >= 1})
        return s

    @classmethod
    def from_env(cls) -> Settings:
        raw = os.environ.get("PHOTO_SEARCH_SETTINGS", "")
        if not raw:
            raise SystemExit("PHOTO_SEARCH_SETTINGS is not set; start the service with `uv run scripts/stack.py up photo_search`")
        return cls.from_dict(json.loads(raw))

    def to_json(self) -> str:
        return json.dumps(asdict(self))

    @property
    def root(self) -> Path:
        return Path(self.data_dir)

    def path(self, *parts: str) -> Path:
        return self.root.joinpath(*parts)


@dataclass
class Folders:
    """The owner's choice: folders to index and extra exclusions (absolute paths or folder names)."""
    roots: list[str] = field(default_factory=list)
    exclude: list[str] = field(default_factory=list)

    @classmethod
    def load(cls, data_dir: str | Path) -> Folders:
        p = Path(data_dir) / "config.json"
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return cls()
        return cls(roots=[str(r) for r in d.get("roots") or [] if r], exclude=[str(x) for x in d.get("exclude") or [] if x])

    def save(self, data_dir: str | Path) -> Path:
        p = Path(data_dir) / "config.json"
        write_atomic(p, json.dumps({"roots": self.roots, "exclude": self.exclude}, indent=2) + "\n")
        return p


def write_atomic(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def load_keys(data_dir: str | Path, create: bool = True) -> dict[str, str]:
    """{"api": ..., "link": ...} from <data_dir>/keys.json; created on first use. The API key lets the tray and Open
    WebUI's Pipe call the service; the link key signs the expiring thumbnail, open and details links."""
    p = Path(data_dir) / "keys.json"
    try:
        keys = json.loads(p.read_text(encoding="utf-8"))
        if keys.get("api") and keys.get("link"):
            return keys
    except (OSError, ValueError):
        if not create:
            return {}
    if not create:
        return {}
    keys = {"api": secrets.token_urlsafe(32), "link": secrets.token_urlsafe(32)}
    write_atomic(p, json.dumps(keys) + "\n")
    return keys
