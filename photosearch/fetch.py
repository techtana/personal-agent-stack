"""Install-time model download: check each model's licence, then fetch it into HF_HOME at the configured revision.

Run by `stack.py photos install` inside the photo-search environment, with network access; the service itself runs
with HF_HUB_OFFLINE=1 and reads only these cached files. Open licences only (decision D-M3).
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

OPEN_LICENCES = {"apache-2.0", "mit", "bsd-3-clause", "bsd-2-clause"}
PATTERNS = ["*.json", "*.safetensors", "*.model", "*.txt"]


def licence_of(info) -> str:
    card = getattr(info, "card_data", None) or getattr(info, "cardData", None) or {}
    lic = card.get("license") if isinstance(card, dict) else getattr(card, "license", None)
    if not lic:
        lic = next((t.split(":", 1)[1] for t in (getattr(info, "tags", None) or []) if t.startswith("license:")), "")
    return str(lic or "").lower()


def fetch(models: list[tuple[str, str]], report=print) -> list[dict]:
    from huggingface_hub import HfApi, snapshot_download

    api = HfApi()
    out = []
    for repo, revision in models:
        info = api.model_info(repo, revision=revision or "main")
        lic = licence_of(info)
        if lic not in OPEN_LICENCES:
            raise SystemExit(f"{repo}: licence '{lic or 'unknown'}' is not an open licence (decision D-M3); not downloaded")
        report(f"downloading {repo} ({lic}, revision {info.sha[:12]})")
        # Download by the configured name ("main"), not by the commit: only then does the cache record the name, which
        # the service resolves offline. The snapshot must be the commit whose licence was just checked.
        path = snapshot_download(repo, revision=revision or "main", allow_patterns=PATTERNS)
        if Path(path).name != info.sha:
            raise SystemExit(f"{repo}: {revision} moved to another commit while downloading; run the install again")
        out.append({"repo": repo, "revision": info.sha, "licence": lic, "path": path})
    return out


def main(argv: list[str]) -> int:
    """argv: repo@revision ... ; prints one JSON line with what was fetched."""
    models = [(a.split("@", 1)[0], a.split("@", 1)[1] if "@" in a else "main") for a in argv]
    res = fetch(models, report=lambda m: print(m, file=sys.stderr, flush=True))
    print(json.dumps(res))
    return 0
