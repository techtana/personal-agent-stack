"""Private photo search for the owner's Open WebUI (plan: docs/design/plans/2026-11-07-photo-search.md).

The service runs in its own Python environment (<media.root>/photo-search/.venv) as `python -m photosearch`, started by
scripts/stacklib/services.py. It indexes the folders the owner picked in the tray, and answers searches only for Open
WebUI's process (peer.py). The private index (catalog, vectors, thumbnails, keys) lives in `photo_search.data_dir`,
outside every folder agent sessions may use.

Modules that import only the standard library and Pillow (config, catalog, scanner, imageio, tiles, links, peer, gpu)
are unit-tested in the project's own venv; torch, transformers, OpenCV and numpy are imported only by embed, vectors,
verify, search, indexer and service.
"""

__version__ = "0.1.0"
