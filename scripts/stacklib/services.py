"""Start/stop/status for the native services (LiteLLM, Phoenix, orchestrator MCP, Open WebUI, media, voice typing)."""
from __future__ import annotations

import os
import re
import signal
import subprocess
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import IS_WINDOWS, LITELLM_DIR, REPO, TRACES_DIR, catalog, claude_access, env_value, info, load_dotenv, procname, warn, which
from . import webfilter

# Media services (ComfyUI, Kokoro) start before Open WebUI, which points its image and speech settings at them; so does
# photo search, whose Pipe runs inside Open WebUI. Voice typing (dictation) comes last: it needs only the gateway, for
# its cleanup.
SERVICE_ORDER = ["phoenix", "litellm", "orchestrator", "comfyui", "kokoro", "photo_search", "open_webui", "dictation"]


def starts_with_tray(profile: dict, svc: str) -> bool:
    """Whether the tray starts this service when it starts (`autostart:`; anything but false counts as yes)."""
    return (profile.get("autostart") or {}).get(svc, True) is not False


def autostart_services(profile: dict, managed: list[str]) -> list[str]:
    """The services the tray starts when it starts: those it manages whose box is ticked, in start order."""
    return [s for s in managed if starts_with_tray(profile, s)]


def set_autostart(profile: dict, svc: str, on: bool) -> None:
    """Save "Start with the tray" for one service into machines/<HOST>.yaml (comments and other keys kept), and into
    the profile in memory. Raises ValueError when the file does not read back the new value."""
    import yaml

    from . import profile as prof
    from .yamledit import set_key

    if svc not in SERVICE_ORDER:
        raise ValueError(f"unknown service {svc!r}")
    path = prof.machine_file(profile["name"])
    text = set_key(path.read_text(encoding="utf-8"), "autostart", svc, bool(on))
    if ((yaml.safe_load(text) or {}).get("autostart") or {}).get(svc) is not bool(on):
        raise ValueError(f"could not write autostart.{svc} safely; edit {path.name} by hand")
    path.write_text(text, encoding="utf-8", newline="\n")
    profile.setdefault("autostart", {})[svc] = bool(on)

# Services that are uv tools: (uv tool environment, console script). They start through the environment's own
# Python, not the per-script launcher uv writes to ~/.local/bin. Smart App Control judges each executable by
# reputation: every launcher is a unique file (the script is embedded), so it can be blocked (phoenix.exe was,
# WinError 4551), while the environment's python.exe is the same standard venv launcher everywhere and runs.
TOOL_SCRIPTS = {svc: (catalog.tool(tid)["env"], catalog.tool(tid)["script"])
                for svc, tid in (("phoenix", "phoenix"), ("litellm", "litellm"), ("open_webui", "open-webui"))}
_uv_tool_dir_cache: list[Path | None] = []


def _uv_tool_dir() -> Path | None:
    """`uv tool dir`, cached for the life of the process."""
    if not _uv_tool_dir_cache:
        out = ""
        uv = which("uv")
        if uv:
            try:
                # uv writes UTF-8; decoding with the ANSI code page would break on a non-ASCII profile path.
                raw = subprocess.run([uv, "tool", "dir"], capture_output=True, timeout=30, creationflags=subprocess.CREATE_NO_WINDOW if IS_WINDOWS else 0).stdout
                out = raw.decode("utf-8", "replace").strip()
            except (OSError, subprocess.TimeoutExpired):
                out = ""
        _uv_tool_dir_cache.append(Path(out) if out else None)
    return _uv_tool_dir_cache[0]


def _norm_dist(name: str) -> str:
    return re.sub(r"[-_.]+", "_", name).lower()


def _console_script_target(env_dir: Path, dist: str, script: str) -> str | None:
    """The 'module:attr' a console script runs, read from the tool environment's installed entry_points.txt.
    The tool's own distribution is searched first, so a dependency that ships a same-named script cannot win."""
    sites = [env_dir / "Lib" / "site-packages"] if IS_WINDOWS else sorted(env_dir.glob("lib/python*/site-packages"))
    for site in sites:
        eps = sorted(site.glob("*.dist-info/entry_points.txt"), key=lambda ep: (_norm_dist(ep.parent.name.split("-")[0]) != _norm_dist(dist), ep.name))
        for ep in eps:
            section = ""
            for raw in ep.read_text(encoding="utf-8", errors="replace").splitlines():
                line = raw.strip()
                if not line or line[0] in "#;":
                    continue
                if line.startswith("["):
                    section = line
                elif section == "[console_scripts]" and "=" in line:
                    name, target = (part.strip() for part in line.split("=", 1))
                    if name == script:
                        return target.split()[0]  # drop any "[extra]" marker
    return None


def _env_python_version(env_dir: Path) -> tuple[int, int] | None:
    """(major, minor) of a virtual environment's interpreter, from its pyvenv.cfg."""
    try:
        for line in (env_dir / "pyvenv.cfg").read_text(encoding="utf-8", errors="replace").splitlines():
            key, _, value = line.partition("=")
            if key.strip() in ("version_info", "version"):
                major, minor = value.strip().split(".")[:2]
                return int(major), int(minor)
    except (OSError, ValueError):
        pass
    return None


def tool_command(svc: str) -> list[str]:
    """Argv prefix that runs a uv tool's console script through the tool environment's Python.

    `-P` keeps the working directory off sys.path, as the uv launchers do, so folders in the repository can never
    shadow a library; it exists from Python 3.11, so it is added only when the environment is known to be 3.11+.
    Falls back to the launcher on PATH when the environment or entry point cannot be found.
    """
    env_name, script = TOOL_SCRIPTS[svc]
    tool_dir = _uv_tool_dir()
    if tool_dir:
        env_dir = tool_dir / env_name
        python = env_dir / ("Scripts/python.exe" if IS_WINDOWS else "bin/python")
        target = _console_script_target(env_dir, env_name, script)
        if python.exists() and target and ":" in target:
            module, attr = target.split(":", 1)
            code = (
                f"import functools, importlib, sys; sys.argv[0] = {script!r}; "
                f"sys.exit(functools.reduce(getattr, {attr.split('.')!r}, importlib.import_module({module!r}))())"
            )
            version = _env_python_version(env_dir)
            flags = ["-P"] if version and version >= (3, 11) else []
            return [str(python), *flags, "-c", code]
    warn(f"{svc}: uv tool environment '{env_name}' not found; falling back to the '{script}' launcher on PATH")
    return [which(script) or script]


def run_dir(profile: dict) -> Path:
    d = Path(profile["data_dir"])
    (d / "pids").mkdir(parents=True, exist_ok=True)
    (d / "logs").mkdir(parents=True, exist_ok=True)
    return d


def _http_ok(url: str, headers: dict | None = None, timeout: float = 3.0) -> bool:
    try:
        req = urllib.request.Request(url, headers=headers or {})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return 200 <= r.status < 500
    except urllib.error.HTTPError as e:
        return e.code < 500
    except (urllib.error.URLError, OSError):
        return False


def health_url(profile: dict, svc: str) -> str:
    p = profile["ports"]
    return {
        "litellm": f"http://127.0.0.1:{p['litellm']}/health/liveliness",
        "phoenix": f"http://127.0.0.1:{p['phoenix']}/",
        "orchestrator": f"http://127.0.0.1:{p['orchestrator']}/healthz",
        "open_webui": f"http://127.0.0.1:{p['open_webui']}/health",
        "ollama": f"http://127.0.0.1:{p['ollama']}/api/version",
        "comfyui": f"http://127.0.0.1:{p['comfyui']}/system_stats",
        "kokoro": f"http://127.0.0.1:{p['kokoro']}/v1/models",
        "photo_search": f"http://127.0.0.1:{p['photo_search']}/healthz",
        "dictation": f"http://127.0.0.1:{p['dictation']}/health",
    }[svc]


def gateway_label_env(profile: dict) -> dict[str, str]:
    """Switches for infrastructure/litellm/custom_callbacks.py: trace writing, the model label on chat replies, and
    the image model named in that label after Open WebUI made an image (it calls ComfyUI directly, not the gateway)."""
    from . import media

    obs = profile["observability"]
    label = bool(obs.get("model_label", True))
    return {
        "AGENT_STACK_JSONL_TRACES": "1" if obs.get("jsonl_traces", True) else "0",
        "AGENT_STACK_MODEL_LABEL": "1" if label else "0",
        "AGENT_STACK_IMAGE_LABEL": media.image_label(profile) if label else "",
    }


def commands(profile: dict) -> dict[str, dict]:
    """Command line, cwd and env for each native service."""
    dotenv = load_dotenv()
    p = profile["ports"]
    d = run_dir(profile)
    master = env_value("LITELLM_MASTER_KEY", dotenv)
    base_env = dict(os.environ)
    base_env.update({k: v for k, v in dotenv.items() if k not in base_env})
    base_env["PYTHONIOENCODING"] = "utf-8"
    out: dict[str, dict] = {}
    if profile["observability"].get("phoenix"):
        out["phoenix"] = {
            "cmd": [*tool_command("phoenix"), "serve"],
            "cwd": str(REPO),
            "env": {**base_env, "PHOENIX_PORT": str(p["phoenix"]), "PHOENIX_GRPC_PORT": str(p["phoenix_grpc"]), "PHOENIX_HOST": "127.0.0.1", "PHOENIX_WORKING_DIR": str(d / "phoenix")},
        }
    litellm_env = {**base_env, "LITELLM_MASTER_KEY": master, "TRACES_DIR": str(TRACES_DIR / "litellm"), "LITELLM_LOG": "INFO"}
    litellm_env.update(gateway_label_env(profile))
    # Claude's own gateway key and the switch that lets it work (infrastructure/litellm/custom_auth.py)
    litellm_env.update({claude_access.GATEWAY_KEY: env_value(claude_access.GATEWAY_KEY, dotenv),
                        **claude_access.service_env(profile)})
    if profile["observability"].get("phoenix"):
        litellm_env.update({"OTEL_EXPORTER": "otlp_http", "OTEL_ENDPOINT": f"http://127.0.0.1:{p['phoenix']}/v1/traces", "OTEL_SERVICE_NAME": "litellm"})
    out["litellm"] = {
        "cmd": [*tool_command("litellm"), "--config", str(LITELLM_DIR / "config.yaml"), "--host", "127.0.0.1", "--port", str(p["litellm"])],
        "cwd": str(LITELLM_DIR),
        "env": litellm_env,
    }
    # The project environment's own Python when it exists (`uv run` would add a uv.exe parent process and sync).
    project_python = REPO / ".venv" / ("Scripts/python.exe" if IS_WINDOWS else "bin/python")
    out["orchestrator"] = {
        "cmd": [str(project_python), "-m", "orchestrator.server"] if project_python.exists()
        else [which("uv") or "uv", "run", "--quiet", "python", "-m", "orchestrator.server"],
        "cwd": str(REPO),
        "env": {
            **base_env,
            "ORCHESTRATOR_BEARER": env_value("ORCHESTRATOR_BEARER", dotenv),
            # Claude's own bearer and the switch that lets it work (orchestrator/access.py)
            claude_access.TOOLS_KEY: env_value(claude_access.TOOLS_KEY, dotenv),
            **claude_access.service_env(profile),
            "ORCHESTRATOR_PORT": str(p["orchestrator"]),
            "LITELLM_BASE_URL": f"http://127.0.0.1:{p['litellm']}",
            "LITELLM_MASTER_KEY": master,
            "AGENT_STACK_REPO": str(REPO),
        },
    }
    from . import media

    for svc in ("comfyui", "kokoro"):
        if profile["services"].get(svc) == "native":
            spec = media.service_command(profile, svc, base_env)
            if spec:
                out[svc] = spec
    if profile["services"].get("photo_search") == "native":
        from . import photos

        spec = photos.service_command(profile)  # its own minimal environment: no .env secrets
        if spec:
            out["photo_search"] = spec
    if profile["services"].get("open_webui") == "native":
        out["open_webui"] = {
            "cmd": [*tool_command("open_webui"), "serve", "--host", "127.0.0.1", "--port", str(p["open_webui"])],
            "cwd": str(REPO),
            "env": {
                **base_env,
                "DATA_DIR": str(d / "open-webui"),
                "WEBUI_SECRET_KEY": env_value("WEBUI_SECRET_KEY", dotenv),
                "WEBUI_URL": f"http://127.0.0.1:{p['open_webui']}",
                "ENABLE_OPENAI_API": "true",
                "OPENAI_API_BASE_URL": f"http://127.0.0.1:{p['litellm']}/v1",
                "OPENAI_API_KEY": master,
                "ENABLE_OLLAMA_API": "false",
                **openwebui_embedding_env(profile, master),
                **openwebui_stt_env(profile, env_value("DICTATION_BEARER", dotenv)),
                "ENABLE_EVALUATION_ARENA_MODELS": "false",
                **media.openwebui_env(profile),
                # Blocked sites: the page-fetch filter (read at start) and the search filter's seed for a fresh database.
                **webfilter.openwebui_env(profile),
            },
        }
    from . import dictation

    spec = dictation.service_command(profile, base_env)
    if spec:
        out["dictation"] = spec
    for svc, spec in out.items():
        # Each service runs as PAS-<Name>.exe (procname); plain_cmd is the original, for a copy Windows refuses.
        named = procname.named_cmd(spec["cmd"], svc)
        if named != spec["cmd"]:
            spec["plain_cmd"], spec["cmd"] = spec["cmd"], named
    return out


def openwebui_embedding_settings(profile: dict, master: str | None = None) -> dict[str, object]:
    """Open WebUI config rows that send its document embeddings through the gateway's local-embed alias, so they are
    traced and counted in the tray's Usage tab like every other model call; {} without an embedding model. All four
    rows go together: engine "openai" with Open WebUI's default base URL would send documents to api.openai.com.
    {} as well without LITELLM_MASTER_KEY: every embedding would get 401 from the gateway."""
    if not profile["models"].get("embed"):
        return {}
    key = env_value("LITELLM_MASTER_KEY") if master is None else master
    if not key:
        return {}
    return {"rag.embedding_engine": "openai", "rag.embedding_model": "local-embed",
            "rag.openai.api_base_url": f"http://127.0.0.1:{profile['ports']['litellm']}/v1", "rag.openai.api_key": key}


def openwebui_embedding_env(profile: dict, master: str) -> dict[str, str]:
    """The same as environment variables, which Open WebUI reads only on a fresh install (`stack.py media provision`
    writes the rows into an existing one). Without an embedding model or a gateway key it keeps asking Ollama
    directly."""
    s = openwebui_embedding_settings(profile, master)
    if not s:
        return {"RAG_EMBEDDING_ENGINE": "ollama", "RAG_EMBEDDING_MODEL": "nomic-embed-text",
                "RAG_OLLAMA_BASE_URL": f"http://127.0.0.1:{profile['ports']['ollama']}"}
    return {"RAG_EMBEDDING_ENGINE": str(s["rag.embedding_engine"]), "RAG_EMBEDDING_MODEL": str(s["rag.embedding_model"]),
            "RAG_OPENAI_API_BASE_URL": str(s["rag.openai.api_base_url"]), "RAG_OPENAI_API_KEY": str(s["rag.openai.api_key"])}


def openwebui_stt_settings(profile: dict, key: str | None = None) -> dict[str, object]:
    """Open WebUI config rows that send the microphone in its chat box to voice typing's Whisper (large-v3-turbo on
    the GPU, through the transcription endpoint on the dictation port), so each recording is counted in the tray's
    Usage tab; {} unless voice typing runs here (services.dictation: native), which leaves Open WebUI's own engine
    alone. The rows go together: engine "openai" with Open WebUI's default base URL would send recordings to
    api.openai.com. The key is voice typing's own DICTATION_BEARER (dictation.api_key), never the gateway's master
    key; {} without one. The model row only labels Open WebUI's admin page; voice typing transcribes with
    dictation.model whatever it says."""
    if (profile.get("services") or {}).get("dictation") != "native":
        return {}
    from . import dictation

    key = dictation.api_key() if key is None else key
    if not key:
        return {}
    return {"audio.stt.engine": "openai", "audio.stt.openai.api_base_url": dictation.transcription_url(profile),
            "audio.stt.openai.api_key": key, "audio.stt.openai.api_request_format": "multipart",
            "audio.stt.model": dictation.Config.from_profile(profile).model}


def openwebui_stt_env(profile: dict, key: str) -> dict[str, str]:
    """The same as environment variables, which Open WebUI reads only on a fresh install (`stack.py media provision`
    writes the rows into an existing one). {} keeps Open WebUI's own Whisper."""
    s = openwebui_stt_settings(profile, key)
    if not s:
        return {}
    return {"AUDIO_STT_ENGINE": str(s["audio.stt.engine"]),
            "AUDIO_STT_OPENAI_API_BASE_URL": str(s["audio.stt.openai.api_base_url"]),
            "AUDIO_STT_OPENAI_API_KEY": str(s["audio.stt.openai.api_key"]),
            "AUDIO_STT_OPENAI_API_REQUEST_FORMAT": str(s["audio.stt.openai.api_request_format"]),
            "AUDIO_STT_MODEL": str(s["audio.stt.model"])}


def _pid_file(profile: dict, svc: str) -> Path:
    return run_dir(profile) / "pids" / f"{svc}.pid"


# Pids are reused, so a pid file is trusted (and killed) only when the live process is the same process instance that
# was started: pid files record the process start time (Windows creation FILETIME, Linux /proc starttime ticks, ps
# lstart elsewhere), and a pid counts as the service only while a process with that pid AND that start time exists.
# Paths alone are not enough: every `uv run` shares one uv.exe path, and on Linux a venv's python resolves to a shared
# base interpreter. Pid files from before start times were recorded fall back to these launcher names (and the
# service's PAS-<Name>.exe, see procname).
EXPECTED_IMAGES = {
    "phoenix": ("phoenix",),
    "litellm": ("litellm",),
    "orchestrator": ("uv",),
    "open_webui": ("open-webui",),
    "comfyui": ("python",),
    "kokoro": ("python", "uv"),
    "photo_search": ("python",),
    "dictation": ("pythonw", "python"),
}
EXPECTED_IMAGES = {svc: (*names, procname.NAMES[svc].lower()) for svc, names in EXPECTED_IMAGES.items()}
# Services run with a console that has no window (CREATE_NO_WINDOW), not with no console at all (DETACHED_PROCESS).
# Every recorded pid is a launcher: a venv's Scripts\python.exe or uv.exe, each of which starts the real interpreter as
# a console child. A child of a DETACHED_PROCESS parent gets a brand-new visible console window, and closing that
# window kills the server (observed 2026-10-25: services died when their "CMD windows" were closed). Children of a
# CREATE_NO_WINDOW parent inherit its hidden console instead, so nothing appears on screen and nothing can be closed.
# Asks Windows to start the service outside the launching shell's job object. Windows refuses it when the job
# forbids breakaway; start() then retries without. Observed 2026-10-25: services started this way once stopped and
# once survived the end of the Claude Code session that started them, so persistence across sessions is not assured.
CREATE_BREAKAWAY_FROM_JOB = 0x01000000
WINDOWS_FLAGS = 0x08000000 | 0x00000200 | CREATE_BREAKAWAY_FROM_JOB  # CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP


def _proc_info(pid: int) -> tuple[str | None, str | None]:
    """(executable path, start-time token) of a running process; (None, None) when no such process is running.
    Either part may be None when the platform will not report it (e.g. another user's /proc/<pid>/exe)."""
    if not pid:
        return None, None
    if IS_WINDOWS:
        import ctypes
        from ctypes import wintypes

        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.OpenProcess.restype = wintypes.HANDLE
        k32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
        k32.GetExitCodeProcess.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD))
        k32.QueryFullProcessImageNameW.argtypes = (wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD))
        k32.GetProcessTimes.argtypes = (wintypes.HANDLE, *[ctypes.POINTER(wintypes.FILETIME)] * 4)
        k32.CloseHandle.argtypes = (wintypes.HANDLE,)
        handle = k32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return None, None
        try:
            code = wintypes.DWORD()
            if not k32.GetExitCodeProcess(handle, ctypes.byref(code)) or code.value != 259:  # 259 = STILL_ACTIVE
                return None, None
            buf = ctypes.create_unicode_buffer(32768)
            size = wintypes.DWORD(len(buf))
            exe = buf.value if k32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)) else None
            created, exited, kernel, user = (wintypes.FILETIME() for _ in range(4))
            ok = k32.GetProcessTimes(handle, ctypes.byref(created), ctypes.byref(exited), ctypes.byref(kernel), ctypes.byref(user))
            started = str((created.dwHighDateTime << 32) | created.dwLowDateTime) if ok else None
            return exe, started
        finally:
            k32.CloseHandle(handle)
    proc = Path(f"/proc/{pid}")
    if proc.exists():
        try:
            stat = (proc / "stat").read_text()
            fields = stat[stat.rindex(")") + 2 :].split()  # fields[0] is field 3 (state); comm may contain spaces
            if fields[0] == "Z":
                return None, None  # zombie: already exited
            started = fields[19]  # field 22: starttime in clock ticks since boot
        except (OSError, ValueError, IndexError):
            return None, None
        try:
            exe = os.readlink(proc / "exe")
        except OSError:
            exe = None
        return exe, started
    out = subprocess.run(["ps", "-p", str(pid), "-o", "lstart="], capture_output=True, text=True).stdout.strip()
    if not out:
        return None, None
    comm = subprocess.run(["ps", "-p", str(pid), "-o", "comm="], capture_output=True, text=True).stdout.strip()
    return comm or None, out


def _proc_exe(pid: int) -> str | None:
    return _proc_info(pid)[0]


def _proc_name(pid: int, exe: str | None) -> str:
    """Lower-case program name for the legacy name check (Linux: /proc comm, which names the console script)."""
    try:
        return Path(f"/proc/{pid}/comm").read_text().strip().lower()
    except OSError:
        return Path(exe or "").name.lower().removesuffix(".exe")


def _owned(pid: int, svc: str, started: str | None = None) -> bool:
    """True only when pid is alive AND is the process instance this service started."""
    exe, now_started = _proc_info(pid)
    if not (exe or now_started):
        return False
    if started:
        return now_started == started
    name = _proc_name(pid, exe)  # pid file from before start times were recorded
    return any(name.startswith(img) for img in EXPECTED_IMAGES.get(svc, ()))


def _read_pidfile(pf: Path) -> tuple[int, str | None]:
    """(pid, start-time token) from a pid file "pid / executable / start time"; the token is None for older files."""
    try:
        lines = pf.read_text(encoding="utf-8").splitlines()
        started = lines[2].strip() if len(lines) > 2 else ""
        return int(lines[0].strip() or 0), started or None
    except (OSError, ValueError, IndexError):
        return 0, None


def _write_pidfile(pf: Path, pid: int, exe: str, started: str | None) -> None:
    pf.write_text(f"{pid}\n{exe}\n{started or ''}\n", encoding="utf-8")


def _task_managed() -> set[str]:
    """Services supervised by Task Scheduler or systemd (`stack.py tasks install`); `up`, `down` and the tray leave them alone."""
    from . import tasks

    return tasks.registered()


def log_file(profile: dict, svc: str) -> Path:
    return run_dir(profile) / "logs" / f"{svc}.log"


def last_log_line(profile: dict, svc: str, since: int = 0) -> str:
    """Last non-empty line a service wrote to its log after byte offset `since` (a crash ends with the exception)."""
    try:
        with open(log_file(profile, svc), "rb") as f:
            size = f.seek(0, os.SEEK_END)
            f.seek(max(since, size - 8192))
            lines = [ln.strip() for ln in f.read().decode("utf-8", "replace").splitlines() if ln.strip()]
    except OSError:
        return ""
    return lines[-1][:300] if lines else ""


def spawn(c: dict, **kwargs) -> subprocess.Popen:
    """Popen of a commands() entry. When Windows refuses its PAS-<Name>.exe (Smart App Control or an App Control
    policy, WinError 4551), the copy is marked to be rebuilt signed and the original command runs instead."""
    try:
        return subprocess.Popen(c["cmd"], **kwargs)
    except OSError as e:
        if getattr(e, "winerror", None) != 4551 or not c.get("plain_cmd"):
            raise
        procname.mark_blocked(c["cmd"][0])
        warn(f"Windows refused {Path(c['cmd'][0]).name}; starting {Path(c['plain_cmd'][0]).name} instead")
        return subprocess.Popen(c["plain_cmd"], **kwargs)


def start(profile: dict, services: list[str] | None = None) -> dict[str, str]:
    """Start the services that are not running. Returns, for each service it did not start, the reason in a sentence
    the tray window can show; the command line gets the same text."""
    cmds = commands(profile)
    managed = _task_managed()
    problems: dict[str, str] = {}
    todo = services or [s for s in SERVICE_ORDER if s in cmds]
    if {"litellm", "orchestrator"} & set(todo):
        try:   # the services read Claude's switch from this file on each request; write it from the profile first
            claude_access.write_switch(profile)
        except OSError as e:
            warn(f"Claude's switch file: {e}; the services use the profile's value from their start")
    for svc in todo:
        if svc not in cmds:
            problems[svc] = "not configured on this profile"
            warn(f"{svc}: {problems[svc]}")
            continue
        if svc in managed:
            problems[svc] = f"run by a scheduled task; start it with `uv run scripts/stack.py tasks start {svc}`"
            info(f"{svc}: {problems[svc]}")
            continue
        pf = _pid_file(profile, svc)
        if pf.exists():
            pid, started = _read_pidfile(pf)
            if _owned(pid, svc, started):
                info(f"{svc}: already running (pid {pid})")
                continue
            pf.unlink(missing_ok=True)  # stale: the process is gone or the pid now belongs to something else
        if _http_ok(health_url(profile, svc)):
            info(f"{svc}: something already answers on its port; not starting a second copy")
            continue
        c = cmds[svc]
        log = open(log_file(profile, svc), "ab")
        kwargs: dict = {"cwd": c["cwd"], "env": c["env"], "stdout": log, "stderr": subprocess.STDOUT, "stdin": subprocess.DEVNULL}
        if IS_WINDOWS:
            kwargs["creationflags"] = WINDOWS_FLAGS
        else:
            kwargs["start_new_session"] = True
        try:
            try:
                proc = spawn(c, **kwargs)
            except PermissionError:
                if not IS_WINDOWS:
                    raise
                # The launching shell's job forbids breakaway; the service will stop when that shell's job closes.
                kwargs["creationflags"] &= ~CREATE_BREAKAWAY_FROM_JOB
                proc = spawn(c, **kwargs)
                warn(f"{svc}: could not leave the launching shell's job; it stops when that shell exits")
        except OSError as e:
            if isinstance(e, FileNotFoundError):
                fix = "dictate install" if svc == "dictation" else "setup"
                problems[svc] = f"program not found ({c['cmd'][0]}); run `uv run scripts/stack.py {fix}` to install it"
            elif getattr(e, "winerror", None) == 4551:
                problems[svc] = f"Smart App Control (or an App Control policy) blocked {c['cmd'][0]}: {e.strerror or e}"
            else:
                problems[svc] = f"the system refused to start {c['cmd'][0]}: {e}"
            warn(f"{svc}: {problems[svc]}")
            log.write(f"[stack {time.strftime('%Y-%m-%d %H:%M:%S')}] could not start: {problems[svc]}\n".encode("utf-8"))
            continue
        finally:
            log.close()  # the service holds its own inherited handle
        exe, started = _proc_info(proc.pid)
        if not started:
            warn(f"{svc}: could not read the process start time; `down` will match it by launcher name only")
        _write_pidfile(pf, proc.pid, exe or os.path.abspath(which(c["cmd"][0]) or c["cmd"][0]), started)
        info(f"{svc}: started pid {proc.pid}  (log: {log_file(profile, svc)})")
    return problems


def wait_healthy(profile: dict, services: list[str], timeout: float = 120.0) -> dict[str, bool]:
    deadline = time.time() + timeout
    status = {s: False for s in services}
    while time.time() < deadline and not all(status.values()):
        for s in services:
            if not status[s]:
                status[s] = _http_ok(health_url(profile, s))
        if all(status.values()):
            break
        time.sleep(2)
    return status


def _port(profile: dict, svc: str) -> int:
    return int(profile["ports"][svc])


def parse_listeners(netstat: str, port: int) -> list[int]:
    """Pids listening on TCP `port`, from `netstat -ano -p TCP` (and TCPv6) output."""
    pids: list[int] = []
    for line in netstat.splitlines():
        parts = line.split()
        if len(parts) >= 5 and parts[0].upper().startswith("TCP") and parts[3].upper() == "LISTENING":
            if parts[1].rsplit(":", 1)[-1] == str(port) and parts[4].isdigit() and int(parts[4]) not in pids:
                pids.append(int(parts[4]))
    return pids


def port_pids(port: int) -> list[int]:
    """Pids of the processes listening on a local TCP port: whoever serves it, whoever started them."""
    try:
        if IS_WINDOWS:
            out = ""
            for proto in ("TCP", "TCPv6"):
                raw = subprocess.run(["netstat", "-ano", "-p", proto], capture_output=True, timeout=15,
                                     creationflags=subprocess.CREATE_NO_WINDOW).stdout
                out += raw.decode("ascii", "replace")
            return parse_listeners(out, port)
        out = subprocess.run(["lsof", "-nP", f"-iTCP:{port}", "-sTCP:LISTEN", "-t"], capture_output=True, text=True, timeout=15).stdout
        return sorted({int(x) for x in out.split() if x.isdigit()})
    except (OSError, subprocess.TimeoutExpired):
        return []


def _kill_tree(pid: int) -> None:
    if IS_WINDOWS:
        subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
        return
    try:
        os.killpg(os.getpgid(pid), signal.SIGTERM)
    except OSError:
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            pass  # already gone


def stop(profile: dict, services: list[str] | None = None) -> dict[str, str]:
    """Stop each service's whole process tree: the recorded launcher and its children, then whatever still listens
    on the service's port (a copy started outside this tool, or a child orphaned when its launcher died).
    A service supervised by a scheduled task is left to `stack.py tasks stop`, or its watchdog would restart it.
    Returns, for each service asked for by name that was left running on purpose, the reason (as start() does)."""
    managed = _task_managed()
    problems: dict[str, str] = {}
    for svc in services or list(reversed(SERVICE_ORDER)):
        pf = _pid_file(profile, svc)
        if svc in managed and not pf.exists():
            if services:
                problems[svc] = f"run by a scheduled task; stop it with `uv run scripts/stack.py tasks stop {svc}`"
                info(f"{svc}: {problems[svc]}")
            continue
        if pf.exists():
            pid, started = _read_pidfile(pf)
            if pid and _owned(pid, svc, started):
                _kill_tree(pid)
                info(f"{svc}: stopped pid {pid}")
            elif pid and _proc_exe(pid):
                warn(f"{svc}: pid {pid} now belongs to another process ('{_proc_exe(pid)}'); leaving it alone")
            pf.unlink(missing_ok=True)
        if svc not in profile["ports"]:
            continue
        # Only a port that answers this service's health check is treated as the service's.
        for _ in range(10):
            listeners = port_pids(_port(profile, svc))
            if not listeners or not _http_ok(health_url(profile, svc), timeout=1.0):
                break
            for lp in listeners:
                _kill_tree(lp)
                info(f"{svc}: stopped pid {lp} (listening on port {_port(profile, svc)})")
            time.sleep(0.5)
    return problems


def probe(profile: dict, svc: str) -> dict:
    """Status row of one service. `state` comes from the system, not from any handle held by the caller: "running"
    when the health check answers, "starting" when the recorded process is alive but not answering yet, else "stopped"."""
    pf = _pid_file(profile, svc)
    pid, started = _read_pidfile(pf) if pf.exists() else (0, None)
    pid = pid if pid and _owned(pid, svc, started) else None
    healthy = _http_ok(health_url(profile, svc))
    return {
        "service": svc,
        "pid": pid,
        "healthy": healthy,
        "state": "running" if healthy else "starting" if pid else "stopped",
        "url": health_url(profile, svc) if svc == "ollama" else health_url(profile, svc).rsplit("/", 1)[0],
    }


def status(profile: dict) -> list[dict]:
    """One row per service (see probe()). The checks run in parallel: on Windows a refused connection to a local port
    takes about 2 s, so checking four stopped services one after another took 8 s."""
    names = ["ollama", *SERVICE_ORDER]
    with ThreadPoolExecutor(max_workers=len(names)) as pool:
        return list(pool.map(lambda svc: probe(profile, svc), names))
