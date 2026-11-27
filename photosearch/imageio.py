"""Reading photos: bytes and hash, fast decode, EXIF fields, thumbnails, and originals for the browser.

A file is read once: its bytes give the BLAKE2b content hash and are decoded from memory. JPEGs decode through
Pillow's draft mode, which lets the decoder scale by 1/2, 1/4 or 1/8 while decoding, so a 24 MP photo costs a fraction
of a full decode. HEIC/HEIF photos need pillow-heif; without it they are counted as unsupported, not failed.
"""
from __future__ import annotations

import base64
import hashlib
import io
import os
from dataclasses import dataclass
from datetime import datetime

from PIL import Image, ImageOps

Image.MAX_IMAGE_PIXELS = 300_000_000  # panoramas are fine; decompression bombs beyond this are refused

_heif = None


def heif_available() -> bool:
    global _heif
    if _heif is None:
        try:
            import pillow_heif  # type: ignore

            pillow_heif.register_heif_opener()
            _heif = True
        except Exception:  # noqa: BLE001 - missing or refused by Smart App Control: HEIC is then unsupported
            _heif = False
    return _heif


BROWSER_TYPES = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".webp": "image/webp",
                 ".gif": "image/gif", ".bmp": "image/bmp"}


class Unsupported(Exception):
    """Not a photo this service can use (format, size); counted, never retried until the file changes."""


@dataclass
class Decoded:
    image: Image.Image          # RGB, orientation applied, longest side <= max_side
    width: int                  # full size, orientation applied
    height: int
    taken_at: str | None
    camera: str | None
    gps_lat: float | None
    gps_lon: float | None


def read(path: str) -> bytes:
    with open(path, "rb") as f:
        return f.read()


def digest(data: bytes) -> bytes:
    return hashlib.blake2b(data, digest_size=16).digest()


def _rgb(img: Image.Image) -> Image.Image:
    if img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info):
        rgba = img.convert("RGBA")
        bg = Image.new("RGB", rgba.size, (255, 255, 255))
        bg.paste(rgba, mask=rgba.getchannel("A"))
        return bg
    return img.convert("RGB") if img.mode != "RGB" else img


def decode(data: bytes, max_side: int = 1536, min_side: int = 0, name: str = "") -> Decoded:
    if name.lower().endswith((".heic", ".heif")) and not heif_available():
        raise Unsupported("HEIC/HEIF needs pillow-heif")
    try:
        img = Image.open(io.BytesIO(data))  # lazy: the size and EXIF are known before any pixel is decoded
        orig_w, orig_h = img.size
        exif = img.getexif()
    except Image.DecompressionBombError as e:
        raise Unsupported(f"too large: {e}") from e
    except (OSError, ValueError, SyntaxError) as e:
        raise Unsupported(f"not an image Pillow can read: {e}") from e
    orientation = exif.get(0x0112, 1)
    if orientation in (5, 6, 7, 8):
        orig_w, orig_h = orig_h, orig_w
    if min_side and min(orig_w, orig_h) < min_side:
        raise Unsupported(f"smaller than {min_side} px")
    if getattr(img, "format", "") == "JPEG":
        img.draft("RGB", (max_side, max_side))
    img = ImageOps.exif_transpose(img)
    img = _rgb(img)
    if max(img.size) > max_side:
        img.thumbnail((max_side, max_side), Image.Resampling.BILINEAR)
    fields = exif_fields(exif)
    return Decoded(img, orig_w, orig_h, **fields)


def _rational(x) -> float:
    try:
        return float(x)
    except (TypeError, ValueError, ZeroDivisionError):
        return 0.0


def _gps(gps: dict) -> tuple[float | None, float | None]:
    try:
        def deg(v, ref):
            d, m, s = (_rational(p) for p in v)
            val = d + m / 60 + s / 3600
            return -val if ref in ("S", "W") else val

        lat = deg(gps[2], gps.get(1, "N"))
        lon = deg(gps[4], gps.get(3, "E"))
        if lat == 0 and lon == 0:
            return None, None
        return round(lat, 6), round(lon, 6)
    except (KeyError, TypeError, ValueError, IndexError):
        return None, None


def exif_fields(exif) -> dict:
    out = {"taken_at": None, "camera": None, "gps_lat": None, "gps_lon": None}
    if not exif:
        return out
    try:
        sub = exif.get_ifd(0x8769)  # Exif IFD: DateTimeOriginal lives here
    except Exception:  # noqa: BLE001 - malformed EXIF must not fail the photo
        sub = {}
    raw = sub.get(0x9003) or sub.get(0x9004) or exif.get(0x0132)
    if isinstance(raw, bytes):
        raw = raw.decode("ascii", "replace")
    if isinstance(raw, str):
        try:
            out["taken_at"] = datetime.strptime(raw.strip()[:19], "%Y:%m:%d %H:%M:%S").isoformat(timespec="seconds")
        except ValueError:
            pass
    make, model = str(exif.get(0x010F) or "").strip(" \x00"), str(exif.get(0x0110) or "").strip(" \x00")
    if model:
        out["camera"] = model if make and model.lower().startswith(make.lower().split()[0]) else f"{make} {model}".strip()
    try:
        gps = exif.get_ifd(0x8825)
    except Exception:  # noqa: BLE001
        gps = {}
    if gps:
        out["gps_lat"], out["gps_lon"] = _gps(gps)
    return out


def thumbnail(img: Image.Image, size: int = 256, quality: int = 82) -> bytes:
    t = img.copy()
    t.thumbnail((size, size), Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    t.save(buf, "JPEG", quality=quality, optimize=True)
    return buf.getvalue()


def jpeg(img: Image.Image, quality: int = 90) -> bytes:
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=quality)
    return buf.getvalue()


def for_browser(path: str, max_side: int = 4096) -> tuple[bytes, str]:
    """Bytes and media type to show an original in the browser: as stored when browsers read the format, else a JPEG."""
    ext = os.path.splitext(path)[1].lower()
    data = read(path)
    if ext in BROWSER_TYPES:
        return data, BROWSER_TYPES[ext]
    return jpeg(decode(data, max_side=max_side, name=path).image), "image/jpeg"


def from_data_uri(uri: str, max_bytes: int = 40_000_000) -> Image.Image:
    """Decode a query photo sent as a data URI (what Open WebUI puts in a chat message)."""
    if not uri.startswith("data:") or "," not in uri:
        raise ValueError("expected a data: URI")
    head, b64 = uri.split(",", 1)
    if ";base64" not in head:
        raise ValueError("expected base64 data")
    data = base64.b64decode(b64, validate=False)
    if len(data) > max_bytes:
        raise ValueError("photo too large")
    heif_available()
    try:
        img = ImageOps.exif_transpose(Image.open(io.BytesIO(data)))
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError) as e:
        raise ValueError(f"not an image: {e}") from e
    img = _rgb(img)
    if max(img.size) > 2048:
        img.thumbnail((2048, 2048), Image.Resampling.LANCZOS)
    return img
