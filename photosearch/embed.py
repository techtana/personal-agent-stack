"""The two image models, loaded lazily from the local Hugging Face cache (never from the network at run time).

- SigLIP 2 (`text_model`): one vector per photo from its vision tower; its text tower turns a description into a
  vector in the same space. Multilingual. Scores become probabilities with the model's own logit scale and bias.
- DINOv2 with registers (`region_model`): one vector per tile (tiles.py); good at "the same object", which SigLIP,
  trained to match captions, is not.

Indexing on the GPU loads only the two vision towers, in float16, and caps this process's share of VRAM at
`gpu_budget_gb`, so a chat model that loads meanwhile still fits on a 12 GB card. Text queries run on the CPU with
their own lock, so they never wait for an indexing batch; photo queries wait at most for one mini-batch. Models unload
after `idle_unload_minutes` without use.
"""
from __future__ import annotations

import gc
import json
import threading
import time
from pathlib import Path

import numpy as np
import torch
from PIL import Image

from .config import Settings

IMAGENET_MEAN = np.array([0.485, 0.456, 0.406], np.float32)
IMAGENET_STD = np.array([0.229, 0.224, 0.225], np.float32)
DINO_SIZE = 224
QUERY_GPU_GB = 1.5   # free VRAM a photo query needs to run its two vision models on the GPU


def quiet_transformers() -> None:
    """Loading a vision or text tower from SigLIP's full checkpoint lists every unused weight; keep the log clean."""
    try:
        from transformers.utils import logging as tf_logging

        tf_logging.set_verbosity_error()
        tf_logging.disable_progress_bar()
    except Exception:  # noqa: BLE001
        pass


def snapshot_dir(repo: str, revision: str) -> Path:
    """The cached snapshot folder, found through one file. (snapshot_download with local_files_only refuses a
    snapshot fetched with allow_patterns as "incomplete": README.md and .gitattributes were never downloaded.)"""
    from huggingface_hub import try_to_load_from_cache

    p = try_to_load_from_cache(repo, "config.json", revision=revision or "main")
    if not isinstance(p, str):
        raise FileNotFoundError(f"{repo} ({revision or 'main'}) is not in the Hugging Face cache")
    return Path(p).parent


def model_dims(settings: Settings) -> tuple[int, int]:
    """(SigLIP vector width, DINOv2 vector width) from the cached config files; no model is loaded."""
    sig = json.loads((snapshot_dir(settings.text_model, settings.text_revision) / "config.json").read_text(encoding="utf-8"))
    dino = json.loads((snapshot_dir(settings.region_model, settings.region_revision) / "config.json").read_text(encoding="utf-8"))
    vis = sig.get("vision_config") or {}
    return int(vis.get("hidden_size") or sig.get("projection_dim") or 768), int(dino.get("hidden_size") or 768)


def model_version(settings: Settings) -> str:
    return f"{settings.text_model}@{settings.text_revision}|{settings.region_model}@{settings.region_revision}|tiles{settings.tiles}"


def _pretrained(cls, repo: str, revision: str, dtype):
    """from_pretrained from the local cache only. transformers 5 names the precision `dtype`; 4.x said `torch_dtype`."""
    try:
        return cls.from_pretrained(repo, revision=revision or "main", local_files_only=True, dtype=dtype)
    except TypeError:
        return cls.from_pretrained(repo, revision=revision or "main", local_files_only=True, torch_dtype=dtype)


def cuda_free_gb() -> float:
    if not torch.cuda.is_available():
        return 0.0
    free, _ = torch.cuda.mem_get_info()
    return free / 2**30


def is_oom(e: BaseException) -> bool:
    return isinstance(e, torch.cuda.OutOfMemoryError) or "out of memory" in str(e).lower()


class Encoders:
    def __init__(self, settings: Settings, log=print):
        quiet_transformers()
        self.s = settings
        self.log = log
        self.vlock, self.dlock, self.tlock, self.plock = (threading.RLock() for _ in range(4))
        self.vision = self.text = self.dino = None
        self.vision_device: str | None = None
        self.dino_device: str | None = None
        self._processor = None
        self.scale, self.bias = 1.0, 0.0
        self.kind = ""
        self.last_used = time.time()
        self.budget_set = False

    # ---------------------------------------------------------------- loading
    def _kind(self) -> str:
        if not self.kind:
            folder = snapshot_dir(self.s.text_model, self.s.text_revision)
            self.kind = json.loads((folder / "config.json").read_text(encoding="utf-8")).get("model_type") or "siglip"
            try:
                from safetensors import safe_open

                for f in sorted(folder.glob("*.safetensors")):
                    with safe_open(str(f), framework="pt") as st:
                        keys = set(st.keys())
                        if "logit_scale" in keys:
                            self.scale = float(st.get_tensor("logit_scale").float().exp())
                        if "logit_bias" in keys:
                            self.bias = float(st.get_tensor("logit_bias").float())
            except Exception as e:  # noqa: BLE001 - probabilities fall back to plain cosine ranking
                self.log(f"[models] could not read SigLIP's logit scale and bias: {type(e).__name__}")
        return self.kind

    def _classes(self):
        import transformers as tf

        if self._kind() == "siglip2":
            return tf.Siglip2VisionModel, tf.Siglip2TextModel
        return tf.SiglipVisionModel, tf.SiglipTextModel

    @property
    def processor(self):
        with self.plock:
            if self._processor is None:
                from transformers import AutoProcessor

                self._processor = AutoProcessor.from_pretrained(self.s.text_model, revision=self.s.text_revision or "main",
                                                                local_files_only=True)
            return self._processor

    @staticmethod
    def _dtype(device: str):
        return torch.float16 if device.startswith("cuda") else torch.float32

    def _cap_vram(self) -> None:
        if self.budget_set or not torch.cuda.is_available():
            return
        total = torch.cuda.get_device_properties(0).total_memory
        torch.cuda.set_per_process_memory_fraction(min(0.9, max(0.05, self.s.gpu_budget_gb * 2**30 / total)), 0)
        self.budget_set = True

    def _load_vision(self, device: str) -> None:
        if self.vision is not None and self.vision_device == device:
            return
        self.vision, self.vision_device = None, None
        self._collect()
        if device.startswith("cuda"):
            self._cap_vram()
        vision_cls, _ = self._classes()
        t = time.time()
        self.vision = _pretrained(vision_cls, self.s.text_model, self.s.text_revision, self._dtype(device)).to(device).eval()
        self.vision_device = device
        self.log(f"[models] SigLIP vision on {device} in {time.time() - t:.1f} s")

    def _load_text(self) -> None:
        if self.text is not None:
            return
        _, text_cls = self._classes()
        t = time.time()
        # bfloat16 on the CPU: half of float32's ~2.6 GB of RAM (its 256k-word vocabulary alone is 1.2 GB in float32)
        self.text = _pretrained(text_cls, self.s.text_model, self.s.text_revision, torch.bfloat16).eval()
        self.log(f"[models] SigLIP text on cpu (bfloat16) in {time.time() - t:.1f} s")

    def _load_dino(self, device: str) -> None:
        if self.dino is not None and self.dino_device == device:
            return
        from transformers import AutoModel

        self.dino, self.dino_device = None, None
        self._collect()
        if device.startswith("cuda"):
            self._cap_vram()
        t = time.time()
        self.dino = _pretrained(AutoModel, self.s.region_model, self.s.region_revision, self._dtype(device)).to(device).eval()
        self.dino_device = device
        self.log(f"[models] DINOv2 on {device} in {time.time() - t:.1f} s")

    @staticmethod
    def _collect() -> None:
        gc.collect()
        if torch.cuda.is_available():
            torch.cuda.empty_cache()

    def unload(self) -> None:
        with self.vlock, self.dlock, self.tlock:
            self.vision = self.dino = self.text = None
            self.vision_device = self.dino_device = None
            self._collect()

    def free_gpu(self) -> None:
        """Give the card back (chat or media wants it): drop whatever sits on CUDA."""
        with self.vlock, self.dlock:
            if self.vision_device and self.vision_device.startswith("cuda"):
                self.vision, self.vision_device = None, None
            if self.dino_device and self.dino_device.startswith("cuda"):
                self.dino, self.dino_device = None, None
            self._collect()

    def unload_if_idle(self) -> bool:
        if (self.vision or self.text or self.dino) and time.time() - self.last_used > self.s.idle_unload_minutes * 60:
            self.unload()
            self.log("[models] unloaded after idle time")
            return True
        return False

    def loaded(self) -> dict:
        return {"vision": self.vision_device, "dino": self.dino_device, "text": "cpu" if self.text is not None else None}

    def query_device(self) -> str:
        """Where a photo query runs: where the vision model already is, else the GPU when it has room."""
        if self.vision_device:
            return self.vision_device
        if self.s.gpu != "never" and torch.cuda.is_available() and cuda_free_gb() >= QUERY_GPU_GB:
            return "cuda"
        return "cpu"

    # ---------------------------------------------------------------- encoding (locks per mini-batch)
    @torch.inference_mode()
    def image_global(self, images: list[Image.Image], device: str, batch: int = 16) -> np.ndarray:
        out = []
        for i in range(0, len(images), batch):
            inputs = self.processor(images=images[i : i + batch], return_tensors="pt")
            with self.vlock:
                self.last_used = time.time()
                self._load_vision(device)
                # every processor output goes in: the NaFlex variants also need pixel_attention_mask and spatial_shapes
                feed = {k: (v.to(device, self._dtype(device)) if k == "pixel_values" else v.to(device))
                        for k, v in inputs.items() if hasattr(v, "to")}
                feats = self.vision(**feed).pooler_output
                out.append(torch.nn.functional.normalize(feats.float(), dim=-1).cpu().numpy())
        return np.concatenate(out) if out else np.zeros((0, 1), np.float32)

    @torch.inference_mode()
    def text_vectors(self, texts: list[str]) -> np.ndarray:
        # SigLIP 2 was trained on lower-cased text padded to 64 tokens
        enc = self.processor(text=[t.lower() for t in texts], padding="max_length", max_length=64, truncation=True,
                             return_tensors="pt")
        with self.tlock:
            self.last_used = time.time()
            self._load_text()
            feats = self.text(**{k: v for k, v in enc.items() if k in ("input_ids", "attention_mask")}).pooler_output
            return torch.nn.functional.normalize(feats.float(), dim=-1).numpy()

    def probability(self, cosine: np.ndarray) -> np.ndarray:
        """SigLIP's own calibration: sigmoid(cos * exp(logit_scale) + logit_bias)."""
        self._kind()
        return 1 / (1 + np.exp(-(np.asarray(cosine, np.float32) * self.scale + self.bias)))

    @torch.inference_mode()
    def tiles(self, crops: list[tuple[Image.Image, tuple[int, int, int, int]]], device: str, batch: int = 64) -> np.ndarray:
        """DINOv2 CLS vectors (L2-normalised) for each (image, box).

        Each photo goes to the device once; its tiles are cut and resized there (bilinear with antialiasing), so a
        photo's ~35-50 tiles cost one upload instead of that many PIL resizes on one CPU thread."""
        mean = torch.tensor(IMAGENET_MEAN, device=device).view(3, 1, 1)
        std = torch.tensor(IMAGENET_STD, device=device).view(3, 1, 1)
        dtype = self._dtype(device)
        out, pending = [], []
        cache: dict[int, torch.Tensor] = {}

        def flush() -> None:
            if not pending:
                return
            px = torch.stack(pending).to(dtype)
            pending.clear()
            with self.dlock:
                self.last_used = time.time()
                self._load_dino(device)
                feats = self.dino(pixel_values=px).pooler_output
            out.append(torch.nn.functional.normalize(feats.float(), dim=-1).cpu().numpy())

        for img, (l, t, r, b) in crops:
            key = id(img)
            if key not in cache:
                cache.clear()  # crops come grouped by photo: keep one photo on the device at a time
                arr = torch.from_numpy(np.asarray(img, np.uint8)).to(device).permute(2, 0, 1).float().div_(255)
                cache[key] = (arr - mean) / std
            tile = cache[key][:, t:b, l:r].unsqueeze(0)
            tile = torch.nn.functional.interpolate(tile, size=(DINO_SIZE, DINO_SIZE), mode="bilinear",
                                                   antialias=True, align_corners=False)[0]
            pending.append(tile)
            if len(pending) >= batch:
                flush()
        flush()
        return np.concatenate(out) if out else np.zeros((0, 1), np.float32)
