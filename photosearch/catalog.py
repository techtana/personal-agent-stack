"""The photo catalog: volumes, files, photo contents, indexed items and the vector row counts (SQLite, WAL).

Files are identified by (volume serial, path below the volume root), so a USB drive that comes back under another
letter keeps its entries. Identical photos in several folders share one `contents` row (BLAKE2b of the bytes), so a
copy costs one link, not another embedding. `items` hold the vector rows of a content: one for a photo; a video gets
one per keyframe later (t_ms). Vector files are appended first and the rows that point at them are committed after,
together with the committed row counts in `meta`; on start the vector files are cut back to those counts (store.py),
so a crash never leaves a row that points at a half-written vector.
"""
from __future__ import annotations

import os
import sqlite3
import threading
import time
from dataclasses import dataclass
from pathlib import Path

SCHEMA_VERSION = 1

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS volumes(
    id INTEGER PRIMARY KEY, serial TEXT UNIQUE NOT NULL, label TEXT, mount TEXT, last_seen REAL);
CREATE TABLE IF NOT EXISTS contents(
    id INTEGER PRIMARY KEY, hash BLOB UNIQUE NOT NULL, kind TEXT NOT NULL DEFAULT 'photo',
    width INTEGER, height INTEGER, taken_at TEXT, gps_lat REAL, gps_lon REAL, camera TEXT, bytes INTEGER,
    indexed_at REAL, model_version TEXT);
CREATE TABLE IF NOT EXISTS files(
    id INTEGER PRIMARY KEY, volume_id INTEGER NOT NULL REFERENCES volumes(id), relpath TEXT NOT NULL,
    size INTEGER NOT NULL, mtime_ns INTEGER NOT NULL, content_id INTEGER REFERENCES contents(id),
    state TEXT NOT NULL DEFAULT 'pending', error TEXT, seen_scan INTEGER NOT NULL DEFAULT 0,
    UNIQUE(volume_id, relpath));
CREATE INDEX IF NOT EXISTS files_content ON files(content_id);
CREATE INDEX IF NOT EXISTS files_state ON files(state);
CREATE TABLE IF NOT EXISTS items(
    id INTEGER PRIMARY KEY, content_id INTEGER NOT NULL REFERENCES contents(id), t_ms INTEGER,
    global_row INTEGER NOT NULL, region_start INTEGER NOT NULL, region_count INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS items_content ON items(content_id);
CREATE TABLE IF NOT EXISTS scans(
    id INTEGER PRIMARY KEY, started REAL, finished REAL, seen INTEGER DEFAULT 0, added INTEGER DEFAULT 0,
    changed INTEGER DEFAULT 0, gone INTEGER DEFAULT 0, errors INTEGER DEFAULT 0);
"""

# File states: pending (new or changed, waiting for the indexer), linked (points at an indexed content), failed (could
# not be read or decoded; retried only when the file changes), unsupported (too small, wrong format), gone (no longer
# on its volume while that volume was connected).
STATES = ("pending", "linked", "failed", "unsupported", "gone")


@dataclass
class FileRow:
    id: int
    volume_id: int
    relpath: str
    size: int
    mtime_ns: int
    serial: str
    mount: str | None


@dataclass
class NewItem:
    """One indexed photo, ready to commit with the vector rows already appended at these positions."""
    hash: bytes
    file_ids: list[int]
    width: int
    height: int
    taken_at: str | None
    gps_lat: float | None
    gps_lon: float | None
    camera: str | None
    size: int
    global_row: int
    region_start: int
    region_count: int
    kind: str = "photo"
    t_ms: int | None = None


class Catalog:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        self.con = sqlite3.connect(self.path, timeout=30, check_same_thread=False, isolation_level=None)
        self.con.execute("PRAGMA journal_mode=WAL")
        self.con.execute("PRAGMA synchronous=NORMAL")
        self.con.execute("PRAGMA foreign_keys=ON")
        with self.lock:
            self.con.executescript(SCHEMA)
            if self.meta("schema_version") is None:
                self.set_meta("schema_version", str(SCHEMA_VERSION))
            for key in ("global_rows", "region_rows"):
                if self.meta(key) is None:
                    self.set_meta(key, "0")

    def close(self) -> None:
        with self.lock:
            self.con.close()

    def q(self, sql: str, args: tuple | list = ()) -> list[tuple]:
        """Run a read under the lock: one sqlite3 connection must not be used by two threads at once (the indexer's
        decode threads, the HTTP threads and the indexer all read the catalog)."""
        with self.lock:
            return self.con.execute(sql, args).fetchall()

    def q1(self, sql: str, args: tuple | list = ()):
        rows = self.q(sql, args)
        return rows[0] if rows else None

    # ---------------------------------------------------------------- meta
    def meta(self, key: str) -> str | None:
        row = self.q1("SELECT value FROM meta WHERE key=?", (key,))
        return row[0] if row else None

    def set_meta(self, key: str, value: str) -> None:
        with self.lock:
            self.con.execute("INSERT INTO meta(key, value) VALUES(?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                             (key, value))

    def committed_rows(self) -> tuple[int, int]:
        return int(self.meta("global_rows") or 0), int(self.meta("region_rows") or 0)

    # ---------------------------------------------------------------- volumes and scans
    def volume_id(self, serial: str, label: str = "", mount: str = "") -> int:
        with self.lock:
            self.con.execute(
                "INSERT INTO volumes(serial, label, mount, last_seen) VALUES(?, ?, ?, ?) ON CONFLICT(serial) DO UPDATE "
                "SET label=excluded.label, mount=excluded.mount, last_seen=excluded.last_seen",
                (serial, label, mount, time.time()))
            return self.q1("SELECT id FROM volumes WHERE serial=?", (serial,))[0]

    def volumes(self) -> list[dict]:
        rows = self.q("SELECT id, serial, label, mount, last_seen FROM volumes ORDER BY mount")
        return [dict(zip(("id", "serial", "label", "mount", "last_seen"), r)) for r in rows]

    def begin_scan(self) -> int:
        with self.lock:
            return self.con.execute("INSERT INTO scans(started) VALUES(?)", (time.time(),)).lastrowid

    def end_scan(self, scan_id: int, counts: dict) -> None:
        with self.lock:
            self.con.execute("UPDATE scans SET finished=?, seen=?, added=?, changed=?, gone=?, errors=? WHERE id=?",
                             (time.time(), counts.get("seen", 0), counts.get("added", 0), counts.get("changed", 0),
                              counts.get("gone", 0), counts.get("errors", 0), scan_id))

    def last_scan(self) -> dict | None:
        r = self.q1("SELECT id, started, finished, seen, added, changed, gone, errors FROM scans "
                    "WHERE finished IS NOT NULL ORDER BY id DESC LIMIT 1")
        return dict(zip(("id", "started", "finished", "seen", "added", "changed", "gone", "errors"), r)) if r else None

    # ---------------------------------------------------------------- files
    def sync_files(self, volume_id: int, entries: list[tuple[str, int, int]], scan_id: int) -> dict:
        """Record what one walk saw: (relpath, size, mtime_ns) per file. New files and files whose size or time
        changed become pending. Returns {"added": n, "changed": n}."""
        added = changed = 0
        with self.lock:
            self.con.execute("BEGIN")
            try:
                for relpath, size, mtime in entries:
                    row = self.con.execute("SELECT id, size, mtime_ns, state FROM files WHERE volume_id=? AND relpath=?",
                                           (volume_id, relpath)).fetchone()
                    if row is None:
                        self.con.execute("INSERT INTO files(volume_id, relpath, size, mtime_ns, seen_scan) VALUES(?, ?, ?, ?, ?)",
                                         (volume_id, relpath, size, mtime, scan_id))
                        added += 1
                    elif row[1] != size or row[2] != mtime or row[3] == "gone":
                        self.con.execute("UPDATE files SET size=?, mtime_ns=?, state='pending', content_id=NULL, error=NULL, "
                                         "seen_scan=? WHERE id=?", (size, mtime, scan_id, row[0]))
                        changed += 1
                    else:
                        self.con.execute("UPDATE files SET seen_scan=? WHERE id=?", (scan_id, row[0]))
                self.con.execute("COMMIT")
            except BaseException:
                self.con.execute("ROLLBACK")
                raise
        return {"added": added, "changed": changed}

    def mark_gone(self, volume_id: int, prefix: str, scan_id: int) -> int:
        """Files below `prefix` (a path relative to the volume root, '' for the whole volume) that this scan did not
        see. Called only for a folder that was readable, so an unplugged drive never loses its entries."""
        like = (prefix.rstrip("\\/") + os.sep).replace("!", "!!").replace("%", "!%").replace("_", "!_") + "%" if prefix else "%"
        with self.lock:
            cur = self.con.execute(
                "UPDATE files SET state='gone' WHERE volume_id=? AND relpath LIKE ? ESCAPE '!' AND seen_scan<>? AND state<>'gone'",
                (volume_id, like, scan_id))
            return cur.rowcount

    def pending(self, limit: int = 64, serials: list[str] | None = None) -> list[FileRow]:
        """Pending files, oldest first; with `serials`, only those on volumes connected now (files on an unplugged
        drive wait without blocking the rest)."""
        where, args = self._on(serials)
        rows = self.q(
            "SELECT f.id, f.volume_id, f.relpath, f.size, f.mtime_ns, v.serial, v.mount FROM files f "
            f"JOIN volumes v ON v.id=f.volume_id WHERE f.state='pending'{where} ORDER BY f.id LIMIT ?", (*args, limit))
        return [FileRow(*r) for r in rows]

    def count_pending(self, serials: list[str] | None = None) -> int:
        where, args = self._on(serials)
        return self.q1("SELECT COUNT(*) FROM files f JOIN volumes v ON v.id=f.volume_id "
                       f"WHERE f.state='pending'{where}", args)[0]

    @staticmethod
    def _on(serials: list[str] | None) -> tuple[str, tuple]:
        if serials is None:
            return "", ()
        if not serials:
            return " AND 0", ()
        return f" AND v.serial IN ({','.join('?' * len(serials))})", tuple(serials)

    def count_by_state(self) -> dict[str, int]:
        out = dict.fromkeys(STATES, 0)
        out.update(dict(self.q("SELECT state, COUNT(*) FROM files GROUP BY state")))
        return out

    def fail_file(self, file_id: int, state: str, error: str) -> None:
        assert state in ("failed", "unsupported")
        with self.lock:
            self.con.execute("UPDATE files SET state=?, error=?, content_id=NULL WHERE id=?", (state, error[:500], file_id))

    def content_by_hash(self, digest: bytes) -> int | None:
        r = self.q1("SELECT c.id FROM contents c WHERE c.hash=? AND EXISTS (SELECT 1 FROM items i WHERE i.content_id=c.id)",
                    (digest,))
        return r[0] if r else None

    def link_files(self, file_ids: list[int], content_id: int) -> None:
        with self.lock:
            self.con.executemany("UPDATE files SET state='linked', content_id=?, error=NULL WHERE id=?",
                                 [(content_id, f) for f in file_ids])

    # ---------------------------------------------------------------- items
    def commit_items(self, items: list[NewItem], global_rows: int, region_rows: int, model_version: str) -> list[int]:
        """Insert the contents and items of one batch and move the committed vector counts, in one transaction.
        Returns the content ids, in the order of `items`."""
        ids: list[int] = []
        now = time.time()
        with self.lock:
            self.con.execute("BEGIN")
            try:
                for it in items:
                    cid = self.con.execute(
                        "INSERT INTO contents(hash, kind, width, height, taken_at, gps_lat, gps_lon, camera, bytes, indexed_at, "
                        "model_version) VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT(hash) DO UPDATE SET "
                        "indexed_at=excluded.indexed_at, model_version=excluded.model_version RETURNING id",
                        (it.hash, it.kind, it.width, it.height, it.taken_at, it.gps_lat, it.gps_lon, it.camera, it.size,
                         now, model_version)).fetchone()[0]
                    self.con.execute("INSERT INTO items(content_id, t_ms, global_row, region_start, region_count) VALUES(?, ?, ?, ?, ?)",
                                     (cid, it.t_ms, it.global_row, it.region_start, it.region_count))
                    self.con.executemany("UPDATE files SET state='linked', content_id=?, error=NULL WHERE id=?",
                                         [(cid, f) for f in it.file_ids])
                    ids.append(cid)
                self.con.execute("UPDATE meta SET value=? WHERE key='global_rows'", (str(global_rows),))
                self.con.execute("UPDATE meta SET value=? WHERE key='region_rows'", (str(region_rows),))
                self.con.execute("COMMIT")
            except BaseException:
                self.con.execute("ROLLBACK")
                raise
        return ids

    def items(self) -> list[tuple]:
        """(item_id, content_id, global_row, region_start, region_count, taken_at) for every item, by global_row."""
        return self.q(
            "SELECT i.id, i.content_id, i.global_row, i.region_start, i.region_count, c.taken_at FROM items i "
            "JOIN contents c ON c.id=i.content_id ORDER BY i.global_row")

    def live_contents(self) -> dict[int, list[int]]:
        """content_id -> volume ids holding a linked copy; contents with no linked file are left out (deleted)."""
        out: dict[int, list[int]] = {}
        for cid, vid in self.q("SELECT DISTINCT content_id, volume_id FROM files WHERE state='linked'"):
            out.setdefault(cid, []).append(vid)
        return out

    def item(self, item_id: int) -> dict | None:
        r = self.q1(
            "SELECT i.id, i.content_id, i.t_ms, c.width, c.height, c.taken_at, c.gps_lat, c.gps_lon, c.camera, c.bytes, c.kind, "
            "c.hash FROM items i JOIN contents c ON c.id=i.content_id WHERE i.id=?", (item_id,))
        keys = ("id", "content_id", "t_ms", "width", "height", "taken_at", "gps_lat", "gps_lon", "camera", "bytes", "kind", "hash")
        return dict(zip(keys, r)) if r else None

    def item_ids_from(self, global_row: int) -> dict[int, int]:
        """global_row -> item id for the items from `global_row` on (a batch just committed)."""
        return dict(self.q("SELECT global_row, id FROM items WHERE global_row >= ?", (global_row,)))

    def reset_index(self, model_version: str) -> None:
        """Forget every vector (a model change): photos become pending again; the folders and files stay known."""
        with self.lock:
            self.con.execute("BEGIN")
            try:
                self.con.execute("DELETE FROM items")
                self.con.execute("UPDATE files SET state='pending', content_id=NULL, error=NULL WHERE state IN ('linked', 'failed')")
                self.con.execute("DELETE FROM contents")
                self.con.execute("UPDATE meta SET value='0' WHERE key IN ('global_rows', 'region_rows')")
                self.con.execute("INSERT INTO meta(key, value) VALUES('model_version', ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                                 (model_version,))
                self.con.execute("COMMIT")
            except BaseException:
                self.con.execute("ROLLBACK")
                raise

    def retry_failed(self) -> int:
        with self.lock:
            return self.con.execute("UPDATE files SET state='pending', error=NULL WHERE state='failed'").rowcount

    def files_of(self, content_id: int) -> list[dict]:
        rows = self.q(
            "SELECT f.id, f.relpath, v.serial, v.label, v.mount FROM files f JOIN volumes v ON v.id=f.volume_id "
            "WHERE f.content_id=? AND f.state='linked' ORDER BY f.id", (content_id,))
        return [dict(zip(("id", "relpath", "serial", "label", "mount"), r)) for r in rows]

    def failures(self, limit: int = 1000) -> list[tuple[str, str, str, str]]:
        """(mount, relpath, state, error) of failed and unsupported files, for the private error log."""
        return self.q(
            "SELECT v.mount, f.relpath, f.state, f.error FROM files f JOIN volumes v ON v.id=f.volume_id "
            "WHERE f.state IN ('failed', 'unsupported') ORDER BY f.id DESC LIMIT ?", (limit,))

    def stats(self) -> dict:
        by_state = self.count_by_state()
        contents = self.q1("SELECT COUNT(*) FROM contents c WHERE EXISTS (SELECT 1 FROM items i WHERE i.content_id=c.id)")[0]
        per_volume = dict(self.q(
            "SELECT volume_id, COUNT(DISTINCT content_id) FROM files WHERE state='linked' GROUP BY volume_id"))
        return {"files": by_state, "photos": contents, "per_volume": per_volume}
