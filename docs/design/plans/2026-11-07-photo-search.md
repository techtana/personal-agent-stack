# Private photo search for Open WebUI

**Status:** built and self-tested 2026-11-07 on branch `claude/personal-agent-photo-search-adac30` (service, Pipe,
stack integration, tests; environment and models installed on the reference PC); merged with main's installer feature
catalog on 2026-11-27 (an optional feature in the installer and the tray). Not yet run on the owner's photos; the owner
switches it on, chooses the folders and starts the first index.

## 1. Goal

Search the owner's photos on local drives from Open WebUI:

- by a description in words ("dog on a beach at sunset", in any language SigLIP 2 knows);
- by a photo, where the match may be
  - a **cropped copy** of a stored photo (or the stored photo is a crop of the query), or
  - **the same object in a different scene** (the same mug, bicycle or badge photographed elsewhere).

Photos now (up to ~100 GB at 2-6 MB each, so roughly 17k-50k photos); videos later. Everything stays on this machine.

## 2. Owner decisions (2026-11-07)

| # | Decision |
|---|---|
| P1 | The owner picks the folders to index, in the tray's Photos tab; nothing is indexed until then. Folder paths are personal and the repository is public (plan C9), so they live in the private index folder (`<data_dir>\config.json`), never in `machines/<HOST>.yaml`. |
| P2 | The private index (catalog, vectors, thumbnails, keys, per-file error log) lives at `D:\photo-index`, outside `agent_access.allowed_roots`. The program's environment lives in `D:\media\photo-search`, the models in `D:\huggingface`. |
| P3 | Bulk indexing takes the GPU only after chat has been idle for 10 minutes, unloads the chat model, steps aside as soon as chat or ComfyUI wants the card, and resumes after the next quiet 10 minutes. Small updates run on the CPU. |
| P4 | Only Open WebUI may search. Claude (any Claude Code profile, Claude Desktop) gets no access: no MCP tool, no `.mcp.json` entry, no CLI search, no key in `.env` or `.claude/settings.local.json`. |
| P5 | The Open WebUI surface is a Pipe function shown as its own model, **Photo search**. No chat model is involved and nothing passes through the LiteLLM gateway. |
| P6 | A search answer in the chat holds only opaque, expiring links (thumbnail, open, details) and scores. Path, date and camera appear on a details page that the photo service serves live. |

## 3. Design

```
Open WebUI (browser)                                    photo_search service (127.0.0.1:8190, own venv)
  "Photo search" Pipe ──POST /v1/search (key + caller is Open WebUI)──► SigLIP 2 text and photo vectors
  markdown gallery ◄── signed /t /o /d links ─────────────────────────── DINOv2 tile vectors, SIFT check
                                                                          indexer thread, HTTP server
tray Photos tab / stack.py photos ──/v1/status, /v1/index (key)────────► D:\photo-index: catalog.sqlite,
                                                                          vectors\, thumbs\, config.json,
Ollama /api/ps + keep_alive 0, ComfyUI /queue + /free ◄── GPU hand-off    keys.json, logs\index-errors.log
```

### Models (licences checked through the Hugging Face API at install time; all Apache-2.0)

| Model | Role | Download |
|---|---|---|
| `google/siglip2-so400m-patch14-384` | one vector per photo; text queries (multilingual) and "Similar" | 4.58 GB |
| `facebook/dinov2-with-registers-base` | one vector per tile, for "Same object" | 0.35 GB |
| OpenCV SIFT + RANSAC (`opencv-python-headless`) | confirms "Exact copy or crop" and finds the box | (package) |
| `pillow-heif` | HEIC/HEIF photos (LGPL libheif linked dynamically) | (package) |

Rejected: DINOv3 (custom licence, decision D-M3); Meta PE-Core (Apache-2.0, strong in English, kept as an
alternative); a vision chat model writing captions (slow; later package).

### How a query runs

- **Words:** SigLIP text vector against every photo's SigLIP vector; scores are SigLIP's own probabilities.
- **Photo or crop:**
  - DINOv2 vector of the query against every tile of every photo, best tile per photo: **Same object**.
  - SigLIP photo vector against every photo: **Similar** (with words as well, ranked by both).
  - SIFT and a RANSAC homography on the top 30 candidates: enough inliers and a sane homography mean
    **Exact copy or crop**, with the box where the crop sits.
- **Filters** in the text: `after:2023-06 before:2023-09`, `drive:E`, `top:48`.

### Index

- Tiles per photo: the whole frame, plus squares of 1/k of the short side, half overlapping, for k = 1, 2, 3
  (35 tiles on a square photo, more on a wide one). Configurable as `photo_search.tiles`.
- Vector files (`vectors\`, append-only, fp16) with the catalog committing the row counts after each batch. A crash
  between append and commit is cut back on start. Above 100k tiles the tile vectors are PCA-whitened to 256
  dimensions (refit when they grow fourfold); search is exact (chunked matrix product).
- Catalog (`catalog.sqlite`): volumes by serial number (USB letters may change), files, contents by BLAKE2b hash
  (copies are linked, not embedded again), items (one per photo; one per keyframe for videos later).
- Scanner: the owner's folders, default exclusions (system, program, cache folders), reparse points not followed,
  OneDrive cloud-only placeholders skipped and counted (opening one would download it), small files skipped.
- An unplugged drive keeps its photos in the index; they are searched but cannot be opened or verified.

### Privacy and access

- The service binds 127.0.0.1, refuses foreign `Host` headers and sends no CORS headers.
- `/v1/search` needs the API key **and** the caller must be Open WebUI: the TCP table maps the client's port to its
  process, which must be the process listening on Open WebUI's port (not a child of it), and, when the stack
  recorded Open WebUI's pid, that recorded process (or its launcher's child) with its start time.
- The Pipe's valves hold the path of the key file, not the key, because any program the owner runs can read Open
  WebUI's database (and it sat in the repository checkout before the stack moved into an app folder of its own). The
  Pipe answers Open WebUI's title, tag and follow-up tasks itself.
- The service log in `.run\logs` holds counts and timings only; paths go to `D:\photo-index\logs\index-errors.log`.
- The service gets a minimal environment (none of `.env`'s secrets) and runs with the Hugging Face hub offline.
- Honest limit: on one Windows account any program the owner runs could read the index folder and Open WebUI's own
  data (chats, uploaded query photos). Since the stack runs as an app apart from the source checkout (main,
  2026-11-08), that data sits in `.run\open-webui` in the app's folder, outside the checkout where agent sessions
  work. The controls are: no interface for Claude, the index outside agent folders, a search API that answers only
  Open WebUI, opaque links in chats, and rule 12 in AGENTS.md.

## 4. What was built

| Part | Files |
|---|---|
| Service | `photosearch/` (config, catalog, scanner, imageio, tiles, links, peer, gpu, query, vectors, embed, verify, search, indexer, server, service, fetch, selftest) |
| Pipe | `config/openwebui/functions/photo_search.py` (hand-written) |
| Stack | `scripts/stacklib/photos.py`; hooks in `profile.py`, `paths.py`, `services.py`, `settings.py`, `install.py`, `installer.py`, `smoke.py`, `stack.py`, `tray.py` (Photos tab) |
| Installer feature (2026-11-27) | `features.py` (feature `photos`: estimate, status, switch, opt-in), `config/installer.yaml` (`features.photos` footprint), `syscheck.py` (verdict), `uninstall.py` (Remove keeps the index), `storage.py` (program, models, index), `usage.py` (source `photo-search`), `procname.py` (PAS-PhotoSearch) |
| Profile | `machines/_defaults.yaml` (`ports.photo_search`, `services.photo_search`, `autostart.photo_search`, `photo_search:`); the local `machines/<HOST>.yaml` (`photo_search.data_dir`, written by the installer) |
| Tests | `tests/test_photosearch_core.py`, `test_photosearch_server.py`, `test_photosearch_vectors.py` (numpy), `test_photos.py`, `test_photo_pipe.py`; `photosearch selftest` end to end on generated pictures |

## 5. Verification

- Unit tests: `uv run --with pytest pytest -q`; vectors: `uv run --with numpy --with pytest pytest -q tests/test_photosearch_vectors.py`.
- Self-test (generated pictures only): `uv run scripts/stack.py photos selftest`: a crop is found as an exact copy
  with its box, a pattern pasted into two scenes finds both, "a red circle" ranks the red circle first, a search
  without the key or from another process is refused, links work and tampered links do not.
- `uv run scripts/stack.py smoke --photos-only` adds the live service's health, the refusal of a keyless search and
  the Pipe's presence in Open WebUI.
- The owner, on real photos (no agent session does this): choose folders, Index now, then in Open WebUI's
  Photo search: three descriptions, a cropped copy, an object photographed elsewhere, a HEIC photo, a details page,
  and a day-old chat whose links have expired.

### Measured on the reference PC (an RTX 3060 12 GB; 2026-11-07 and 2026-11-27, generated pictures only)

| What | Result |
|---|---|
| Install | 183 s; Smart App Control accepted every module, including the new OpenCV 5.0.0 and pillow-heif 1.8.1 |
| Memory (2026-11-27) | 0.54 GB of RAM idle, 2.9 GB after a word search (the text tower in bfloat16 on the CPU; 4.4 GB in float32), 3.6 GB after a photo search, 1.07 GB of GPU memory held after a photo search until 10 idle minutes; the index takes about 94 KB per photo |
| Self-test | 9/9 on the GPU |
| Indexing, 48 generated 12 MP JPEGs (53 tiles each) | 4.0 photos/s on the RTX 3060 (2.3/s before the tiles were cut on the GPU), peak 1.6 GB VRAM; so about 1.2 h for 17k photos and 3.5 h for 50k. CPU: 12.9 s per photo |
| Queries | words 0.3 s warm (2.2 s the first time, while the text tower loads); photo about 1 s warm (about 4 s the first time) |
| Exact-copy check | look-alike photos scored 0 inliers; true crops of 40% and 80% of a picture scored 17 and 97 (threshold set to 12). Crops under about a quarter of a flat generated picture did not verify; they rank first under Same object instead. Real photos have far more texture; recheck on the owner's photos |

## 6. Later

- Videos: keyframes per scene change (OpenCV's FFmpeg), the same two models per keyframe, results with a timestamp
  (`contents.kind = 'video'`, `items.t_ms`; `photo_search.videos`).
- Captions and text in photos from a local vision model (package M1), for very specific word searches.
- RAW formats; a cheaper one-pass DINOv2 with pooled regions if indexing is too slow; tuning thresholds on the
  owner's first searches.
