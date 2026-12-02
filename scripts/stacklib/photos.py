"""Photo search in the stack: install, service command, a small client for the tray and CLI, the Open WebUI Pipe.

Plan: docs/design/plans/2026-11-07-photo-search.md. The service (photosearch/ at the repository root) runs in its own
environment under media.root; its private index lives in photo_search.data_dir, outside every folder agent sessions
may use. Nothing here searches: by the owner's decision only Open WebUI's "Photo search" model can, so this module has
no search function and the CLI has no search command. Status output carries counts and drive letters, never paths.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

from . import IS_WINDOWS, REPO, TRACES_DIR, which
from . import media, paths

PIPE_FILE = REPO / "config" / "openwebui" / "functions" / "photo_search.py"
PIPE_ID = "photo_search"
REQUIREMENTS = REPO / "photosearch" / "requirements.txt"
# Versions ComfyUI's environment already runs under Smart App Control here: the photo environment uses the same ones.
PIN_PACKAGES = ("torch", "transformers", "tokenizers", "safetensors", "huggingface-hub", "sentencepiece", "pillow",
                "numpy", "psutil", "regex", "pyyaml", "requests", "tqdm", "filelock", "packaging")
# Environment variables the service gets: enough for Python, CUDA and Windows, and none of .env's secrets.
ENV_KEEP = ("SYSTEMROOT", "WINDIR", "PATH", "PATHEXT", "TEMP", "TMP", "USERPROFILE", "LOCALAPPDATA", "APPDATA",
            "HOMEDRIVE", "HOMEPATH", "HOME", "COMPUTERNAME", "NUMBER_OF_PROCESSORS", "PROCESSOR_ARCHITECTURE",
            "PROCESSOR_IDENTIFIER", "OS", "COMSPEC", "LANG", "LC_ALL")


# ---------------------------------------------------------------- profile
def ps(profile: dict) -> dict:
    return profile.get("photo_search") or {}


def enabled(profile: dict) -> bool:
    return (profile.get("services") or {}).get("photo_search") == "native"


def program_dir(profile: dict) -> Path | None:
    p = ps(profile).get("program_dir")
    return Path(p) if p else None


def program_python(profile: dict) -> Path | None:
    d = program_dir(profile)
    return d / ".venv" / ("Scripts/python.exe" if IS_WINDOWS else "bin/python") if d else None


def installed(profile: dict) -> bool:
    py = program_python(profile)
    return bool(py and py.exists())


def hf_home(profile: dict) -> str:
    """The Hugging Face cache the models are in: media.hf_home, else HF_HOME as Windows has it saved (uninstall.hf_home).
    The service gets a trimmed environment, so it must be told; without it, it looked in the default cache."""
    from . import uninstall

    return str(uninstall.hf_home(profile))


def model_dirs(profile: dict) -> list[tuple[str, Path]]:
    """(repository, its folder in the Hugging Face cache) for the two models."""
    from . import uninstall

    return [(repo, uninstall.hf_repo_dir(profile, repo)) for repo, _rev in models(profile)]


def models_cached(profile: dict) -> bool:
    """Both models' weights are in the Hugging Face cache (refs/<revision> names a snapshot holding a .safetensors)."""
    for (repo, rev), (_r, folder) in zip(models(profile), model_dirs(profile)):
        ref = folder / "refs" / (rev or "main")
        sha = ref.read_text(encoding="utf-8").strip() if ref.is_file() else (rev if len(rev or "") == 40 else "")
        snap = folder / "snapshots" / sha if sha else None
        if not (snap and snap.is_dir() and any(snap.glob("*.safetensors"))):
            return False
    return True


def data_dir(profile: dict) -> Path | None:
    d = ps(profile).get("data_dir")
    return Path(d) if d else None


TEXT_MODEL = "google/siglip2-so400m-patch14-384"      # machines/_defaults.yaml photo_search.text_model
REGION_MODEL = "facebook/dinov2-with-registers-base"  # and region_model; here for profiles without the section


def models(profile: dict) -> list[tuple[str, str]]:
    s = ps(profile)
    return [(s.get("text_model") or TEXT_MODEL, s.get("text_revision") or "main"),
            (s.get("region_model") or REGION_MODEL, s.get("region_revision") or "main")]


def service_settings(profile: dict) -> dict:
    """The JSON the service reads from PHOTO_SEARCH_SETTINGS. Nothing personal: folder choices live in data_dir."""
    s, m, p = ps(profile), profile.get("media") or {}, profile["ports"]
    keep = [k for k in ("data_dir", "text_model", "text_revision", "region_model", "region_revision", "tiles", "gpu",
                        "gpu_budget_gb", "bulk_threshold", "yield_idle_minutes", "rescan_minutes", "idle_unload_minutes",
                        "link_hours", "peer_check", "videos", "min_bytes", "min_side", "thresholds") if k in s]
    out = {k: s[k] for k in keep}
    store = (profile.get("ollama_env") or {}).get("OLLAMA_MODELS") or profile.get("model_store") or ""
    hf = hf_home(profile)
    excluded = [x for x in (s.get("program_dir"), m.get("comfyui_dir"), m.get("uv_cache"), hf, store) if x]
    models_cfg = profile.get("models") or {}
    out.update(
        port=int(p["photo_search"]), hf_home=hf, exclude_paths=excluded,
        ollama_url=f"http://127.0.0.1:{p['ollama']}",
        comfyui_url=f"http://127.0.0.1:{p['comfyui']}" if (profile.get("services") or {}).get("comfyui") == "native" else "",
        keep_alive=str((profile.get("ollama_env") or {}).get("OLLAMA_KEEP_ALIVE") or "5m"),
        traces_dir=str(TRACES_DIR / "litellm") if (profile.get("observability") or {}).get("jsonl_traces", True) else "",
        open_webui_port=int(p["open_webui"]),
        open_webui_pidfile=str(Path(profile["data_dir"]) / "pids" / "open_webui.pid"),
        warm_model=models_cfg.get("primary") or "",
        warm_options={"num_ctx": models_cfg.get("primary_num_ctx") or 32768, **(models_cfg.get("primary_options") or {})},
    )
    return out


def service_env(profile: dict) -> dict[str, str]:
    """The service's environment: enough for Python, CUDA and Windows, its settings, and none of .env's secrets."""
    from . import usage_log

    env = {k: v for k, v in os.environ.items() if k.upper() in ENV_KEEP or k.upper().startswith(("CUDA_", "NVIDIA_"))}
    # PYTHONPATH: scripts/, for stacklib.usage_log (one usage record per indexing batch and per search, for the
    # tray's Usage tab: counts and timings, never a path or a query).
    env.update(PYTHONUTF8="1", PYTHONIOENCODING="utf-8", HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1",
               PYTHONPATH=str(REPO / "scripts"), PHOTO_SEARCH_SETTINGS=json.dumps(service_settings(profile)),
               **usage_log.env_for(profile))
    hf = hf_home(profile)
    if hf:
        env["HF_HOME"] = hf
    return env


def service_command(profile: dict) -> dict | None:
    """Command, cwd and env for `photo_search`, or None while it is not installed (start() then says so)."""
    if not installed(profile) or not data_dir(profile):
        return None
    return {"cmd": [str(program_python(profile)), "-m", "photosearch", "serve"], "cwd": str(REPO),
            "env": service_env(profile)}


# ---------------------------------------------------------------- install
def comfyui_pins(profile: dict) -> list[str]:
    """name==version for packages ComfyUI's environment already runs: they passed Smart App Control on this machine."""
    site = Path((profile.get("media") or {}).get("comfyui_dir") or "") / ".venv" / ("Lib/site-packages" if IS_WINDOWS else "lib")
    if not site.exists():
        return []
    want = {re.sub(r"[-_.]+", "-", p).lower() for p in PIN_PACKAGES}
    pins = {}
    for meta in site.rglob("*.dist-info/METADATA"):
        name = version = ""
        for line in meta.read_text(encoding="utf-8", errors="replace").splitlines()[:20]:
            if line.startswith("Name:"):
                name = line.split(":", 1)[1].strip()
            elif line.startswith("Version:"):
                version = line.split(":", 1)[1].strip()
        key = re.sub(r"[-_.]+", "-", name).lower()
        if key in want and version:
            pins[key] = f"{name}=={version}"
    return sorted(pins.values())


def _run_json(cmd: list, env: dict, what: str) -> dict | list:
    r = subprocess.run([str(c) for c in cmd], cwd=REPO, env=env, capture_output=True, text=True, encoding="utf-8",
                       errors="replace", check=False)
    if r.returncode:
        tail = (r.stderr or r.stdout or "").strip().splitlines()[-1:] or ["no output"]
        hint = " Smart App Control refused a DLL; see CodeIntegrity event 3033 for the file." if "Application Control" in tail[0] else ""
        raise RuntimeError(f"{what} failed ({tail[0]}).{hint}")
    return json.loads(r.stdout.strip().splitlines()[-1])


def install(profile: dict, report=lambda *a: None) -> str:
    """Build the photo-search environment under media.root, check its compiled modules, download the two models
    into HF_HOME (licence-checked). Does not create the private index: the service does that when it first starts."""
    media.guarded(profile)
    if not (profile.get("media") or {}).get("root"):
        raise RuntimeError("set media.root first (the installer's media step): the photo-search program lives below it")
    target = program_dir(profile)
    python = program_python(profile)
    uv = which("uv") or "uv"
    env = media._uv_env(profile)
    target.mkdir(parents=True, exist_ok=True)
    if not python.exists():
        base = media.system_python()
        report("creating the photo-search Python environment")
        media._run([uv, "venv", *(["--python", base] if base else []), target / ".venv"], env=env)
    pins = comfyui_pins(profile)
    pin_file = target / "pins.txt"
    pin_file.write_text("\n".join(pins) + "\n", encoding="utf-8")
    torch_pin = next((p for p in pins if p.lower().startswith("torch==")), "torch")
    if subprocess.run([python, "-c", "import torch"], capture_output=True, check=False).returncode:
        report("installing PyTorch (shared with ComfyUI's download cache)")
        media._run([uv, "pip", "install", "--python", python, torch_pin, "--index-url",
                    (profile.get("media") or {}).get("torch_index") or "https://download.pytorch.org/whl/cu130"], env=env)
    report("installing the photo-search packages")
    media._run([uv, "pip", "install", "--python", python, "-r", REQUIREMENTS, *(["-c", pin_file] if pins else [])], env=env)
    versions = _run_json([python, "-m", "photosearch", "check"], env, "the import check")
    report("downloading the models (licence-checked)")
    fetched = _run_json([python, "-m", "photosearch", "fetch", *[f"{r}@{v}" for r, v in models(profile)]],
                        {**env, "HF_HUB_OFFLINE": "0"}, "the model download")
    revs = ", ".join(f"{f['repo'].split('/')[-1]}@{f['revision'][:8]} ({f['licence']})" for f in fetched)
    return f"torch {versions.get('torch')}, opencv {versions.get('opencv')}, HEIC {versions.get('pillow_heif')}; models {revs}"


def save_settings(profile: dict, data: str) -> Path:
    """Write photo_search.data_dir and services.photo_search: native into machines/<HOST>.yaml (comments kept)."""
    import yaml

    from . import profile as prof
    from .settings import set_key

    path = prof.machine_file(profile["name"])
    text = set_key(path.read_text(encoding="utf-8"), "photo_search", "data_dir", data)
    text = set_key(text, "services", "photo_search", "native")
    parsed = yaml.safe_load(text)
    if (parsed.get("photo_search") or {}).get("data_dir") != data or (parsed.get("services") or {}).get("photo_search") != "native":
        raise ValueError(f"could not write photo search into {path.name} safely; edit it by hand")
    path.write_text(text, encoding="utf-8", newline="\n")
    return path


def selftest(profile: dict, device: str | None = None) -> dict:
    """Run the service's self-test on generated pictures in <program_dir>/selftest (inside the allowed roots)."""
    if not installed(profile):
        raise RuntimeError("photo search is not installed; run `uv run scripts/stack.py photos install`")
    env = service_env(profile)   # its own throwaway index: the profile needs no index folder for this
    work = program_dir(profile) / "selftest"
    r = subprocess.run([str(program_python(profile)), "-m", "photosearch", "selftest", "--dir", str(work),
                        *(["--device", device] if device else [])], cwd=REPO, env=env, capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=3600, check=False)
    try:
        return json.loads(r.stdout[r.stdout.index("{"):])
    except ValueError:
        tail = (r.stderr or "").strip().splitlines()[-3:]
        return {"ok": False, "checks": [{"name": "selftest ran", "ok": False, "detail": " | ".join(tail) or f"exit {r.returncode}"}]}


# ---------------------------------------------------------------- client (status and control; never search)
def _key(profile: dict) -> str:
    d = data_dir(profile)
    try:
        return json.loads((d / "keys.json").read_text(encoding="utf-8")).get("api", "") if d else ""
    except (OSError, ValueError):
        return ""


def api(profile: dict, method: str, path: str, body: dict | None = None, timeout: float = 10.0) -> tuple[int, dict]:
    if path.startswith("/v1/search"):
        raise ValueError("searching is for Open WebUI's Photo search model only")
    url = f"http://127.0.0.1:{profile['ports']['photo_search']}{path}"
    data = json.dumps(body or {}).encode() if method == "POST" else None
    req = urllib.request.Request(url, data=data, method=method, headers={
        "Authorization": f"Bearer {_key(profile)}", **({"Content-Type": "application/json"} if data else {})})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read() or b"{}")
        except ValueError:
            return e.code, {}
    except (urllib.error.URLError, OSError) as e:
        return 0, {"error": str(getattr(e, "reason", e))}


def status(profile: dict) -> dict | None:
    code, body = api(profile, "GET", "/v1/status", timeout=5)
    return body if code == 200 else None


def control(profile: dict, action: str) -> tuple[bool, str]:
    code, body = api(profile, "POST", "/v1/index", {"action": action}, timeout=30)
    if code == 0:
        return False, "photo search is not running"
    return code == 200, body.get("message") or body.get("error") or str(code)


def summary(st: dict | None) -> str:
    """One line for the CLI and tray: counts and drive letters only."""
    if not st:
        return "not running"
    if st.get("blocked"):
        return f"blocked: {st['blocked']}"
    ix = st.get("indexing") or {}
    files = st.get("files") or {}
    parts = [f"{st.get('photos', 0):,} photos indexed", f"{st.get('pending_now', 0):,} to index"]
    if files.get("failed") or files.get("unsupported"):
        parts.append(f"{files.get('failed', 0)} failed, {files.get('unsupported', 0)} unsupported")
    offline = [v["letter"] for v in st.get("volumes") or [] if not v["online"]]
    if offline:
        parts.append("not connected: " + ", ".join(f"{x}:" for x in offline))
    state = ix.get("state", "?")
    if state == "indexing":
        state += f" on {ix.get('device')} ({ix.get('done', 0)}/{ix.get('total', 0)}, {ix.get('rate', 0)}/s)"
    elif ix.get("why"):
        state += f" ({ix['why']})"
    if not st.get("folders"):
        parts.append("no folders chosen yet")
    return f"{state}; " + "; ".join(parts)


# ---------------------------------------------------------------- folders (tray only: these are personal paths)
def _photosearch_config():
    if str(REPO) not in sys.path:
        sys.path.insert(0, str(REPO))
    from photosearch import config

    return config


def read_folders(profile: dict) -> tuple[list[str], list[str]]:
    d = data_dir(profile)
    if not d:
        return [], []
    f = _photosearch_config().Folders.load(d)
    return f.roots, f.exclude


def write_folders(profile: dict, roots: list[str], exclude: list[str]) -> None:
    d = data_dir(profile)
    if not d:
        raise ValueError("photo_search.data_dir is not set")
    for r in roots:
        if not Path(r).is_absolute():
            raise ValueError(f"{r} is not a full path")
        if paths.inside(r, [str(d)]):  # a folder that contains the index is fine: the scanner skips the index
            raise ValueError(f"{r} is inside the photo index folder")
    _photosearch_config().Folders(roots=list(dict.fromkeys(roots)), exclude=list(dict.fromkeys(exclude))).save(d)
    api(profile, "POST", "/v1/config/reload", {}, timeout=5)


# ---------------------------------------------------------------- Open WebUI
def provision_pipe(profile: dict) -> str:
    """Install or update the "Photo search" Pipe in Open WebUI's database (after a dated backup). Its valves name the
    key FILE, not the key, so the key never lands in Open WebUI's database. Open WebUI reloads a changed function by
    itself. Returns what happened, or what to do by hand."""
    db = media.openwebui_db(profile)
    manual = (f"In Open WebUI: Admin Panel > Functions > + (new), paste {PIPE_FILE.relative_to(REPO)}, save, switch it on; "
              f"then set its Valves: service_url http://127.0.0.1:{profile['ports']['photo_search']}, key_file "
              f"{(data_dir(profile) or Path('<data_dir>')) / 'keys.json'}")
    if not db.exists():
        return "Open WebUI has no database yet (start it once and create the admin account). " + manual
    source = PIPE_FILE.read_text(encoding="utf-8")
    valves = {"service_url": f"http://127.0.0.1:{profile['ports']['photo_search']}",
              "key_file": str((data_dir(profile) or Path("")) / "keys.json")}
    con = sqlite3.connect(db, timeout=30)
    try:
        cols = {r[1]: r for r in con.execute("PRAGMA table_info(function)")}
        if not cols:
            return "Open WebUI's database has no function table. " + manual
        admin = con.execute("SELECT id FROM user WHERE role='admin' ORDER BY created_at LIMIT 1").fetchone()
        if not admin:
            return "Open WebUI has no admin account yet. " + manual
        now = int(time.time())
        row = {"id": PIPE_ID, "user_id": admin[0], "name": "Photo search", "type": "pipe", "content": source,
               "meta": json.dumps({"description": "Search your own photos by description or by photo. Private: runs on "
                                                  "this computer, answers only here.", "manifest": {"title": "Photo search"}}),
               "valves": json.dumps(valves), "is_active": 1, "is_global": 0, "created_at": now, "updated_at": now}
        missing = [c for c, r in cols.items() if r[3] and r[4] is None and not r[5] and c not in row]
        if missing:
            return f"Open WebUI's function table needs {', '.join(missing)}, which this version of the stack does not fill. " + manual
        row = {k: v for k, v in row.items() if k in cols}
        old = con.execute("SELECT content, valves FROM function WHERE id=?", (PIPE_ID,)).fetchone()
        if old and old[0] == source and json.loads(old[1] or "{}") == valves:
            note = "the Photo search model is already up to date in Open WebUI"
        else:
            backup = db.with_name(f"{db.name}.bak-{time.strftime('%Y%m%d-%H%M%S')}-photos")
            shutil.copy2(db, backup)
            with con:
                if old:
                    sets = ", ".join(f"{k}=?" for k in row if k not in ("id", "created_at", "user_id"))
                    con.execute(f"UPDATE function SET {sets} WHERE id=?",
                                [v for k, v in row.items() if k not in ("id", "created_at", "user_id")] + [PIPE_ID])
                else:
                    con.execute(f"INSERT INTO function({', '.join(row)}) VALUES({', '.join('?' * len(row))})", list(row.values()))
            note = f"installed the Photo search model in Open WebUI (backup {backup.name})"
        task = con.execute("SELECT value FROM config WHERE key='task.model.external'").fetchone() if "config" in {
            r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")} else None
        if task and json.loads(task[0] or '""'):
            note += ("; WARNING: Open WebUI sends chat titles and tags to a task model (task.model.external); photo-search "
                     "chats then pass through it. Clear it in Admin > Settings > Interface to keep them in the Pipe")
        return note
    finally:
        con.close()


def deactivate_pipe(profile: dict) -> bool:
    """Switch the Photo search model off in Open WebUI (photo search removed), after a dated backup. True if it was on."""
    db = media.openwebui_db(profile)
    if not db.exists():
        return False
    con = sqlite3.connect(db, timeout=30)
    try:
        row = con.execute("SELECT is_active FROM function WHERE id=?", (PIPE_ID,)).fetchone()
        if not row or not row[0]:
            return False
        shutil.copy2(db, db.with_name(f"{db.name}.bak-{time.strftime('%Y%m%d-%H%M%S')}-photos"))
        with con:
            con.execute("UPDATE function SET is_active=0, updated_at=? WHERE id=?", (int(time.time()), PIPE_ID))
        return True
    except sqlite3.Error:
        return False
    finally:
        con.close()


def pipe_state(profile: dict) -> str:
    """'' when the Photo search model is installed and on in Open WebUI, else what is wrong (for smoke)."""
    db = media.openwebui_db(profile)
    if not db.exists():
        return "Open WebUI has no database yet"
    con = sqlite3.connect(db, timeout=30)
    try:
        row = con.execute("SELECT is_active, content FROM function WHERE id=?", (PIPE_ID,)).fetchone()
    except sqlite3.Error as e:
        return f"cannot read Open WebUI's functions ({e})"
    finally:
        con.close()
    if not row:
        return "the Photo search model is not installed (`uv run scripts/stack.py photos provision`)"
    if not row[0]:
        return "the Photo search model is switched off in Open WebUI"
    if row[1] != PIPE_FILE.read_text(encoding="utf-8"):
        return "the Photo search model in Open WebUI is older than the repository's (run `photos provision`)"
    return ""


def info_line(profile: dict) -> str:
    return f"photo search: {'on' if enabled(profile) else 'off'}, installed {installed(profile)}, port {profile['ports']['photo_search']}"
