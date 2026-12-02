"""Walk the owner's folders and record what changed in the catalog.

Paths are stored per volume (serial number, path below the volume root), so a USB drive that returns under another
letter is recognised. A chosen folder that is missing (drive unplugged) is skipped and keeps its entries; only a folder
that was read can mark files as gone. Reparse points (junctions, symlinks) are not followed, so a link cannot loop or
lead outside the chosen folders.
"""
from __future__ import annotations

import os
import stat
import sys
from dataclasses import dataclass, field
from pathlib import Path

from .catalog import Catalog
from .config import Settings

IS_WINDOWS = os.name == "nt"
FILE_ATTRIBUTE_HIDDEN = 0x2
FILE_ATTRIBUTE_SYSTEM = 0x4
FILE_ATTRIBUTE_REPARSE_POINT = 0x400
# OneDrive (and other cloud providers) leave placeholders whose bytes are not on this machine; opening one downloads
# it. The scanner skips them and counts them, so indexing never pulls a whole cloud library down.
FILE_ATTRIBUTE_OFFLINE = 0x1000
FILE_ATTRIBUTE_RECALL_ON_OPEN = 0x40000
FILE_ATTRIBUTE_RECALL_ON_DATA_ACCESS = 0x400000
CLOUD_ONLY = FILE_ATTRIBUTE_OFFLINE | FILE_ATTRIBUTE_RECALL_ON_OPEN | FILE_ATTRIBUTE_RECALL_ON_DATA_ACCESS
BATCH = 2000


@dataclass
class Volume:
    serial: str
    label: str
    mount: str  # root path with a trailing separator, e.g. "D:\\" or "/"


@dataclass
class ScanResult:
    seen: int = 0
    added: int = 0
    changed: int = 0
    gone: int = 0
    errors: int = 0
    cloud_only: int = 0
    offline_roots: list[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {"seen": self.seen, "added": self.added, "changed": self.changed, "gone": self.gone, "errors": self.errors,
                "cloud_only": self.cloud_only, "offline_roots": len(self.offline_roots)}


# ---------------------------------------------------------------- volumes

def _win_volume(path: str) -> Volume | None:
    import ctypes
    from ctypes import wintypes

    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    buf = ctypes.create_unicode_buffer(1024)
    if not k32.GetVolumePathNameW(ctypes.c_wchar_p(path), buf, len(buf)):
        return None
    mount = buf.value
    label = ctypes.create_unicode_buffer(261)
    fs = ctypes.create_unicode_buffer(261)
    serial = wintypes.DWORD()
    if not k32.GetVolumeInformationW(ctypes.c_wchar_p(mount), label, len(label), ctypes.byref(serial), None, None, fs, len(fs)):
        return None
    return Volume(f"{serial.value:08X}", label.value, mount)


def _posix_volume(path: str) -> Volume | None:
    try:
        p = Path(path).resolve()
        dev = p.stat().st_dev
    except OSError:
        return None
    mount = p
    while mount.parent != mount and mount.parent.stat().st_dev == dev:
        mount = mount.parent
    return Volume(f"dev{dev:x}", mount.name, str(mount).rstrip("/") + "/")


def volume_of(path: str) -> Volume | None:
    """The volume a folder is on; None when it is not reachable (drive unplugged, network down)."""
    if not os.path.exists(path):
        return None
    return _win_volume(path) if IS_WINDOWS else _posix_volume(path)


def mounted_volumes() -> dict[str, str]:
    """serial -> mount for the drives present now (Windows: fixed, removable and RAM drives; not network or CD)."""
    out: dict[str, str] = {}
    if IS_WINDOWS:
        import ctypes

        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        mask = k32.GetLogicalDrives()
        for i in range(26):
            if not mask & (1 << i):
                continue
            root = f"{chr(65 + i)}:\\"
            if k32.GetDriveTypeW(ctypes.c_wchar_p(root)) not in (2, 3, 6):
                continue
            v = _win_volume(root)
            if v:
                out[v.serial] = v.mount
        return out
    v = _posix_volume("/")
    return {v.serial: v.mount} if v else {}


def relpath_on(volume: Volume, path: str) -> str:
    rel = os.path.relpath(os.path.abspath(path), volume.mount)
    return "" if rel == "." else rel


# ---------------------------------------------------------------- walking

def _norm(path: str) -> str:
    p = os.path.normcase(os.path.abspath(os.path.expanduser(path)))
    return p.rstrip("\\/") or p


def unique_roots(roots: list[str]) -> list[str]:
    """Drop duplicates and folders inside another chosen folder (they would be walked twice)."""
    normed = sorted({_norm(r): r for r in roots if r}.items())
    out: list[str] = []
    kept: list[str] = []
    for n, original in normed:
        if any(n == k or n.startswith(k + os.sep) for k in kept):
            continue
        kept.append(n)
        out.append(original)
    return out


def _skip_dir(entry: os.DirEntry, names: set[str], excluded: list[str]) -> bool:
    if entry.name.lower() in names:
        return True
    try:
        st = entry.stat(follow_symlinks=False)
    except OSError:
        return True
    if entry.is_symlink():
        return True
    attrs = getattr(st, "st_file_attributes", 0)
    if attrs & FILE_ATTRIBUTE_REPARSE_POINT:
        return True
    if attrs & FILE_ATTRIBUTE_SYSTEM and attrs & FILE_ATTRIBUTE_HIDDEN:
        return True  # "System Volume Information" and similar
    path = _norm(entry.path)
    return any(path == x or path.startswith(x + os.sep) for x in excluded)


def walk(root: str, settings: Settings, extra_names: set[str] | None = None, extra_paths: list[str] | None = None,
         errors: list[str] | None = None, counts: dict | None = None):
    """Yield (absolute path, size, mtime_ns) of candidate photos below `root`. Cloud-only placeholders are skipped
    and counted in counts["cloud_only"]."""
    names = {n.lower() for n in settings.exclude_names} | {n.lower() for n in (extra_names or set())}
    excluded = [_norm(x) for x in [*settings.exclude_paths, *(extra_paths or []), settings.data_dir] if x]
    exts = {e.lower() for e in settings.extensions}
    stack = [root]
    while stack:
        folder = stack.pop()
        try:
            with os.scandir(folder) as it:
                entries = list(it)
        except OSError as e:
            if errors is not None:
                errors.append(f"{folder}: {e.strerror or e}")
            continue
        for entry in entries:
            try:
                if entry.is_dir(follow_symlinks=False):
                    if not _skip_dir(entry, names, excluded):
                        stack.append(entry.path)
                    continue
                if not entry.is_file(follow_symlinks=False):
                    continue
                if os.path.splitext(entry.name)[1].lower() not in exts:
                    continue
                st = entry.stat(follow_symlinks=False)
                attrs = getattr(st, "st_file_attributes", 0)
                if attrs & CLOUD_ONLY:
                    if counts is not None:
                        counts["cloud_only"] = counts.get("cloud_only", 0) + 1
                    continue
                if stat.S_ISLNK(st.st_mode) or attrs & FILE_ATTRIBUTE_REPARSE_POINT:
                    continue
                if st.st_size < settings.min_bytes:
                    continue
                yield entry.path, st.st_size, st.st_mtime_ns
            except OSError as e:
                if errors is not None:
                    errors.append(f"{entry.path}: {e.strerror or e}")


def scan(catalog: Catalog, settings: Settings, roots: list[str], exclude: list[str] | None = None,
         should_stop=lambda: False) -> tuple[ScanResult, list[str]]:
    """Walk every chosen folder and update the catalog. Returns the counts and the error lines (with paths: they go
    only to the private log in the index folder)."""
    res = ScanResult()
    errors: list[str] = []
    extra_names = {x.lower() for x in exclude or [] if not os.path.isabs(x)}
    extra_paths = [x for x in exclude or [] if os.path.isabs(x)]
    scan_id = catalog.begin_scan()
    for root in unique_roots(roots):
        if should_stop():
            break
        vol = volume_of(root)
        if vol is None or not os.path.isdir(root):
            res.offline_roots.append(root)
            continue
        vid = catalog.volume_id(vol.serial, vol.label, vol.mount)
        batch: list[tuple[str, int, int]] = []
        before = len(errors)
        counts: dict = {}
        for path, size, mtime in walk(root, settings, extra_names, extra_paths, errors, counts):
            batch.append((relpath_on(vol, path), size, mtime))
            if len(batch) >= BATCH:
                _flush(catalog, vid, batch, scan_id, res)
                if should_stop():
                    break
        _flush(catalog, vid, batch, scan_id, res)
        res.cloud_only += counts.get("cloud_only", 0)
        if should_stop():
            break
        if len(errors) == before:  # a fully read folder: what it no longer holds is gone
            res.gone += catalog.mark_gone(vid, relpath_on(vol, root), scan_id)
    res.errors = len(errors)
    catalog.end_scan(scan_id, res.as_dict())
    return res, errors


def _flush(catalog: Catalog, vid: int, batch: list, scan_id: int, res: ScanResult) -> None:
    if not batch:
        return
    c = catalog.sync_files(vid, batch, scan_id)
    res.seen += len(batch)
    res.added += c["added"]
    res.changed += c["changed"]
    batch.clear()


def full_path(mount: str | None, relpath: str) -> str | None:
    return os.path.join(mount, relpath) if mount else None


if __name__ == "__main__":  # manual check: python -m photosearch.scanner <folder>
    print(volume_of(sys.argv[1] if len(sys.argv) > 1 else "."))
    print(mounted_volumes())
