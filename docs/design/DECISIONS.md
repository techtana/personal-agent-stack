# Design decisions

Running log, newest first. Never delete an entry; mark a reversed one "Superseded by <date>". Each line gives the
date, the decision, why, the alternatives turned down, and where it came from. Decisions recorded in more detail
elsewhere link there. Architecture decision records (ADR format) live in [../decisions/](../decisions/README.md).

"Pending" marks a decision made in an open pull request that is not on `main` yet. When the pull request merges, the
entry stays and gets a "Done <date>" note.

## 2026-12-02

- **Done 2026-12-03 (PR #72): the tray and the installer get a rounded, modern look drawn from pictures made in pure
  Python.** Rounded buttons, fields, drop-downs, cards, tinted status badges, on/off switches, flat tabs and slim
  scrollbars come from small PNGs that `scripts/stacklib/shapes.py` writes without Pillow, stretched by ttk image
  elements (`scripts/stacklib/theme.py`). Why: the owner asked for a modern look, and the stack keeps no extra
  compiled packages for Smart App Control to judge. Constraints found on the way: Tk 9.0.4 on Windows reads the screen
  back for every picture with partial alpha, so stretched pictures are clear or opaque with a wide middle; progress
  bars keep clam's own drawing, because an image bar looped forever. Rejected: Pillow for the shapes, a web view for
  the windows. Source: `memory/state.md` item 44, [knowledge/tk-desktop-ui.md](../knowledge/tk-desktop-ui.md).
- **Done 2026-12-03 (PR #73): the installer's progress page scrolls its step list.** The box is sized once, after the
  layout settles, against the height the screen leaves. Why: on a 1080-pixel screen the log and Close fell below the
  edge; a first version that measured on every resize flipped between two heights forever. Source: PR #73,
  `memory/lessons.md` 2026-12-02.
- **Done 2026-12-02 (PR #70): keyboard and selection fixes from a `/ux-rules` review.** Enter presses the focused
  button (before, Enter on Back or Cancel ran Next or Install); selected rows use the accent fill; tabbing scrolls a
  hidden control into view; Open links are greyed while their service is down. Source: PR #70, `memory/state.md`
  item 13.
- **Done 2026-12-02 (PR #71): photo search falls back to the saved HF_HOME when the profile names none.** Why: its
  trimmed environment dropped HF_HOME, and the self-test reported cached models as missing. Source: PR #71.

## 2026-11-26

- **Pending (PR #68): the 12 GB GPU / 32 GB RAM class defaults to the dense qwen3.5:9b as primary.** The class used to
  default to the 35B mixture-of-experts model with `use_mmap`. Why: on the reference machine the 9B decodes about twice
  as fast (about 52 against 25 tokens per second), loads in about a third of the time and leaves about 17 GB of RAM
  free instead of about 1 GB. The 35B stays an opt-in in the installer and Settings. Source: PR #68 and its ADR on that
  branch; measurements in `memory/state.md` (Benchmarks).

## 2026-11-18

- **Done 2026-11-19 (PR #67): the owner chooses which modules the tray starts at launch.** A **Start with the tray**
  switch under each managed service writes `autostart:` in the machine profile at once and takes effect at the next
  start. All are on by default; an unticked module still counts as down in the tray icon. Local models have no switch,
  because the Ollama app starts them. Source: `memory/state.md` item 42 (autostart).

## 2026-11-09

- **Done 2026-11-19 (PR #66): speech models beside Whisper for voice typing: NVIDIA Parakeet TDT 0.6B v3 and NVIDIA Canary-Qwen 2.5B.**
  Asked for by the owner, with Whisper large-v3 (offered already) and SenseVoice Small.
  - SenseVoice Small is left out, at the owner's word when asked: its code is MIT, but its weights use the FunASR Model
    Open Source License 1.1, a custom licence (its terms can change, and it ends on "denigration"), which D-M3 (open
    licences only) excludes. The catalog says so where the models are listed.
  - Parakeet runs through onnx-asr 0.12.0 (pure Python, MIT) on the ONNX Runtime voice typing has already, with
    istupakov's int8 ONNX export (0.67 GB, pinned revision, sha256 checked): no new compiled module for Smart App
    Control to judge. On the reference PC the int8 weights ran faster on the CPU (24x real time) than with CUDA (18x),
    and the CPU holds no GPU memory, so `device: auto` keeps it on the CPU. Not offered: the fp32 export (2.4 GB,
    unmeasured) and Parakeet v2 (English only; v3 covers English).
  - Canary-Qwen runs through transcribe.cpp 0.4.1 (ggml, MIT) from its prebuilt Windows wheel (CPU and Vulkan
    libraries, 18 MB) and its Q8_0 GGUF (2.8 GB, handy-computer's conversion, pinned, sha256 checked). Smart App
    Control allowed the DLLs on the first try. Vulkan needs no CUDA, so it runs on AMD and Intel cards too. Turned
    down: NVIDIA's NeMo on PyTorch (Python 3.14 and Windows support doubtful, about 3 GB of PyTorch plus dozens of
    compiled modules to clear with Smart App Control), NVIDIA's NeMo-Speech.cpp (no Canary-Qwen model; binaries from
    an install script, no Python package), CrispASR (no Canary-Qwen), a locally built transcribe.cpp (a self-built
    DLL has no reputation with Smart App Control), Q4_K_M (smaller, with the same test-clean score upstream, but Q8_0
    is closest to NVIDIA's weights and fits).
  - Voice typing's Engine keeps one interface: each catalog entry names its engine; a model slow on the CPU (more than
    3 s per 15 s of speech) gives way to `dictation.cpu_model` there, as Whisper large does; whole files (Open WebUI's
    microphone) are cut at their quietest moments into pieces of at most 25 s. Settings in the tray installs a missing
    engine through the setup worker's voice typing step rather than in the running app.
- **Done 2026-11-19 (PR #66): the installer checks this PC and recommends models and features.** Asked for by the owner: the drive speed
  check became a check of the whole PC whose purpose is the recommendations (`stacklib/syscheck.py`).
  - It runs when the installer's first page opens, because recommendations made during setup (where the drive check
    ran) come after the choice. The drive test runs there too, announced on the card; a report younger than two hours
    is reused, by the installer and by setup's **Check this PC** step, so the drives are not tested twice.
  - It changes only what nobody chose: a value missing from `machines/<HOST>.yaml` starts at the recommended one, and a
    feature it does not recommend starts unticked unless it is installed, on, required or ticked by the owner. Every
    verdict says why, in the Fit column's detail, the drop-downs' tags, the summary, `stack.py check` and the tray's
    Features card.
  - Speech model rule: languages Windows has that Parakeet lacks take Whisper large-v3-turbo; English alone with room
    on the card takes Canary-Qwen (the most accurate); Parakeet's languages take Parakeet (no GPU memory); vocabulary
    hints keep Whisper. Context: the largest measured context that fits beside the speech model; a larger one that fits
    only by estimate is "works", not recommended.
  - Turned down: a CPU speed test (the project environment has no numpy, and a hash or zlib score would misjudge the
    vector work the models do; the check reads cores and AVX2 instead); a separate verdict column with words (the
    table outgrew a 1024-pixel screen; a mark column, with the words in the detail box, fits).
- **Done 2026-11-10 (PR #65): Claude Code reaches the stack with keys of its own, behind a tray switch; one port per service, not a
  second "Claude port".** Asked for by the owner: the stack runs every service and Claude only connects, and its use
  should be switchable from the tray. Claude Code used the stack's own keys (the gateway's master key in profile B and
  in `.claude/settings.local.json`, and the orchestrator's bearer), so it could not be shut out without shutting out
  Open WebUI, OpenClaw and voice typing too. Now `LITELLM_CLAUDE_KEY` and `ORCHESTRATOR_CLAUDE_BEARER` are Claude's;
  the gateway checks them in a LiteLLM custom auth hook (model routes only) and the orchestrator in its token
  verifier. Both read a switch file on each request, so **Block Claude** takes effect at the next request without a
  restart. Turned down: a second port per service, because a port cannot tell which program connects (every local
  program reaches every 127.0.0.1 port, and Windows Firewall does not filter loopback), so it adds nothing over a
  second key, and the gateway would need a second LiteLLM process (about 0.3 GB); refusing processes Claude starts
  (peer process lookup) and a separate Windows account for the stack, left for later. What it cannot stop is said on
  the tray card: Claude Code runs commands as the owner and could read `.env`; Ollama and ComfyUI take no key.
  Source: `scripts/stacklib/claude_access.py`, user guide "Claude's access to the stack".

## 2026-11-08

- **Done 2026-11-08 (PR #64): Thai for read aloud through Kokoro Thai (kunato/wayu-kokoro-thai-v1), an optional voice set, though its
  training speech comes from a non-commercial model.** Asked for by the owner; offered beside the Mandarin set
  (read_aloud.packs `kokoro-th`; Download and Remove in the installer's More voices and on the tray's Features card).
  - Licence: the bundle is Apache-2.0, but its own code shows how it was made: a Kokoro-82M student distilled from
    OmniVoice (k2-fsa), whose weights are CC-BY-NC because of their training data (Emilia), with 12 voices designed
    from text descriptions. That is the kind of data the Piper entry below leaves out. The owner chose, when asked, to
    offer it marked, as with the lessac-based Piper voices: the catalog, the installer's footnote (‡) and the tray's
    row say "synthetic speech from a CC-BY-NC model".
  - Model: the bundle's ONNX export only, three graphs (prosody, curves, decoder) with the harmonic source computed in
    numpy between them (float64 phase, as upstream). 326 MB in the Hugging Face cache at the pinned revision, every
    file's sha256 checked. fp32 only (upstream found fp16 slower and worse; there is no int8 export), whatever
    read_aloud.kokoro says.
  - Front-end: carried into the repo (stacklib/dictation/thai, Apache-2.0, each file says what changed), so it is
    reviewed code under the project's tests and no code runs from a model download. pythainlp normalises the text
    (upstream's normalize.py unchanged); tltk's th2ipa gives IPA with tone digits (four tones on Kokoro's Mandarin
    arrows, the low tone on one new token). English words go through read aloud's espeak-ng.
  - tltk 1.11 declares scikit-learn ~=1.2 (no wheels for Python 3.14), gensim, nltk and sklearn-crfsuite, used only by
    its taggers and parsers. It is installed with --no-deps, and tltk/nlp.py loads with stand-ins for those imports
    and without tltk/__init__ (its corpus module needs gensim). It gave the same th2ipa as the full install (Python
    3.11 with all its dependencies) on 4,004 dictionary words and sentences. Everything installed is pure Python, so
    Smart App Control has nothing to judge.
  - tltk recompiled its few thousand syllable patterns on every word (re's cache holds 512): 0.3-1.2 s a sentence, more
    than the model takes on the GPU. It gets its own `re` with an unbounded compile cache: 30-100 ms, the same output
    on the 4,004 inputs.
  - All 12 speakers offered (3.1-4.9% character errors in a Whisper round trip of 8 sentences each, most of it
    Whisper's own tone marks); women first, then men, each by that score; f_young_clear is the default for Thai.
  - A third Kokoro engine (tts.KokoroTh) on one base with KokoroZh: the same GPU, fallback and idle unload, the
    front-end loading in a thread beside the sessions. The Mandarin-only code became one description of a Kokoro set
    (speak.ModelPack); the zh_* names stay as wrappers. Fixed on the way: a removal plan for read aloud raised KeyError
    on a PC with the Mandarin voices installed (uninstall._pack_items looked every set up among the Piper voices).
  - Turned down: Piper's Thai voice (trained on non-commercial data, so no cleaner than this one); the bundle's 438 MB PyTorch checkpoint and its training code; importing the front-end from the download;
    upstream's misaki-en for English words (spaCy and a pinned en_core_web_sm); tltk with its full dependencies (no
    scikit-learn wheels for Python 3.14); tltk's standalone tltk/th2ipa.py (a stale 1.3.8 copy that looks for data
    files 1.11 no longer ships).
- **Done 2026-11-09 (PR #63): Mandarin Chinese for read aloud through Kokoro v1.1-zh, an optional voice set.** The "next" of the Piper
  entry below: Mandarin's cleanest model, offered like the Piper voices (read_aloud.packs `kokoro-zh`; Download and
  Remove in the installer's More voices and on the tray's Features card).
  - Model: onnx-community's ONNX export of hexgrad/Kokoro-82M-v1.1-zh (Apache-2.0), revision pinned with both weights'
    sha256. Its data, from the model card: 100 Mandarin speakers' recordings "freely and permissively granted" by
    LongMaoData, a dataset company (no public licence text; nothing non-commercial or research-only stated), and 3
    hours of crowdsourced synthetic English. The owner's rule (open licences for weights and training data, no NC, ND
    or research-only) is met as far as the card says; the grant without a licence text and the synthetic English are
    named in the catalog, the installer's footnote and the tray's row, as Kokoro v1.0's synthetic data already is.
  - Front-end: misaki's ZHG2P version 1.1 (Apache-2.0, adapted from PaddleSpeech) on jieba, pypinyin and cn2an (MIT),
    the phonemes the model was trained on; nothing else gives them. Its packages go into voice typing's environment
    only with the Mandarin voices, pinned to versions tested under Smart App Control in a throwaway python.org 3.14
    venv (regex, the one compiled module, loaded; regex 2026.9.29 rather than the 2026.11.8 published that day).
    misaki declares Python below 3.13; uv ignores such upper bounds and it runs on 3.14. English words inside Chinese
    text go through the espeak-ng read aloud already has, not misaki's English G2P (spaCy and torch).
  - Files in the Hugging Face cache at the pinned revision, like Kokoro v1.0's, not in the Piper voices' folder: the
    same loader, the Storage card and removal already handle cache folders, and this PC had them there already.
  - Eight voices offered of 100 (numbered, unnamed): ranked by a Whisper large-v3-turbo round trip of ten sentences
    each, by toneless pinyin syllable errors, then character errors, then Whisper's confidence. zf_001, upstream's
    sample voice, came last of the female voices, so the default is zf_003.
  - A second Kokoro engine (tts.KokoroZh) with the same GPU, fallback and idle unload as Kokoro; misaki's dictionaries
    load in a thread beside the ONNX session (2.1 s instead of 4.0 s). Language detection weighs a Han, Hangul or
    kana character as three (kana two) letters, and pieces are measured the same way and cut at CJK commas.
  - Turned down: Kokoro v1.0's eight Chinese voices (an earlier IPA front-end; v1.1-zh was trained for Mandarin with
    100 speakers), Piper's Chinese voice (non-commercial data), GPU-only models such as CosyVoice3 (about 5 GB).
- **Done 2026-11-08 (PR #62): read aloud in more languages with Piper voices, marked.** Asked by the owner: installation options for
  the best models for key languages Kokoro does not cover. Research (licences of weights and training data, checked
  at the source) found no clean CPU model for Cantonese, Korean or Indonesian, Kokoro-based options for Mandarin,
  Japanese, Thai and Arabic that each need their own text front-end, and Piper voices for German, Russian,
  Vietnamese and more Italian, Spanish, Portuguese and French voices, nearly all fine-tuned from a base trained on
  research-only data. The owner chose to offer those Piper voices with that note, to leave GPU-only models (CosyVoice3,
  VoxCPM2, about 5 GB) for later, and to keep Windows' voices as the fallback.
  - Run on the onnxruntime and espeak-ng read aloud already has (piper-phonemize's id scheme written out), not
    piper-tts (GPL-3.0 since 1.3) or sherpa-onnx (2.0 dropped espeak-ng): no new package under Smart App Control.
  - Left out although Piper: Arabic (ar_JO-kareem) and Indonesian (id_ID-news_tts), whose own recordings carry no
    clear licence, and voices trained on non-commercial data.
  - Next, each as its own change: Mandarin through Kokoro v1.1-zh and misaki[zh]; Thai, Arabic, Japanese after their
    front-ends are tested here.
- **Done 2026-11-08 (PR #62): the stack keeps no ties to closed-source apps; recordings for Claude Desktop are retired.** Asked by the
  owner on seeing the tray: "this app should not have any dependency with non-open source software like claude".
  - The recordings feature (a Whisper MCP server registered in Claude Desktop's config, 2026-11-05) served only
    Claude Desktop. The installer no longer offers or sets it up, setup no longer re-registers it when the app moves,
    the Services card has no row for it, and `stack.py whisper` keeps only `unregister`. The Features card and the
    installer list it only while an old install is on this PC, with Remove (config entry out after a backup, files
    and unshared Whisper models deleted).
  - Kept on purpose: scripts/whisper_mcp.py, because the Usage tab still reads the records it wrote; the
    Claude Code developer tooling around the repository (profile B, generated .claude/agents, the security audit
    skill), which is not part of the installed app; asking the owner about it is an open item.
  - Rejected: deleting the feature's code at once, which would have left the owner's current install (2.4 GB and the
    config entry) with no way to take it off from the app.
- **Done 2026-11-08 (PR #62): the installer's catalog, install and remove from the tray and the installer, the tray reworked.** Asked
  by the owner: versions, URLs, model lists and defaults as config; install and uninstall features and models from
  the installer or the tray's Features card; services named by module, two action columns, one row per model
  process; a Storage card; Settings in cards. Details: memory/state.md open item 37.
  - `config/installer.yaml` (stacklib/catalog.py) is the one place for what the installer downloads and offers;
    machines/_defaults.yaml keeps settings and hardware classes. Rejected: a section in _defaults.yaml (it mixes
    machine settings with what can be installed).
  - Removal runs in the setup worker (stacklib/uninstall.py), so the installer window and the tray show the same
    progress. It plans and checks every folder before it changes anything, turns the feature off through Settings'
    code, deletes the program folder last, and keeps what the owner made. Rejected: removing from a tray thread (a
    tray restart would cut it off halfway).
- **Done 2026-11-08 (PR #57; its last commits in PR #59): read selected text aloud, an optional part of the voice typing app.** Asked by the owner: the same
  manner, settings and interface as voice typing and refine; buttons pencil, mic, speaker from left to right; a
  separate optional choice in the installer, handled gracefully when missing.
  - Voices: Kokoro-82M (Apache-2.0) as ONNX on the CPU through voice typing's onnxruntime, with espeak-ng phonemes
    through ctypes; Windows' own voices (SAPI and OneCore) through comtypes for instant speech and other languages.
  - Not the multimodal plan's Kokoro-FastAPI service, which needs PyTorch and its own Smart App Control spike; that
    service, for Open WebUI's read-aloud, stays planned (M2).
  - `read_aloud.enabled` off by default; the installer's feature requires voice typing; reading never downloads.
  - Rejected: phonemizer and kokoro-onnx (dependency chain), WinRT speech through ctypes, a PowerShell helper, a low
    level keyboard hook for a Ctrl tap to stop (latency on every key system-wide).
  - Details: [plans/2026-11-08-read-aloud.md](plans/2026-11-08-read-aloud.md).

## 2026-11-07

- **Done 2026-11-08 (PR #61): Open WebUI blocks unsafe sites; the Claude side is reported, not enforced.** Open WebUI is
  the stack's one web reader, so the stack fills both of its filters (page fetches and search results) from
  `policy/web-filter.yaml` and the profile's `web_filter:` section: request catchers and tunnels, data brokers, and the
  daily Phishing Army list. The search filter is capped at 25,000 sites, because Open WebUI compares every result with
  every entry (0.83 s per search at 25,000, 4 s at 124,000). Claude's web search runs on Anthropic's servers, so the
  audit only reports missing WebFetch deny rules and protective DNS (rule 9). Rejected: URLhaus (its hostfile answers
  410 Gone), Hagezi TIF on by default (too large). Source: `memory/state.md` item 38,
  [knowledge/blocked-sites.md](../knowledge/blocked-sites.md).
- **Done 2026-11-08 (PR #60): the installer uses the tray's look.** One theme module (`stacklib/theme.py`) for both
  windows, three named steps, one primary button per page. Source: `memory/state.md` item 37.
- **Done 2026-11-08 (PR #59): read aloud runs on the GPU when there is one, makes pieces ahead in parallel, and
  replays from memory.** onnxruntime-gpu with Ollama's CUDA 13 runtime; DirectML was rejected (it failed on Kokoro's
  ConvTranspose layers). Sentence-sized pieces, the voices' own silence trimmed, then configured pauses. Source:
  `memory/state.md` item 36, [knowledge/text-to-speech.md](../knowledge/text-to-speech.md).
- **Done 2026-11-08 (PR #58): refine no longer puts text on the clipboard by itself.** A **Copy** button on the result
  bubble; `refine.auto_copy` off by default. Why: the owner's clipboard is theirs. Source: `memory/state.md` item 27.
- **Done 2026-11-08 (PR #56, PR #51): voice typing and refine histories are kept for 30 minutes only**
  (`dictation.keep_minutes`, `refine.keep_minutes`), then deleted from disk. Why: the owner asked that what they say
  and rewrite is kept only briefly. Source: `memory/state.md` items 27 and 35.
- **Done 2026-11-08 (PR #55): the models folder follows the Ollama app's own Model location.** The app's setting wins
  over OLLAMA_MODELS, so the stack reads it, offers it first, and asks the running Ollama what it has. Source:
  `memory/state.md` item 34, `memory/lessons.md` 2026-11-08.
- **Done 2026-11-08 (PR #54): the tray's GPU card lists every model on the card**, not only Ollama's (voice typing's
  Whisper and ComfyUI too). Source: `memory/state.md` item 33.
- **Done 2026-11-08 (PR #53): a second refine hotkey opens every style in a menu at the text caret**
  (Ctrl+Alt+Shift+R). Source: PR #53, `memory/state.md` item 27.
- **Done 2026-12-05 (PR #50, brought to `main` in PR #75): a Logseq plugin refines a block from its right-click
  menu**, through voice typing's `/plugin/*` routes with a key of its own (`REFINE_BEARER`), because Logseq's requests
  carry no Origin header. PR #50 was stacked on PR #44 and merged into PR #44's branch on 2026-11-08 after PR #44 itself
  had merged, so its work (`integrations/logseq-refine`, `dictation/pluginapi.py`) stayed on that branch until it was
  found on 2026-12-05 and brought over. On `main` its tray row sits under Voice typing on the Features card, and the
  refine log's `revertable_in_app` keeps plugin entries out of the pencil's Revert. Source: PR #50, PR #75,
  `memory/state.md` item 45.
- **Done 2026-11-08 (PR #49): the stack installs as its own app apart from the source checkout**
  (`%LOCALAPPDATA%\Programs\AgentStack`). Why: every path came from the folder the code ran from, so logs, secrets,
  traces and shortcuts lived in and pointed at the checkout. Data is brought over once; Open WebUI's stored file paths
  are rewritten. Source: `memory/state.md` item 32.
- **Done 2026-11-08 (PR #45): voice typing's cleanup prompt is a setting** (`dictation.cleanup_prompt`; empty means the
  built-in text). The reply format and checks stay in code. Source: `memory/state.md` item 23.
- **Done 2026-11-08 (PR #43): every process the stack starts runs as `PAS-<Name>.exe`.** Why: Task Manager showed a
  row of identical "Python" processes. Under Smart App Control only the file name can change; an icon or description
  would unsign the copy. Source: `memory/state.md` item 29.
- **Done 2026-11-08 (PR #41): Open WebUI's microphone uses voice typing's Whisper** through an OpenAI-compatible
  endpoint with its own key (`DICTATION_BEARER`), not the gateway's master key. Why: one Whisper on the GPU instead of
  two, and Open WebUI's seeded settings would otherwise have sent recordings to OpenAI. Source: `memory/state.md`
  item 26.
- **Done 2026-11-08 (PR #39): the tray's Usage tab counts every model the stack runs**, not only gateway traffic:
  programs that call a model outside the gateway write a usage record, and a coverage test fails on a new uncounted
  path (AGENTS.md rule 11). Source: `memory/state.md` item 25.
- **Done 2026-11-08 (PR #44): refine selected text in any app** with the local model, from a pencil button or
  Ctrl+Alt+R; the reply is checked and pasted only over the same selection. Details and rejected options:
  [plans/2026-11-07-refine-selection.md](plans/2026-11-07-refine-selection.md).
- **Done 2026-12-02 (PR #69): private photo search, for Open WebUI only.** The owner wants to find photos on local drives by words and
  by photo (a cropped copy, and the same object in another scene); videos later. Decisions P1-P6, settled with the
  owner: the owner picks the folders in the tray, and the list stays in the private index folder, not in the machine
  profile (which sits in the stack's folder, where agent sessions work); the private index lives in a folder the owner
  chooses outside every agent folder and outside the stack's folders (the program and models stay under the media
  folder and the Hugging Face cache); bulk indexing takes the GPU only after 10 idle minutes of chat and steps aside
  when chat returns; **only Open WebUI may search, no Claude client at all** (no MCP tool, no CLI search, no key in
  `.env` or Claude's settings; the service also checks that the caller owns Open WebUI's port); the Open WebUI surface
  is a Pipe shown as its own model; chats keep only expiring links, and the details live on a page the service serves.
  Models: SigLIP 2 so400m (words and whole photos) and DINOv2 with registers (tiles), both Apache-2.0; OpenCV SIFT and
  RANSAC prove crops. Rejected: an MCP tool on the orchestrator (cloud Claude Code would see results), a text tool for
  chat models (photo queries would pass through the gateway), DINOv3 (custom licence), the index under the media
  folder (agent sessions may read there), folder paths in `machines/<HOST>.yaml`.
  - Merged with the installer's feature catalog on 2026-11-27: Photo search is an optional feature (installer, tray
    Features card, `stack.py features`) that needs the media folder and Open WebUI; the installer asks for the index
    folder on its folders page; Remove deletes its environment and models and keeps the private index; its service
    runs as PAS-PhotoSearch.exe and records each indexing batch and search for the Usage tab (counts and times only).
    The SigLIP text tower now loads in bfloat16 on the CPU (2.9 GB of RAM after a word search instead of 4.4 GB).
  - Plan: [plans/2026-11-07-photo-search.md](plans/2026-11-07-photo-search.md).
- **Done 2026-11-08 (PR #47): the installer asks which features to install, shows what each takes on this PC, and the tray shows what
  is installed.** Asked by the owner: choose the features, with the required ones fixed; see each one's CPU and GPU
  load while choosing; see in the tray what is installed and linked to the stack; run the installer again for more.
  - One catalog, `stacklib/features.py`, for the installer's first page, the tray's Features card and
    `stack.py features`. Required: the local models and the gateway (with the orchestrator and the tray). Optional:
    Open WebUI, Phoenix, images, voice typing, recordings in Claude Desktop, OpenClaw.
  - The installer adds features and never turns one off. Installed features that are on are ticked and locked;
    Settings in the tray turns them off. A second run cannot remove anything by accident.
  - Status is read from the system every time (tool environments, files under the media folder, the profile's
    switches, Claude Desktop's and OpenClaw's configs), never from a stored list of what the installer chose, which
    would drift after changes by hand.
  - Estimates: the reference PC's measurements (memory/state.md) and the install sizes measured on 2026-11-07, the
    chat model's GPU memory from Ollama when it is loaded, the rest marked as estimates. A fit check adds up the choice
    against this PC's GPU, RAM and processors.
  - First ticks: Open WebUI and OpenClaw on, images on a card with 10 GB or more, Phoenix off under Smart App Control,
    voice typing and recordings off (a global hotkey; a change to Claude Desktop's config).
  - Rejected: uninstalling from the installer (deleting a feature's files is a separate decision); a stored record of
    installed features; benchmarking each feature during setup (minutes of downloads and GPU work before anything is
    chosen).

- **Done 2026-11-08 (PR #37): machine profiles are local, and the repository names no person or computer.** Asked by the owner after
  finding the computer name in the repository: values like that are set during install and never committed, on any
  branch. `machines/<HOST>.yaml` is ignored by git and written by the installer; a linked worktree reads the main
  checkout's profile; docs say "the reference machine", "the owner" and `<owner>`; the generated LiteLLM header drops
  the machine name; `tests/test_personal_info.py` scans files git would publish for this machine's names and git email
  (read at test time, plus a gitignored `.personal-terms`). Rejected: renaming the tracked profile to a neutral name
  (the next machine's `doctor --write-profile` would publish its name again), a per-user config folder outside the
  repository (bigger change; every doc names `machines/<HOST>.yaml`), and a denylist of names inside the repository
  (it would publish them). Not covered: git history and GitHub's pull request pages.
- **Done 2026-11-08 (PR #38): a weekly security and confidentiality audit of the Claude setup (`/claude-security-audit`).** Asked by
  the owner: regularly look for vulnerabilities and for new Claude settings that improve confidentiality and safety,
  and always replace the owner's identity with placeholders where it is written down. The skill reports on settings
  and never changes them: the owner's settings deny Claude edits, and AGENTS.md rule 9 warns against add-ons that
  imply enforcement. It gains an explicit exception for an audit that says plainly what it cannot enforce. The skill
  does replace identity, through a deterministic `scrub` that never puts the values in tool calls. A desktop
  scheduled task runs it weekly from a throwaway worktree and opens a pull request for repository fixes, as
  `skills-sync` does. A standing rule in the owner's `~/.claude/CLAUDE.md`, and AGENTS.md rule 10, cover every other
  session.
  - Sources: OSV for advisories, and the npm registry, the docs (`settings-reference.md`, `env-vars.md`) and the
    changelog for what's new; only package names and versions leave the machine.
  - Rejected:
    - editing settings automatically;
    - a cloud routine, which can't see local configuration;
    - treating the computer name as identity to replace, since machine profiles are named after it (it is reported). Superseded by
      2026-11-07 (the entry above): machine profiles are local, and the repository names no computer.

- **Done 2026-11-08 (PR #31): voice typing in every app, as the stack service `dictation`.** Asked by the owner: Whisper on this machine
  instead of typing into text fields, documents and Logseq, with a button, a hotkey, a stop after quiet, and text as
  you speak or cleaned up after you finish. A Windows desktop app (floating mic button, Ctrl+Alt+D) rather than a
  browser extension, which cannot reach Logseq desktop or Word. faster-whisper large-v3-turbo on the GPU in its own
  environment under `media.root`, using Ollama's CUDA 12 cuBLAS; Silero VAD per 32 ms frame; WinMM for the microphone;
  the cleanup through the private alias `local-small` with JSON output and thinking off. Rejected: whisper.cpp's
  unsigned binaries and PortAudio-based audio packages (Smart App Control), Open WebUI's CPU Whisper as the engine, an
  always-open microphone, Ctrl+Alt+Space (the Claude desktop app's quick entry). D-M4 is unchanged. Plan and
  measurements: [plans/2026-11-07-voice-typing.md](plans/2026-11-07-voice-typing.md).

## 2026-11-01

- **Done 2026-11-02 (PR #22): the installer checks drive speed, sets up the Hugging Face cache and installs OpenClaw.** Asked by the
  owner after `winsat` showed the models drive at 41 MB/s (USB 2.0 link) and 376 MB/s with the plug turned over.
  The speed check uses `winsat` only as administrator (without it, `winsat` prints nothing) and otherwise times an
  uncached 256 MB test file; it warns and suggests a drive but never moves files. `HF_HOME` goes to
  `<models drive>:\huggingface` (the owner chose `D:\huggingface` over `D:\hf`); the token stays on the internal
  drive. OpenClaw installs with npm on the system drive and upgrades Node.js through winget when it is too old;
  onboarding stays a manual step. Rejected: running `winsat` through a UAC prompt from the background worker.
  Manual: [../manuals/choosing-drives.md](../manuals/choosing-drives.md).
- **Done 2026-11-01 (PR #18): multimodal decisions D-M1 to D-M8, settled with the owner in Session 1.** Source: the plan, section 12;
  [plans/2026-11-01-multimodal-stack.md](plans/2026-11-01-multimodal-stack.md).
  - D-M3: **open licences only** (Apache-2.0, MIT and similar; SDXL's CreativeML OpenRAIL++-M allowed). Out: MMAudio,
    HunyuanVideo-Foley, LTX-2.x, FLUX.2 klein 9B. Rejected: personal use of non-commercial or custom-licence weights,
    labelled.
  - D-M1: video audio comes from the chain (Route A) on every machine. The one-time LTX-2 trial is dropped (D-M3), and
    the `media.video_route` setting waits for an open-licence joint model.
  - D-M2: the Foley model is picked by ear in spike S0e, among open-licence candidates only; with none, back to the
    owner.
  - D-M4: Open WebUI talks to Kokoro and Whisper directly; speech through LiteLLM stays optional.
  - D-M5: **web search with DuckDuckGo, no key, as a per-chat toggle, off by default.** This is an exception to private
    first: the search query leaves the machine; the chat and its model call do not. Rejected: off (the proposed
    default); a keyed API (Brave, Tavily).
  - D-M6: agent sessions work only in the drives and folders the owner selects; the machine profile carries them as
    `agent_access.allowed_roots` (empty means ask), and the build refuses media paths outside them (T08).
  - D-M7: GPU sharing by a tray Chat/Media switch, with ComfyUI always on `--lowvram --reserve-vram 1.0`.
  - D-M8: four new departments (`writer`, `scientist`, `architect`, `art-critic`). An attached image goes to the
    classifier, limited to the vision departments, with `art-critic` as fallback. Rejected: every image to
    `art-critic`.
- **Pending: multimodal features follow one plan,** [plans/2026-11-01-multimodal-stack.md](plans/2026-11-01-multimodal-stack.md):
  vision on the existing `qwen3.5:9b`, speech (Whisper in Open WebUI, Kokoro on the CPU), ComfyUI for images, style
  transfer, video and music, and an "Auto" pipe function in Open WebUI that picks a department per chat. Why: the
  owner wants one private stack for writing, coding, science, art critique, images, video, music and speech. Open:
  D-M1 to D-M8 in the plan (settled above). Source: [handoff](../HANDOFF-2026-11-01-multimodal.md). Done 2026-11-01
  (PR #16).
- **Pending: generated videos carry audio.** Default route: a composed ComfyUI pipeline (Wan 2.2 TI2V-5B, then a
  video-to-audio Foley model, optional Kokoro narration and ACE-Step music, mixed and muxed with ffmpeg). Why: the
  owner requires audio on videos; one-model audio-video (LTX-2.x) does not fit 12 GB without heavy offload. Rejected
  for now: LTX-2.x as the default (to be tried once in spike S0f). Source: the plan, section 6. Done 2026-11-01
  (PR #16); the S0f trial superseded by D-M3 above.
- **Pending: the video route follows the GPU.** Chain under 24 GB of VRAM; joint model (LTX-2.5) for clips of about
  5 s with speech at 24 GB; joint by default from 32 GB, with music mixed in by ffmpeg; chain on unified-memory
  machines. Carried as `media.video_route: chain | joint | auto`. Why: LTX-2.5 int8 needs 22.7 GiB for a 5 s clip,
  and unified memory is bandwidth-limited for diffusion. Source: the plan, section 6;
  [video-with-audio.md](../knowledge/video-with-audio.md). Superseded by 2026-11-01 D-M3 (open licences only): the
  joint model has a custom licence, so every machine uses the chain.
- **Pending: experts are departments on one shared model, not separate models.** Why: a cold load of the 9B took
  130-161 s here, so a model per subject would mean minutes of waiting at each switch. Rejected: LiteLLM's semantic
  router (deprecated); a model per subject. Source: the plan, section 8. Done 2026-11-01 (PR #16).

- **UX reviews use a researched rule catalog packaged as a skill (`/ux-rules`).** 122 rules in 14 categories plus 15
  contested or debunked ones; each rule carries an evidence grade, limits, how to detect it, how to build it and how
  to measure it. The skill refuses to A/B-test deceptive patterns. Why: the owner asked for proven UX rules, organised
  by category, and a way to check a UI against them. Source: PR #13,
  [.claude/skills/ux-rules/references/](../../.claude/skills/ux-rules/references/README.md).
- **Pending: `ux-rules` belongs in the `skills/` library** (convention of 2026-10-31). The commit that moves it
  (`a8400c9`) is on the PR branch but landed after PR #13 merged, so on `main` the skill is still in `.claude/skills/`.
  Source: PR #13 reviewer notes.
- **Run fewer research subagents, or stagger them.** Why: ten parallel agents shared one WebSearch budget, ran it out
  and hit the plan's session limit. Source: `memory/lessons.md`, `7773047`.

## 2026-10-31

- **The owner's own skills are versioned in `skills/`, copied by `stack.py skills-sync`.** One way: a skill deleted
  at its source is reported `orphaned` and removed only in a reviewed commit. Files compare by sha256 with line
  endings ignored. Why: keep skills versioned and reusable by the stack's other clients. Source:
  PR #11, [skills/README.md](../../skills/README.md).
- **Never sync Anthropic's skills, `license: Proprietary` skills, or names under `exclude`.** `job-search-agent` is
  excluded because it holds personal data and the repository is public. Source: PR #11, `skills/sync.yaml`.
- **A weekly Claude desktop scheduled task runs the sync in a throwaway worktree, scans for personal data, runs the
  tests and opens a pull request; it never merges.** Why: human-gated changes, same as the retro loop. Source: PR #11,
  [skills/sync-task-prompt.md](../../skills/sync-task-prompt.md).

## 2026-10-29

- **Proposed: the hard block on AI agents reading personal files is a separate standard Windows account** (`ai-agent`,
  group `AI-Agents`) with NTFS deny entries on personal folders, not any agent's own settings. Why: deny rules,
  hooks and app sandboxes are advisory or off by default on native Windows (`python -c` reads a denied file).
  Rejected: app deny rules as the boundary; WSL2 with the Claude Code sandbox (RAM); a Hyper-V VM per agent (2-4 GB
  RAM, no GPU) except for untrusted one-off runs. Open: D1-D4. The 2026-10-30 checks found D: is exFAT with no
  permissions, so personal data there must move or the drive be reformatted first. Source:
  PR #12, [AGENT-FILE-ISOLATION.md](../plans/AGENT-FILE-ISOLATION.md).

## 2026-10-28

- **PR #8 merged:** the private-only gateway build, the per-process view and the hidden-console service start below
  are on `main` since 2026-10-28. The build also checks Claude Code profile B aliases, and profile B sets
  `CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1` and denies WebFetch and WebSearch. Source: PR #8.
- **`stack.py down` leaves Task Scheduler-supervised services to `stack.py tasks stop`.** Source: PR #8 (merge
  conflict resolution); the reason is not recorded there (the 2026-10-26 entry says `tasks stop` disables the task so
  the watchdog does not revive it).

## 2026-10-27

- **Tray window has Overview, Usage and Settings tabs.** Settings writes only the changed keys of
  `machines/<HOST>.yaml` (comments kept), rebuilds, and restarts only what the change affects. Why: the owner wanted
  to change settings and see usage per model without editing YAML or reading traces. Source: PR #9,
  [plan](plans/2026-10-26-tray-status-window.md).
- **Cloud tiers are read-only in the tray.** Turning them on stays a `.env` decision. Why: private first. Rejected:
  a cloud toggle in Settings. Source: PR #9.
- **Apply restarts only a LiteLLM the stack started itself, and asks before restarting Ollama.** If LiteLLM runs
  under a scheduled task or was started elsewhere, the tray says so instead. Rejected: restarting any process on the
  port. Source: PR #9.

## 2026-10-26

- **Private first.** Every request runs on private models (owned hardware or confidential VMs). External model APIs
  are off at install and become an explicit, consented, gated user choice. Why: the provider must not be able to
  read the data. Rejected: automatic Claude escalation by token count or keyword; `cloud.enabled: auto`. Source:
  `be3d566`, [SHARED-COMPONENTS.md section 0](../plans/SHARED-COMPONENTS.md). Supersedes the cloud-tier entries of 2026-10-24.
- **Pending (PR #8; done 2026-10-28): the gateway build is private only.** Routers, fallbacks and defaults name private deployments
  only; the build fails on an external target and refuses `external.enabled: true` until the privacy gate exists.
  Why: enforce private first in generated config, not only in docs. Rejected: `cloud.enabled: auto` (PR #2).
  Source: PR #8, SHARED-COMPONENTS S6.
- **No privacy add-ons for clients outside the boundary** (Claude Code on a subscription, Claude Desktop). A client
  counts as protected only when its sole model endpoint is the gated gateway. Why: such add-ons can only advise but
  suggest enforcement. Source: AGENTS.md rule 9, `memory/lessons.md`.
- **Archive the Google Cloud draft** (Vertex AI, Secret Manager, managed Cloud Run defaults) and replace it with Plan A
  on confidential VMs. Why: its defaults contradicted private first. Source:
  [archive/GCP-DESIGN-DRAFT-2026-10-26.md](../archive/GCP-DESIGN-DRAFT-2026-10-26.md).
- **Build the privacy plans on existing open-source tools** (Presidio, detect-secrets, deface, ExifTool/mat2, LiteLLM
  access groups and request log, winget configure, Authentik/Keycloak, Trustee) and write only glue. Rejected: custom
  detectors, a custom invite service. Source: `6ea3a6c`.
- **The plans remove the orchestrator MCP server, `record_lesson`, Phoenix, prompt-text JSONL traces and automatic
  cloud tiers**; the LiteLLM request log and admin UI replace them. Why: no stored prompt text; departments become
  gateway aliases and Open WebUI models. Still in the tree today. Source: SHARED-COMPONENTS section 5.
- **Identity: Authentik on Plan A, Keycloak on Plan B.** Why: both give TOTP, passkeys, OIDC and invitations; Keycloak
  measured at about 0.5 GB on the reference machine. Rejected: Authentik on Windows; a custom invite service. Source:
  SHARED-COMPONENTS S7, [PLAN-B](../plans/PLAN-B-LOCAL-LED.md) B-S0.
- **The privacy gate uses small spaCy models and embedding exemplars for topics.** Why: `en_core_web_lg` alone is
  978 MB (target 900 MB); zero-shot topic models take 0.5-3 s per text (target 50 ms). Source: SHARED-COMPONENTS V4, G7.
- **NudeNet dropped** for deface/CenterFace (MIT), an RT-DETR person detector (Apache-2.0), Tesseract and Presidio.
  Why: NudeNet's weights are AGPL-3.0. Source: SHARED-COMPONENTS V5.
- **Windows metadata stripping uses ExifTool plus qpdf**; mat2 only where it runs. Why: mat2 does not run natively on
  Windows, and WSL reserves RAM the MoE needs. Source: SHARED-COMPONENTS V11.
- **LiteLLM per-user checks use `custom_auth` with `enable_post_custom_auth_checks: true`.** Why: `user_header_name`
  fails open without Postgres. Source: SHARED-COMPONENTS V2, `memory/lessons.md`.
- **Privacy refusals raise a non-retryable 4xx.** Why: a plain exception becomes HTTP 500, which the router retries
  and may answer from a fallback. Source: SHARED-COMPONENTS V1.
- **Consent is keyed on the Open WebUI chat id**, with a 30-minute per-user fallback. Why: Open WebUI sends the chat id
  only when its header flag is on. Source: SHARED-COMPONENTS V3.
- **Plan defaults:** external models off (G3); a sensitive verdict can never be overridden (G6); generalise/redact
  off (G4). Source: SHARED-COMPONENTS section 6.
- **Plan A keys and TLS stay outside Google:** Trustee on the reference machine as key broker (manual unlock when offline), TLS
  ends inside the VM, no Secret Manager for app secrets. Host order: confidential CPU model server, then the reference machine,
  then an encrypted queue. Rejected: Google load balancer; a confidential GPU server by default (about $10+/h).
  Source: [PLAN-A](../plans/PLAN-A-CLOUD-LED.md) section 8.
- **Plan B ships owner mode first; edge mode later uses a TCP relay that terminates nothing.** Source: PLAN-B B-D1.
- **Native services are the default runtime; Harbor is optional and not installed.** A first draft made Harbor the
  installer and was reverted. Source: `00295bc`, `59e2d4b`, PLAN-B B-D5.
- **Edge mode is supervised by Task Scheduler (systemd on Linux); the pid-file manager stays for owner mode.** Why:
  edge services must run before sign-in. Source: `08d77d7`, PLAN-B B2b.
- **One scheduled task per service, with a 2-minute repeating watchdog trigger (IgnoreNew); `tasks stop` disables the
  task.** Why: Task Scheduler's restart on failure did not restart a killed supervisor within 2.5 minutes. Default
  trigger is `startup` (S4U, elevated); `logon` registers without elevation. Source:
  PR #7, SHARED-COMPONENTS V10.
- **The supervisor joins a kill-on-close job object before it starts the service.** Why: the service tree dies with
  it and there is no spawn-to-assign race. Source: `459904b`, `memory/lessons.md`.
- **Windows dependencies come from a generated winget configuration file**, not from `stack.py setup`. Why:
  unattended, reviewable install. Source: PR #7, SHARED-COMPONENTS V9.
- **Pending (PR #8; done 2026-10-28): per-process CPU, RAM and GPU in the tray** (issue #4, part 2). Source: `28262a1`.

## 2026-10-25

- **A windowless tray app launched through Explorer owns the services; start at login is a Startup-folder shortcut.**
  Why: services must outlive any terminal or agent session. Rejected: starting services from an agent shell with
  `CREATE_BREAKAWAY_FROM_JOB` (tried the same day, unreliable). Source: PR #3,
  [plan](plans/2026-10-25-tray-app.md).
- **Pending (PR #8; done 2026-10-28): services run in a hidden console (`CREATE_NO_WINDOW`).** Why: closing a visible console killed a
  server. Source: `d259e76`.
- **Start uv tools through their environment's `python.exe`**, not the `~/.local/bin` launchers; a blocked service
  warns and the batch continues. Why: Smart App Control blocks each unsigned launcher. Source: `memory/lessons.md`.
- **Identify a service by pid plus process start time.** Why: Windows reuses pids and many `uv.exe` run at once.
  Source: `memory/lessons.md`.
- **The reference machine's primary is `qwen3.5:9b` at 32k**; the 35B MoE stays the class default. Why: about 52 tok/s with
  about 17 GB RAM free, against about 25 tok/s with about 1 GB free. Source: `memory/state.md` benchmarks.
- **The MoE class sends `use_mmap: true` and Ollama gets a 15-minute load timeout.** Why: Ollama disables mmap on
  Windows+CUDA and the load timed out. Source: [ORCHESTRATOR-DESIGN.md](../ORCHESTRATOR-DESIGN.md) section 6.
- **Tiers that share an Ollama model use the same `num_ctx` and load options.** Why: otherwise Ollama reloads on every
  tier switch. Source: `memory/lessons.md`.
- **LiteLLM 1.106.3 (pinned) is the gateway, one complexity router per department; the custom router is removed.**
  Why: a hand-rolled proxy broke tool-using clients. Rejected: custom FastAPI router, Modelfiles, Docker stack.
  Source: PR #2, ORCHESTRATOR-DESIGN section 2.
- **Departments are defined once in `agents/*.yaml` and generated into every tool.** Why: duplicated prompts drifted.
  Source: PR #2.
- **Machine profiles in `machines/`** (hardware class plus host overrides; `doctor --write-profile` adds a host).
  Source: ORCHESTRATOR-DESIGN section 4.
- **Self-development is human-gated**: retro proposes, an eval gate must not regress, the owner merges. Rejected:
  nightly auto-merge; long autonomous sessions. Source: ORCHESTRATOR-DESIGN sections 9-10.

## 2026-10-24

- **Native services, no Docker or WSL2.** Source: [ADR](../decisions/2026-10-24-native-services-no-docker.md).
- **Ollama is the only local inference engine.** Source: [ADR](../decisions/2026-10-24-ollama-only-inference.md).
- **Reuse existing agent harnesses** (Claude Code, OpenCode, Open WebUI) instead of building one; the 2025 design is
  archived. Source: ORCHESTRATOR-DESIGN sections 1 and 3, [archive/DESIGN-2025.md](../archive/DESIGN-2025.md).
- **Claude Code stays on the subscription (profile A); profile B points it at the gateway for owner use.** Source:
  ORCHESTRATOR-DESIGN section 8.
- **Heuristic complexity classifier (no model call); the adaptive router waits for Postgres.** Source:
  ORCHESTRATOR-DESIGN section 7.
- **Cloud tiers resolve to `local-primary` when no API key is set; Fable is never auto-routed.** Superseded by
  2026-10-26 (private first). Source: ORCHESTRATOR-DESIGN section 5.
- **Gateway and orchestrator bind to 127.0.0.1 with bearer tokens from `.env`**; security and code-review agents
  cannot edit. Source: ORCHESTRATOR-DESIGN section 11.
- **Name the orchestrator secret `ORCHESTRATOR_BEARER`.** Why: Claude Code blanks `*_TOKEN` and `*_API_KEY` in
  `.mcp.json`. Source: `memory/lessons.md`.
- **Never send `temperature`, `top_p` or `top_k` to Claude models.** Why: HTTP 400 since 2026-10-21. Source: AGENTS.md rule 3.
- **Short stable AGENTS.md; mutable state in `memory/state.md`, append-only lessons in `memory/lessons.md`.** Source:
  ORCHESTRATOR-DESIGN sections 3 and 8.
- **Run `stack.py doctor` before trusting a handoff.** Why: the 2026-10-24 handoff claimed Ollama, Docker and Open
  WebUI were installed; none were. Source: `memory/lessons.md`.

## Earlier

- 2026-06-07: local-first router with cloud escalation by token count and keyword, in Docker Compose
  (PR #1). Superseded by 2026-10-25 (LiteLLM gateway).
- 2026-05-02: the "Deep-Architect" design, with a message bus and an Ollama adapter. Superseded by 2026-10-24
  (archived in [archive/DESIGN-2025.md](../archive/DESIGN-2025.md)).
