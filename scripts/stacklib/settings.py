"""Editable machine settings for the tray's Settings tab.

Each setting maps to one key under a top-level section of machines/<HOST>.yaml. Saving patches only those lines, so the
owner's comments and every other key stay as written; the result is re-parsed and must read back the new values before
it replaces the file. Applying then rebuilds the generated configs and restarts what the change affects.
"""
from __future__ import annotations

import urllib.error
from dataclasses import dataclass, field

import yaml

from . import agents_build, catalog, claude_access, litellm_build, ollama, services, winget_build
from . import profile as prof
from .yamledit import dump_scalar as _dump_scalar, set_key  # noqa: F401 - set_key is imported from here by install.py

CTX_CHOICES = [str(n) for n in catalog.context_choices()]
from .dictation.cleanup import DEFAULT_PROMPT as CLEANUP_PROMPT  # noqa: E402
from .dictation.hotkey import CHOICES as HOTKEY_CHOICES, MENU_CHOICES, READ_CHOICES, REFINE_CHOICES  # noqa: E402
from .dictation.models import CHOICES as MODEL_CHOICES, LANGUAGES  # noqa: E402
from .dictation.refine import BUILTIN as REFINE_STYLES  # noqa: E402
from .dictation.speak import DEVICES, KOKORO_CHOICES, SPEEDS, voice_choices  # noqa: E402

VOICES = voice_choices()   # Kokoro's voices and this PC's Windows voices (from the registry)


@dataclass
class Setting:
    section: str          # top-level key in the machine file
    key: str
    label: str
    kind: str             # "model" | "choice" | "bool" | "search" (a long list: the tray opens a search picker)
                          # | "text" (several lines: the tray shows a text box)
    help: str
    effect: str           # "gateway" | "phoenix" | "open_webui" | "ollama"
    choices: list[str] = field(default_factory=list)
    # bool settings store these values for on / off
    on_off: tuple = (True, False)
    labels: dict = field(default_factory=dict)  # "search" settings: the name shown for each stored value
    advanced: bool = False  # the tray keeps it in its group's "Advanced" part, closed until you open it
    # "text" settings: the built-in value. The box shows it while the file holds ''; a box holding it (or nothing)
    # saves '', so the built-in text stays in the code and later improvements to it still apply.
    default: str = ""
    show_code: bool = True  # "search" settings: the picker shows each value's code beside its name (languages)
    lines: int = 12         # "text" settings: the box's height in lines


SETTINGS = [
    Setting("models", "primary", "Primary model", "model",
            "Answers local-primary and every <department>-local alias.", "gateway"),
    Setting("models", "primary_num_ctx", "Primary context (tokens)", "choice",
            "Larger contexts use more VRAM; 32k fits the 9B fully on a 12 GB GPU.", "gateway", CTX_CHOICES),
    Setting("models", "primary_options", "Memory-map primary weights", "bool",
            "Needed for MoE models whose experts live in RAM (the 35B); leave off for dense models.", "gateway",
            on_off=({"use_mmap": True}, {})),
    Setting("models", "small", "Small model", "model", "Answers local-small (cheap tier and housekeeping).", "gateway"),
    Setting("models", "small_num_ctx", "Small context (tokens)", "choice",
            "Keep equal to the primary context when both use the same model, or Ollama reloads between tiers.",
            "gateway", CTX_CHOICES),
    Setting("observability", "jsonl_traces", "Write usage traces", "bool",
            "The gateway logs each request to traces/litellm/; the Usage tab and retros read them.", "gateway"),
    Setting("observability", "model_label", "Show model in replies", "bool",
            "Each chat reply ends with the model that answered, and the image model after an image.", "gateway"),
    Setting("observability", "phoenix", "Trace viewer (Phoenix)", "bool",
            "Runs Phoenix and sends gateway spans to it. Smart App Control currently blocks Phoenix here.", "phoenix"),
    Setting("services", "open_webui", "Chat in the browser (Open WebUI)", "bool",
            "Run the chat UI at http://127.0.0.1:3000.", "open_webui", on_off=("native", "off")),
    Setting("services", "comfyui", "Image generation (ComfyUI)", "bool",
            "Run ComfyUI at http://127.0.0.1:8188 for the chat's image button. Needs media.root and `stack.py setup`.",
            "comfyui", on_off=("native", "off")),
    Setting("services", "photo_search", "Photo search", "bool",
            "Private search of your photos, used only by Open WebUI's Photo search model. Needs `stack.py photos install`; "
            "choose the folders in the Photos tab.", "photo_search", on_off=("native", "off")),
    Setting("photo_search", "gpu", "Photo indexing on the GPU", "choice",
            "auto: big backlogs use the GPU after chat has been idle for 10 minutes and step aside when you chat. "
            "never: the CPU only (the first index then takes many hours).", "photo_search", ["auto", "never"]),
    Setting("services", "dictation", "Voice typing", "bool",
            "A mic button and a hotkey that type what you say into any app, with Whisper on this machine. Needs "
            "`stack.py dictate install` once.", "dictation", on_off=("native", "off")),
    Setting("dictation", "hotkey", "Voice typing hotkey", "choice",
            "Tap it to talk until you stop; hold it to talk while held. Esc cancels.", "dictation", HOTKEY_CHOICES),
    Setting("dictation", "mode", "When to type", "choice",
            "polish: when you finish, cleaned up by the local model. live: each phrase as soon as you pause.",
            "dictation", ["polish", "live"]),
    Setting("dictation", "style", "Cleanup", "choice",
            "verbatim: as heard. clean: drops fillers and false starts, fixes punctuation. concise: also shortens.",
            "dictation", ["verbatim", "clean", "concise"]),
    Setting("dictation", "silence_stop_s", "Stop after quiet (seconds)", "choice",
            "How long a pause ends the recording once you have spoken.", "dictation", ["1.5", "2.0", "3.0", "4.0", "6.0"]),
    Setting("dictation", "language", "Language", "search",
            "Any of Whisper's 100 languages; type to search. Parakeet knows 25 European ones and finds them itself; "
            "Canary-Qwen only English. Detect automatically uses the first phrase; a fixed language is more reliable "
            "for short phrases.", "dictation",
            [code for code, _ in LANGUAGES], labels=dict(LANGUAGES)),
    Setting("dictation", "model", "Speech model", "choice",
            "large-v3-turbo: Whisper, 100 languages, best on the GPU (1.6 GB). large-v3: Whisper's largest (3.1 GB). "
            "parakeet-tdt-0.6b-v3: NVIDIA, 25 European languages, quick on the CPU with no GPU memory (0.7 GB). "
            "canary-qwen-2.5b: NVIDIA, English only, most accurate, 3.3 GB of GPU memory (2.8 GB). small or base: "
            "Whisper for a PC without a GPU. A model whose engine is missing is installed in the background.",
            "dictation", MODEL_CHOICES),
    Setting("dictation", "insert", "Insert text by", "choice",
            "paste: fast, the clipboard is restored afterwards. type: simulated keystrokes for apps that block paste.",
            "dictation", ["paste", "type"]),
    Setting("dictation", "button", "Show the mic button", "bool",
            "The floating button; the hotkey works without it.", "dictation"),
    Setting("dictation", "keep_minutes", "Keep voice typing history for (minutes)", "choice",
            "How long each dictation (as heard and as typed) stays in the history for History and Paste last text "
            "again; older entries are deleted.", "dictation", ["5", "15", "30", "60", "240", "1440"]),
    Setting("dictation", "cleanup_prompt", "Cleanup prompt", "text",
            "What the local model is told to do with each transcript (Clean and Concise). Concise adds a rule to "
            "shorten, and the app adds the reply format (JSON). A reply much longer or shorter than the transcript is "
            "still refused, and the transcript is typed instead. Applies without restarting voice typing.",
            "dictation", advanced=True, default=CLEANUP_PROMPT),
    Setting("refine", "hotkey", "Refine hotkey", "choice",
            "Rewrites the selected text in any app with the default style. Esc cancels while the model works.",
            "dictation", REFINE_CHOICES),
    Setting("refine", "menu_hotkey", "Refine style menu hotkey", "choice",
            "Opens a menu of every refine style at the text cursor (or the mouse pointer, in apps that hide their "
            "cursor from Windows). Press 1-9 or click a style to rewrite the selection with it; Esc closes the menu.",
            "dictation", MENU_CHOICES),
    Setting("refine", "default", "Default refine style", "choice",
            "What a click on the pencil button and the hotkey do. The button's right-click menu offers every style, "
            "your own (refine.prompts) included.", "refine", [s.id for s in REFINE_STYLES]),
    Setting("refine", "model", "Refine model", "choice",
            "Private gateway alias that rewrites the text: local-primary (the main model) or local-small (quicker "
            "where it is a smaller model).", "refine",
            ["local-primary", "local-small"]),
    Setting("refine", "keep_minutes", "Keep refine history for (minutes)", "choice",
            "How long each suggestion and the text it replaced stay in the refine log for History and Revert; older "
            "entries are deleted.", "refine", ["5", "15", "30", "60", "240", "1440"]),
    Setting("refine", "auto_copy", "Copy refined text to the clipboard", "bool",
            "Off: what you copied stays on the clipboard, and the bubble's Copy button puts the refined text there "
            "when you want it. On: the refined text always ends up on the clipboard too, replacing what you copied.",
            "refine"),
    Setting("refine", "button", "Show the refine button", "bool",
            "The pencil button next to the mic; the hotkey works without it.", "dictation"),
    Setting("read_aloud", "enabled", "Read aloud", "bool",
            "A speaker button and a hotkey that read the selected text in any app aloud, on this PC. Part of the voice "
            "typing app; needs the installer's Read aloud feature (or `stack.py read-aloud install`) once.",
            "dictation"),
    Setting("read_aloud", "hotkey", "Read aloud hotkey", "choice",
            "Reads the selected text in any app aloud; press it again (or Esc) to stop.", "dictation", READ_CHOICES),
    Setting("read_aloud", "voice", "Voice", "search",
            "Kokoro's voices are natural and run on the CPU (about 3x faster than real time); Windows voices are "
            "instant and flatter. Type to search; the speaker button's menu has the same list.", "read_aloud",
            [vid for vid, _ in VOICES], labels=dict(VOICES), show_code=False),
    Setting("read_aloud", "speed", "Speed", "choice", "How fast the voice reads; 1.0 is its normal pace.",
            "read_aloud", list(SPEEDS)),
    Setting("read_aloud", "device", "Runs on", "choice",
            "Where Kokoro makes speech. gpu: about 0.3 s per sentence and 1 GB of GPU memory (needs the GPU libraries, "
            "which `stack.py read-aloud install` adds when this is gpu or auto on an NVIDIA PC). cpu: about 1.5 s per "
            "sentence, no GPU memory. auto: the GPU when its libraries are installed. Applies at the next reading.",
            "read_aloud", list(DEVICES)),
    Setting("read_aloud", "auto_language", "Voice per language", "bool",
            "Text clearly written in another language is read by a voice for that language, when one is available.",
            "read_aloud"),
    Setting("read_aloud", "button", "Show the read aloud button", "bool",
            "The speaker button next to the mic; the hotkey works without it.", "dictation"),
    Setting("read_aloud", "pause_sentence_ms", "Pause after a sentence (ms)", "choice",
            "Silence between sentences. The voices' own silence around each sentence is trimmed first, so this is "
            "the whole gap.", "read_aloud", ["100", "200", "300", "400", "500", "700"], advanced=True),
    Setting("read_aloud", "pause_item_ms", "Pause after a list item or heading (ms)", "choice",
            "Silence after each bullet, numbered item, heading or table row.", "read_aloud",
            ["300", "400", "600", "800", "1000", "1500"], advanced=True),
    Setting("read_aloud", "pause_paragraph_ms", "Pause after a paragraph (ms)", "choice",
            "Silence between paragraphs.", "read_aloud", ["500", "700", "1000", "1500", "2000", "3000"],
            advanced=True),
    Setting("read_aloud", "break_every", "Longer break every (sentences)", "choice",
            "After this many sentences in a row, a longer break gives the listener a moment to take them in; a "
            "paragraph break starts the count again. 0 = never.", "read_aloud",
            ["0", "3", "4", "5", "6", "8", "10"], advanced=True),
    Setting("read_aloud", "break_ms", "Longer break (ms)", "choice", "How long that break lasts.", "read_aloud",
            ["1000", "1500", "2000", "2500", "3000"], advanced=True),
    Setting("read_aloud", "esc_stops", "Esc stops reading", "bool",
            "While it reads, Esc stops it, and other apps do not get Esc until it finishes.", "read_aloud",
            advanced=True),
    Setting("read_aloud", "kokoro", "Kokoro weights", "choice",
            "fp32: the full model (326 MB). int8: smaller (92 MB) and as fast on this kind of CPU. off: Windows voices "
            "only. A change downloads the new weights at the next reading.", "read_aloud", list(KOKORO_CHOICES),
            advanced=True),
    Setting("claude_access", "enabled", "Let Claude use the stack", "bool",
            "Claude Code reaches the gateway and the agent tools with keys of its own. Off: both refuse those keys from "
            "the next request, without a restart. It cannot stop a program that reads the stack's own keys in .env or "
            "turns the switch back on, and Ollama and ComfyUI take no key at all.", "claude"),
    Setting("web_filter", "enabled", "Block unsafe sites", "bool",
            "Keeps Open WebUI's web search and page fetches away from the sites below: results from them are dropped "
            "and their pages are not opened. Claude Desktop and Claude Code are outside the stack; the Claude security "
            "audit reports what covers them.", "web_filter"),
    Setting("web_filter", "block", "Your blocked sites", "text",
            "One site per line (a site covers its subdomains; # starts a comment). They come first, so they are "
            "always in both of Open WebUI's filters.", "web_filter", lines=5),
    Setting("web_filter", "allow", "Never block", "text",
            "Sites a list names that you still want, one per line. A site whose parent domain is blocked stays "
            "blocked: Open WebUI has no exceptions, so unblock the parent instead.", "web_filter", lines=3),
    Setting("web_filter", "exfiltration", "Request catchers and tunnels", "bool",
            "Services that log every request sent to them (webhook.site, ngrok, interact.sh...). A page with hidden "
            "instructions can tell a model to send your data to one; this list ships with the stack.", "web_filter"),
    Setting("web_filter", "data_brokers", "People-search and data broker sites", "bool",
            "Sites that collect and sell personal data (Spokeo, Whitepages...), so models do not gather it from "
            "search results; ships with the stack.", "web_filter"),
    Setting("web_filter", "phishing", "Phishing sites (Phishing Army)", "bool",
            "Pages that copy a sign-in or payment page; downloaded from phishing.army and refreshed daily.",
            "web_filter"),
    Setting("web_filter", "threats", "Malware and scam sites (Hagezi, ~190,000)", "bool",
            "Downloaded from Hagezi. It is larger than the web search filter's limit below, so only its first sites "
            "fit after the other lists. Protective DNS (Quad9, Cloudflare 1.1.1.2) covers all of it, for every app.",
            "web_filter"),
    Setting("web_filter", "max_sites", "Most sites in the web search filter", "choice",
            "Open WebUI compares every search result with every site in turn: about 0.2 s per 10,000 sites per "
            "search on the reference PC. Your sites and the shipped lists come first.", "web_filter",
            ["10000", "25000", "50000", "100000", "200000"], advanced=True),
    Setting("web_filter", "refresh_hours", "Download the lists again every (hours)", "choice",
            "A failed download keeps the last copy and is tried again an hour later.", "web_filter",
            ["6", "12", "24", "72", "168"], advanced=True),
    Setting("ollama_env", "OLLAMA_KEEP_ALIVE", "Keep models loaded for", "choice",
            "How long an idle chat model stays in memory, gateway requests included; -1 holds its VRAM until Ollama stops.", "ollama", ["5m", "30m", "1h", "4h", "-1"]),
    Setting("ollama_env", "OLLAMA_KV_CACHE_TYPE", "KV cache precision", "choice",
            "q8_0 halves cache VRAM versus f16 with little quality loss; q4_0 saves more.", "ollama",
            ["f16", "q8_0", "q4_0"]),
    Setting("ollama_env", "OLLAMA_FLASH_ATTENTION", "Flash attention", "bool",
            "Required for a quantised KV cache.", "ollama", on_off=("1", "0")),
    Setting("ollama_env", "OLLAMA_NUM_PARALLEL", "Parallel requests per model", "choice",
            "Each extra slot multiplies the KV cache.", "ollama", ["1", "2", "4"]),
]

EFFECT_TEXT = {
    "gateway": "rebuild configs, restart LiteLLM",
    "phoenix": "rebuild configs, start or stop Phoenix, restart LiteLLM",
    "open_webui": "start or stop Open WebUI",
    "comfyui": "start or stop ComfyUI and turn Open WebUI's image button on or off",
    "ollama": "update Ollama's environment and restart Ollama (interrupts running requests)",
    "photo_search": "start, stop or restart photo search",
    "dictation": "restart voice typing",
    "refine": "nothing to restart (voice typing reads it at the next refine)",
    "read_aloud": "nothing to restart (voice typing reads it at the next reading)",
    "web_filter": "update the blocked sites (Open WebUI restarts when its page-fetch list changes)",
    "claude": "nothing to restart (the gateway and the agent tools check it at the next request)",
}


def refresh_voice_choices(profile: dict) -> None:
    """The read aloud voice picker's list, again: Kokoro's, the Mandarin, Thai and Piper voices downloaded to this PC
    (Download and Remove on the tray's Features card change them), and the Windows voices."""
    from . import dictation
    from .dictation.speak import Config as ReadConfig, voice_choices

    try:
        choices = voice_choices(packs_dir=ReadConfig.from_profile(profile).packs_dir,
                                zh=dictation.zh_installed(profile), th=dictation.th_installed(profile))
    except OSError:
        return
    for s in SETTINGS:
        if (s.section, s.key) == ("read_aloud", "voice"):
            s.choices[:] = [vid for vid, _ in choices]
            s.labels.clear()
            s.labels.update(dict(choices))


def setting_id(s: Setting) -> str:
    return f"{s.section}.{s.key}"


def effect_texts(todo: list[Setting]) -> list[str]:
    """What Apply will do for these changes, for the tray's line above the Apply button."""
    texts = {EFFECT_TEXT[s.effect] for s in todo}
    if {setting_id(s) for s in todo if s.effect == "dictation"} <= LIVE_DICTATION_IDS:
        texts.discard(EFFECT_TEXT["dictation"])
        if any(s.effect == "dictation" for s in todo):
            texts.add("update voice typing (no restart)")
    return sorted(texts)


def tidy_text(value: object) -> str:
    """A "text" setting as it is saved: Unix line ends, no spaces at line ends, no blank lines around it."""
    lines = str(value or "").replace("\r\n", "\n").replace("\r", "\n").split("\n")
    return "\n".join(line.rstrip() for line in lines).strip()


def text_value(s: Setting, value: object) -> str:
    """What a "text" setting amounts to: its built-in default when empty."""
    return tidy_text(value) or tidy_text(s.default)


def current_values(profile: dict) -> dict[str, object]:
    """Effective value of every setting (machine file merged over defaults), in the form the UI edits."""
    m = profile["models"]
    raw = {
        "models": m,
        "observability": profile["observability"],
        "services": profile["services"],
        "ollama_env": profile["ollama_env"],
        "photo_search": profile.get("photo_search") or {},
        "dictation": profile.get("dictation") or {},
        "refine": profile.get("refine") or {},
        "read_aloud": profile.get("read_aloud") or {},
        "web_filter": profile.get("web_filter") or {},
        "claude_access": {"enabled": claude_access.enabled(profile)},   # on unless the profile says false
    }
    out: dict[str, object] = {}
    for s in SETTINGS:
        v = raw[s.section].get(s.key)
        if s.kind == "bool":
            if s.key == "primary_options":
                out[setting_id(s)] = bool((v or {}).get("use_mmap"))
            else:
                out[setting_id(s)] = v == s.on_off[0] or v is True
        elif s.kind == "text":
            out[setting_id(s)] = text_value(s, v)
        else:
            out[setting_id(s)] = "" if v is None else str(v)
    return out


def installed_models(profile: dict) -> list[str]:
    """Chat-capable models pulled into Ollama (embedding and FIM-base models left out)."""
    try:
        tags = ollama.api(f"http://127.0.0.1:{profile['ports']['ollama']}", "/api/tags", timeout=5).get("models", [])
    except (urllib.error.URLError, OSError, ValueError):
        return []
    names = [t.get("name", "") for t in tags]
    return sorted(n for n in names if n and "embed" not in n and not n.endswith("-base"))


def _to_file_value(s: Setting, ui_value: object) -> object:
    if s.kind == "bool":
        return s.on_off[0] if ui_value else s.on_off[1]
    if s.kind == "text":
        text = text_value(s, ui_value)
        return "" if text == tidy_text(s.default) else text
    if s.section == "models" and s.key.endswith("num_ctx"):
        return int(ui_value)
    if s.section == "dictation" and s.key.endswith("_s"):
        return float(ui_value)
    if s.section in ("refine", "dictation") and s.key == "keep_minutes":
        return int(float(ui_value))
    if s.section == "web_filter" and s.key in ("max_sites", "refresh_hours"):
        return int(float(ui_value))
    if s.section == "read_aloud" and s.key == "speed":
        return float(ui_value)
    if s.section == "read_aloud" and (s.key.endswith("_ms") or s.key == "break_every"):
        return int(float(ui_value))
    return str(ui_value)


def changed(profile: dict, edits: dict[str, object]) -> list[Setting]:
    cur = current_values(profile)
    out = []
    for s in SETTINGS:
        sid = setting_id(s)
        if sid not in edits:
            continue
        edit = text_value(s, edits[sid]) if s.kind == "text" else edits[sid]  # spaces and blank lines do not count
        if edit != cur[sid]:
            out.append(s)
    return out


def save(profile: dict, edits: dict[str, object]) -> list[Setting]:
    """Write the edited settings into machines/<HOST>.yaml. Returns the settings that changed."""
    todo = changed(profile, edits)
    if not todo:
        return []
    path = prof.machine_file(profile["name"])
    text = path.read_text(encoding="utf-8")
    for s in todo:
        text = set_key(text, s.section, s.key, _to_file_value(s, edits[setting_id(s)]))
    parsed = yaml.safe_load(text)
    for s in todo:
        want = _to_file_value(s, edits[setting_id(s)])
        if (parsed.get(s.section) or {}).get(s.key) != want:
            raise ValueError(f"could not write {setting_id(s)} safely; edit {path.name} by hand")
    path.write_text(text, encoding="utf-8", newline="\n")
    return todo


# The running voice typing app takes these without a restart: a button shown or hidden, or the cleanup prompt.
LIVE_BUTTONS = {"dictation.button": ("dictation", "show", "hide", "Voice typing button"),
                "refine.button": ("refine", "show_refine", "hide_refine", "Refine button"),
                "read_aloud.button": ("read_aloud", "show_read", "hide_read", "Read aloud button")}
LIVE_RELOAD_IDS = {"dictation.cleanup_prompt", "dictation.keep_minutes"}   # POST /reload takes them
LIVE_DICTATION_IDS = {*LIVE_BUTTONS, *LIVE_RELOAD_IDS}


def _update_dictation(profile: dict, ids: set[str], log) -> bool:
    """Hand button and cleanup-prompt changes (setting ids) to the running voice typing app. True when nothing more is
    needed (it took them, or it is not running and reads them when it starts); False when it must be restarted
    instead (an app from before /reload or the refine button existed answers 404)."""
    from .dictation import control

    port = int(profile["ports"]["dictation"])
    try:
        for sid in sorted(ids & set(LIVE_BUTTONS)):
            section, show, hide, name = LIVE_BUTTONS[sid]
            if section == "read_aloud" and not (profile.get("read_aloud") or {}).get("enabled"):
                continue   # read aloud is off: no button to show; the setting applies when it is turned on
            visible = bool((profile.get(section) or {}).get("button"))
            if not control.call(port, show if visible else hide).get("ok"):
                return False
            log(f"{name} " + ("shown" if visible else "hidden"))
        if ids & LIVE_RELOAD_IDS:
            if not control.call(port, "reload").get("ok"):
                return False
        if "dictation.cleanup_prompt" in ids:
            kind = "your own" if profile["dictation"].get("cleanup_prompt") else "the built-in"
            log(f"Voice typing uses {kind} cleanup prompt from the next dictation")
        if "dictation.keep_minutes" in ids:
            log(f"Voice typing keeps its history for {profile['dictation'].get('keep_minutes')} minutes")
    except OSError:
        pass  # not running: it reads the saved values when it starts
    return True


def _install_speech_engine(profile: dict, ids: set[str], log) -> None:
    """A new speech model whose engine is not in voice typing's environment (Parakeet's onnx-asr, Canary-Qwen's
    transcribe.cpp): run the setup worker's voice typing step, which adds the engine and downloads the model. Voice
    typing picks the model up at its next dictation; the Features card shows the worker's progress."""
    if not ids & {"dictation.model", "dictation.cpu_model"}:
        return
    from . import dictation, install

    model = str(profile["dictation"].get("model") or "")
    try:
        if not dictation.installed(profile):
            return
        missing = dictation.missing_engines(profile)
        if not missing and not dictation.model_cached(profile, model):
            missing = ["the model's files"]
    except OSError:
        return
    if not missing:
        return
    from .dictation.models import label

    try:
        install.start_feature(profile, "voice_typing")
    except (RuntimeError, ValueError, OSError) as e:
        log(f"{label(profile['dictation'].get('model') or '')} needs {', '.join(missing)}: {e}. Use Repair on the "
            "Features card")
        return
    log(f"Installing {', '.join(missing)} for {label(profile['dictation'].get('model') or '')} in the background "
        "(the Features card shows it); voice typing uses the model from the next dictation")


def rebuild(profile: dict) -> None:
    """Same generators as `stack.py build`."""
    agents_build.build_all(profile)
    litellm_build.build(profile)
    winget_build.build()


def apply(old_profile: dict, edits: dict[str, object], log=print) -> dict:
    """Save, rebuild and restart what the change needs. Returns the new resolved profile."""
    todo = save(old_profile, edits)
    profile = prof.resolve_profile(old_profile["name"])
    effects = {s.effect for s in todo}
    if not effects:
        log("No changes.")
        return profile
    log(f"Saved {len(todo)} setting(s) to machines/{profile['name']}.yaml")
    if "claude" in effects:   # first, so a later step that fails cannot leave Claude allowed after "off"
        claude_access.write_switch(profile)
        log("Claude can use the stack again" if claude_access.enabled(profile)
            else "The gateway and the agent tools refuse Claude's keys from the next request")
    supervised = services._task_managed()
    if effects & {"gateway", "phoenix"}:
        rebuild(profile)
        log("Rebuilt gateway and agent configs")
    if "ollama" in effects:
        ollama.set_user_env(profile["ollama_env"])
        log("Restarting Ollama...")
        ollama.restart(f"http://127.0.0.1:{profile['ports']['ollama']}")
    if "phoenix" in effects:
        if profile["observability"].get("phoenix"):
            services.start(profile, ["phoenix"])
        else:
            services.stop(old_profile, ["phoenix"])
    if "comfyui" in effects:
        from . import media

        if profile["services"].get("comfyui") == "native":
            services.start(profile, ["comfyui"])
        else:
            services.stop(old_profile, ["comfyui"])
        keys = media.provision_openwebui(media.openwebui_db(profile), media.image_settings(profile)
                                         or {"image_generation.enable": False})
        if keys and "open_webui" not in effects and profile["services"].get("open_webui") == "native":
            log("Restarting Open WebUI so the image button follows ComfyUI...")
            services.stop(profile, ["open_webui"])
            services.start(profile, ["open_webui"])
    if "photo_search" in effects:
        services.stop(old_profile, ["photo_search"])
        if profile["services"].get("photo_search") == "native":
            problems = services.start(profile, ["photo_search"])
            log(f"Photo search not started: {problems['photo_search']}" if "photo_search" in problems else "Photo search restarted")
        else:
            log("Photo search stopped")
    dictation_ids = {setting_id(s) for s in todo if s.effect == "dictation"}
    if dictation_ids and dictation_ids <= LIVE_DICTATION_IDS:
        # Voice typing that is off reads them when it is turned on; a running app takes them without a restart.
        if profile["services"].get("dictation") != "native" or _update_dictation(profile, dictation_ids, log):
            effects.discard("dictation")
    if "dictation" in effects:
        services.stop(old_profile, ["dictation"])
        if profile["services"].get("dictation") == "native":
            problems = services.start(profile, ["dictation"])
            log(f"Voice typing did not start: {problems['dictation']}" if problems.get("dictation") else "Voice typing restarted")
            _install_speech_engine(profile, {setting_id(s) for s in todo}, log)
        else:
            log("Voice typing stopped")
    if "web_filter" in effects:
        from . import webfilter

        before = webfilter.openwebui_env(old_profile).get(webfilter.FETCH_ENV, "")
        for r in webfilter.maintain(profile):
            log(r.text)
        log(f"Blocked sites: {webfilter.summary(profile)}")
        after = webfilter.openwebui_env(profile).get(webfilter.FETCH_ENV, "")
        if before != after and "open_webui" not in effects and profile["services"].get("open_webui") == "native":
            log("Restarting Open WebUI so its page fetches use the new list...")
            services.stop(profile, ["open_webui"])
            services.start(profile, ["open_webui"])
    if "open_webui" in effects:
        if profile["services"].get("open_webui") == "native":
            services.start(profile, ["open_webui"])
        else:
            services.stop(old_profile, ["open_webui"])
    # comfyui too: the gateway's environment names the image model for the reply label (services.gateway_label_env).
    if effects & {"gateway", "phoenix", "comfyui"}:
        owned = next(r for r in services.status(profile) if r["service"] == "litellm")
        if "litellm" in supervised:
            log("LiteLLM runs under a scheduled task: restart it with `stack.py tasks stop litellm` then `start`")
        elif owned["healthy"] and not owned["pid"]:
            log("LiteLLM was started outside this stack, so it was not restarted; restart it to load the new config")
        else:
            log("Restarting LiteLLM...")
            services.stop(profile, ["litellm"])
            services.start(profile, ["litellm"])
            ok = services.wait_healthy(profile, ["litellm"], timeout=120)["litellm"]
            log("LiteLLM is back" if ok else "LiteLLM did not come back within 2 minutes; see .run/logs/litellm.log")
    return profile
