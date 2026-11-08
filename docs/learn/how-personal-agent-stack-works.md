# How personal-agent-stack works

Checked against the code on 2026-12-05 (commit 2c1198b).

This page teaches a developer or product owner who is new to the codebase how the whole stack fits together: the
parts and how they talk, one chat message followed from the click to the model and back, where each kind of data is
kept, and where to start reading. An illustrated version of the same page is
[how-personal-agent-stack-works.html](how-personal-agent-stack-works.html); open it in a browser from a clone.

## What personal-agent-stack does

personal-agent-stack is a private AI workstation for one person on one Windows PC with an NVIDIA graphics card. The
owner chats with local models in a browser, writes code with AI agents, types by voice into any app, has selected
text rewritten or read aloud, makes images and searches their own photos, and every one of those requests is
processed on the PC itself. Nothing is sent to an outside model service: outside models are switched off in the
build and can only come back as an explicit, gated choice.

The stack does not write its own AI harness. It puts existing open-source programs together (Ollama runs the models,
LiteLLM is the one address every client calls, Open WebUI is the chat page) and adds the glue: an installer that
checks the PC and installs what fits, a tray window that runs and watches every service, a voice typing app, a photo
search service, and a build step that turns one definition of six "department" agents into the files each tool
needs.

## The big picture

Think of the stack as a small office. **Ollama** is the specialist who does the actual thinking; it runs the models
on the graphics card (GPU). The **gateway** (LiteLLM) is the front desk: every request comes to it, it decides which
model gets the work, refuses anything that would leave the building, writes a log line, and hands the answer back.
**Open WebUI** is the meeting room where the owner chats. The **tray app** is the building manager: it starts the
services, checks every few seconds that each is up, and shows usage and settings. The **voice typing app** is a
helper at the owner's desk that listens, types and reads aloud in whatever app is in front. The analogy stops at
security: the "building" has no locked doors between rooms, because every program on the PC can reach every local
port; each service checks a key instead.

The main parts:

| Part | What it is for | Where it runs | Entry point |
|---|---|---|---|
| Local models | Runs the chat, embedding and autocomplete models on the GPU | The Ollama app, port 11434 | installed by `scripts/stacklib/install.py` |
| Gateway | One OpenAI- and Anthropic-compatible address for every model; private-only routing, model label, traces | `PAS-LiteLLM.exe`, port 4000 | generated `infrastructure/litellm/config.yaml`, hooks in `infrastructure/litellm/` |
| Chat in the browser | The owner's chat page, with the department models, images, microphone and photo search | `PAS-OpenWebUI.exe`, port 3000 | started by `services.commands()` in `scripts/stacklib/services.py` |
| Agent tools | An MCP server that hands a task to a department and returns a job handle | `PAS-Orchestrator.exe`, port 8765 | `orchestrator/server.py` |
| Tray app | Starts, stops and watches the services; Overview, Usage, Settings, Resources and Photos tabs | `PAS-Tray.exe`, no port | `scripts/tray.py`, `main()` |
| Installer | Checks the PC, asks which features to install, runs setup in a background worker | `PAS-Installer.exe` | `scripts/installer.py`; worker `stacklib/install.py` `run_worker` |
| Voice typing | Dictation, refine selected text and read aloud in any app; Whisper for Open WebUI's microphone | `PAS-VoiceTyping.exe`, port 8790 | `python -m stacklib.dictation run` (`scripts/stacklib/dictation/app.py`) |
| Photo search | Finds the owner's photos by words or by a photo, for Open WebUI only | `PAS-PhotoSearch.exe`, port 8190 | `python -m photosearch serve` (`photosearch/service.py`) |

Optional parts: ComfyUI for images (port 8188), Phoenix for traces (port 6006, blocked by Smart App Control on the
reference machine), and Kokoro-FastAPI (port 8880, not built yet). Every service listens on 127.0.0.1 only.

```mermaid
flowchart LR
  Owner([Owner]) --> WebUI[Open WebUI :3000]
  Owner --> Voice[Voice typing :8790]
  Claude[Claude Code] -- "own key" --> Gateway
  WebUI -- "chat, embeddings" --> Gateway[Gateway LiteLLM :4000]
  WebUI -- "tools (MCP)" --> Orch[Agent tools :8765]
  WebUI -- "microphone" --> Voice
  WebUI -- "photo search" --> Photos[Photo search :8190]
  WebUI -- "images" --> Comfy[ComfyUI :8188]
  Voice -- "clean-up, refine" --> Gateway
  Orch -- "department task" --> Gateway
  Gateway -- "model calls" --> Ollama[Ollama :11434]
  Tray[Tray app] -. "start, stop, health" .-> Gateway & WebUI & Orch & Voice & Photos
```
*Every text model call goes through the gateway; only images, speech and photo search have services of their own.*

The tray owns the services because a service started from a terminal or an agent session dies when that session
ends. The tray is launched through Explorer at sign-in, so it and its children belong to no session
([windows-service-hosting.md](../knowledge/windows-service-hosting.md)).

## Key technologies and how they connect

The product is built on Python programs managed by uv, three large open-source services (Ollama, LiteLLM, Open
WebUI), model runtimes for speech and pictures, and Tk for its own windows. Each is explained below in a few
sentences: what it is, what the stack uses it for, where it is wired in, and the trap a newcomer usually falls into.

### Ollama

Ollama is a program that downloads open models and runs them on the GPU, with an HTTP interface on port 11434. The
stack uses it for every chat, embedding and autocomplete model; `machines/_defaults.yaml` picks which models by the
PC's GPU memory and RAM (a "hardware class"), and `scripts/stacklib/ollama.py` talks to it. The idea to grasp first
is that a model must fit in GPU memory together with its context (the KV cache), so model and context size are
chosen together. Traps: the Ollama app's own **Model location** setting wins over the `OLLAMA_MODELS` variable, and
Ollama keeps the `keep_alive` of the last request, so gateway aliases that share a model must send the same options.
[Ollama](https://ollama.com/download)

### LiteLLM (the gateway)

LiteLLM is a proxy that speaks both the OpenAI and the Anthropic request formats and forwards each request to a
configured model. The stack pins `litellm[proxy]` 1.106.3 as a separate uv tool. Its config,
`infrastructure/litellm/config.yaml`, is generated by `scripts/stacklib/litellm_build.py`; the hooks in
`infrastructure/litellm/custom_callbacks.py` (model label, traces) and `custom_auth.py` (Claude's key and switch) are
hand-written. First idea: clients call **aliases** (`docs`, `local-primary`), never real model names, and each
department alias is a complexity router. Traps: a hook that raises a plain exception becomes a retried HTTP 500,
`custom_auth` turns off LiteLLM's common checks unless `custom_auth_run_common_checks` is set, and the admin page
(`/ui`) needs Postgres, which the stack does not run.
[LiteLLM proxy docs](https://docs.litellm.ai/docs/proxy/auto_routing)

### Open WebUI

Open WebUI is a chat page for models, run as a uv tool on port 3000. The stack uses it as the owner's main surface:
the department models, the microphone (sent to voice typing), the image button (sent to ComfyUI), the agent tools
(MCP) and photo search (a hand-written Pipe in `config/openwebui/functions/photo_search.py`). Its environment is set
in `services.commands()`. First idea: Open WebUI copies environment variables into its own settings table only the
first time; after that it reads the table on every request, so the stack writes rows into `webui.db` (after a
backup) to change an existing install. Trap: in its site filters an entry without `!` turns the list into an
allow-list. [Open WebUI docs](https://docs.openwebui.com/features/plugin/functions/pipe)

### FastMCP and the Model Context Protocol

MCP (Model Context Protocol) is a standard way for an AI client to call tools on a separate server. The orchestrator
uses `fastmcp` 4.1.3 to offer five tools over streamable HTTP at `http://127.0.0.1:8765/mcp` (`orchestrator/server.py`);
Claude Code finds it through `.mcp.json`, OpenCode through `opencode.json`, Open WebUI through its tool-server
setting. First idea: `delegate` returns a job handle at once and the client polls `get_job`, because a local model
can take minutes. Trap: Claude Code blanks environment variables named like `*_TOKEN` or `*_API_KEY` in `.mcp.json`,
hence the names `ORCHESTRATOR_BEARER` and `ORCHESTRATOR_CLAUDE_BEARER`.

### uv

uv is a fast Python package and environment manager. It builds the project environment (`pyproject.toml`), installs
LiteLLM, Open WebUI and Phoenix as isolated tools (their dependency pins conflict), builds the separate environments
for voice typing, ComfyUI and photo search, and runs every command (`uv run scripts/stack.py ...`). Trap: Smart App
Control judges each launcher `.exe` by reputation, so the stack starts tools through their environment's
`python.exe`, builds the project venv on a signed python.org Python (`python-preference = "system"`), and runs tests
with `python -m pytest`. [uv docs](https://docs.astral.sh/uv/)

### Tkinter, ttk and pystray

Tkinter is Python's built-in binding to the Tk toolkit; ttk is its themed widget set. The tray window, the installer
and voice typing's floating buttons are Tk windows; `scripts/stacklib/theme.py` styles them, and pystray (with
Pillow for the icon) puts the icon in the notification area. First idea: only the thread that created the widgets may
touch them; other threads post work to a queue the Tk thread drains. Traps: Tk's own clipboard calls crash Python
3.14.7 on Windows, and ttk image elements with soft edges draw very slowly on Tk 9.0.4. See
[tk-desktop-ui.md](../knowledge/tk-desktop-ui.md).

### faster-whisper and CTranslate2

faster-whisper runs OpenAI's Whisper speech-to-text models on CTranslate2, a fast inference engine. Voice typing uses
it (`faster-whisper` 1.2.1, model `large-v3-turbo`) in its own environment (`scripts/stacklib/dictation/stt.py`,
`engine.py`), and the same engine answers Open WebUI's microphone. Parakeet (through onnx-asr) and Canary-Qwen
(through transcribe.cpp) are offered beside it. Traps: on Windows it needs `cublas64_12.dll`, which the stack borrows
from Ollama's own folder, and it checks huggingface.co on every load unless told to use local files first.

### ONNX Runtime, Kokoro and espeak-ng

ONNX Runtime runs models saved in the ONNX format on the CPU or, with `onnxruntime-gpu`, on an NVIDIA GPU. Read
aloud uses it for Kokoro-82M, a small text-to-speech model, and for Piper voices; espeak-ng (loaded as a DLL) turns
text into the phonemes Kokoro reads (`dictation/tts.py`, `speak.py`, `espeak.py`). Traps: `onnxruntime-gpu` does not
count as `onnxruntime`, so installing faster-whisper puts the CPU build back and CUDA silently disappears; and
espeak-ng drops punctuation, which must be put back. See [text-to-speech.md](../knowledge/text-to-speech.md).

### ComfyUI and PyTorch

ComfyUI runs image, video and audio models as workflows of nodes, with an HTTP interface on port 8188; PyTorch is
the library underneath. The installer clones it into the media folder with CUDA wheels of PyTorch, and Open WebUI
calls it directly with the workflow `config/comfyui/workflows/z_image_turbo.json` (`scripts/stacklib/media.py`).
Traps: it must not be started with Python's `-P` flag (it imports its own folder), and it keeps finished jobs only in
memory, so the tray reads its `/history` to count them.

### SigLIP 2, DINOv2 and OpenCV (photo search)

Photo search turns each photo into vectors with two models from Hugging Face's `transformers`: SigLIP 2 for "what is
in it" (and for words) and DINOv2 for "the same object", on tiles of the photo; OpenCV's SIFT and RANSAC then check
an exact crop. It runs in its own environment (`photosearch/requirements.txt`). Trap: SigLIP's text half takes
2.6 GB of RAM in float32; the service keeps it in bfloat16. See [photo-search.md](../knowledge/photo-search.md).

### PyYAML, psutil and httpx

Three small libraries carry a lot: PyYAML reads every profile, agent and catalog file (and `stacklib/yamledit.py`
patches profiles line by line so comments survive); psutil lists processes and their memory for the tray and lets
photo search check which process is calling; httpx makes the HTTP calls between the stack's own parts.

### Data systems and how they connect

Data is kept in plain files and two kinds of database. Secrets are in `.env`; settings in the machine profile
(YAML); runtime state in `.run/` (pid files, logs, installer state, the Claude switch file); usage in append-only
JSON Lines files under `traces/`. SQLite files hold Open WebUI's chats (`webui.db`), the orchestrator's jobs
(`orchestrator/data/jobs.sqlite`) and photo search's catalog. Model weights live in Ollama's store and the Hugging
Face cache. PostgreSQL is installed by the winget configuration but nothing uses it yet. The section
[Where data lives](#where-data-lives) says who reads and writes each.

```mermaid
flowchart LR
  WebUI[Open WebUI] -- "HTTP, OpenAI chat JSON" --> Gateway[LiteLLM]
  WebUI -- "MCP streamable HTTP, JSON-RPC" --> Orch[Orchestrator]
  WebUI -- "HTTP multipart, audio file" --> Voice[Voice typing]
  WebUI -- "HTTP, workflow JSON" --> Comfy[ComfyUI]
  WebUI -- "HTTP, search JSON" --> Photos[Photo search]
  WebUI --- DB[(webui.db, SQLite)]
  Claude[Claude Code] -- "HTTP, Anthropic messages JSON" --> Gateway
  Orch -- "HTTP, OpenAI chat JSON" --> Gateway
  Voice -- "HTTP, OpenAI chat JSON" --> Gateway
  Gateway -- "HTTP, Ollama chat JSON" --> Ollama
  Gateway -- "append, JSON Lines" --> Traces[(traces/)]
  Gateway -. "OTLP over HTTP" .-> Phoenix
  Tray -- "read, JSON Lines" --> Traces
```
*Every arrow is a local HTTP call or a local file; nothing on this map leaves the PC.*

## Follow one everyday action

The action the owner does most is sending a chat message to a department model, say `docs`, in Open WebUI. The
numbers match the drawing.

1. **The owner picks the model and sends.** Open WebUI lists `docs` because the build generated
   `config/openwebui/docs.json` (`agents_build.build_openwebui_model`): the system prompt, native tool calling and
   the agent tools switched on.
2. **Open WebUI calls the gateway.** It POSTs an OpenAI chat request to `http://127.0.0.1:4000/v1/chat/completions`
   with the gateway's master key. Its own Ollama connection is switched off (`services.py`, `openwebui_*`
   environment), so it cannot reach a model past the gateway.
3. **The gateway checks the key.** `custom_auth.user_api_key_auth` (`infrastructure/litellm/custom_auth.py`) handles
   only Claude's own key; for any other key it returns nothing and LiteLLM's master-key check decides.
4. **The router picks a tier.** The alias `docs` is a complexity router (`litellm_build.py`): a quick heuristic, not
   a model call, sorts the request into a tier that maps to `local-small` or `local-primary`. Every deployment it can
   pick is labelled `data_class: private`; the build refused to write the config otherwise (`check_private`). There
   is no per-request content check yet: the privacy gate is planned, not built.
5. **Ollama runs the model.** LiteLLM calls `http://127.0.0.1:11434` with the model and its `num_ctx`; Ollama answers.
6. **The gateway labels the reply.** `custom_callbacks.py` appends `**Used:** qwen3.5:9b (Local) via docs` and the
   route, unless the request asked for JSON or ended in a tool call.
7. **The gateway writes a trace line.** One JSON line per request in `traces/litellm/<date>.jsonl`: alias, served
   model, tokens, timings, data class, client. No prompt text.
8. **The answer streams back** to Open WebUI, which stores the chat in its own database, `webui.db`.
9. **The tray counts it.** On its next poll the tray's Usage tab reads the trace line (`stacklib/usage.py`) and adds
   it to the row for `qwen3.5:9b`, client Open WebUI.

```mermaid
sequenceDiagram
  participant O as Owner
  participant W as Open WebUI
  participant G as Gateway
  participant L as Ollama
  participant T as Tray
  O->>W: 1. pick "docs", send
  W->>G: 2. POST /v1/chat/completions
  G->>G: 3. key check, 4. route to private tier
  G->>L: 5. model call
  L-->>G: answer
  G->>G: 6. add "Used:" label, 7. write trace line
  G-->>W: 8. stream reply, saved in webui.db
  T->>T: 9. read traces, update Usage tab
```
*The privacy rule is enforced when the config is built: the router can only reach private deployments.*

**A second path: voice typing.** The owner presses Ctrl+Alt+D in any app. Voice typing records the microphone,
cuts it into phrases where the speaker pauses, and transcribes each phrase with Whisper on the GPU
(`dictation/app.py`, `engine.py`). It then sends the raw text to the gateway's `local-small` alias with JSON mode
and thinking off, so the model only tidies punctuation and fillers (`dictation/cleanup.py`). If the gateway fails
or the reply looks wrong, the transcript is typed as heard. The text is pasted into the window that was in front
when the owner started; if they switched windows, it goes to the clipboard instead. Whisper's work is counted in
`traces/usage/voice-typing/`, the clean-up by the gateway's own trace.

## Where data lives

Data sits in three places: the installed app's folder, the folders the owner chose for models and media, and
Open WebUI's database. The source checkout only holds code once the app is installed.

| Store | What it holds | Where | Who writes it, who reads it |
|---|---|---|---|
| `.env` | Every secret: gateway master key, orchestrator bearer, Claude's own keys, voice typing's key, Open WebUI's secret | app folder, git-ignored | installer writes; services read at start |
| `machines/<HOST>.yaml` | The machine profile: models, contexts, ports, folders, features, settings | app folder, git-ignored | installer, tray Settings and **Start with the tray** write; every part reads through `profile.resolve_profile` |
| `.run/pids`, `.run/logs` | Each service's pid (with its start time) and log | app folder | tray writes; tray and `stack.py status` read |
| `.run/install/` | Installer state, plan and log | app folder | setup worker writes; installer window reads |
| `.run/open-webui/webui.db` | Chats, users, Open WebUI settings, uploads' paths | app folder | Open WebUI; the tray reads it read-only; `media provision` writes rows after a backup |
| `.run/claude-access.json` | Claude's on/off switch | app folder | tray writes; gateway and orchestrator re-read it on change |
| `.run/dictation/` | Voice typing and refine history, kept 30 minutes | app folder | voice typing |
| `traces/litellm/`, `traces/usage/` | One JSON line per model call; no prompt text | app folder | gateway and other model callers append; tray Usage tab reads |
| `orchestrator/data/jobs.sqlite` | Agent tool jobs | app folder | orchestrator |
| Ollama models | Model weights | the folder in the Ollama app's own Model location (wins over `OLLAMA_MODELS`) | Ollama |
| Hugging Face cache | Whisper, Kokoro, photo search and other downloaded models | `HF_HOME`, beside the models | installer downloads; services read |
| Media folder | ComfyUI, voice typing's and photo search's environments, outputs | `media.root` | installer; services |
| Photo index | Thumbnails, vectors, keys | `photo_search.data_dir`, outside every stack folder | photo search only; agents must never read it (AGENTS.md rule 12) |
| `memory/` | Lessons and state notes for agents | repository and app | agents, `record_lesson` |

**Which copy wins.** `install.cmd` copies the tracked files into `%LOCALAPPDATA%\Programs\AgentStack` with its own
`.venv`, and brings `.env`, the profile, `.run`, traces and orchestrator data over once, only where the app has none
yet (`scripts/stacklib/deploy.py`). From then on the installed app's copies are the real ones: a reinstall replaces
its code but never its data, and `stack.py tray`, `start.cmd` and `stop.cmd` in a checkout hand over to the app
(`--here` keeps the old in-checkout behaviour for development). The app keeps no path back to the checkout
(`tests/test_deploy.py`).

```mermaid
flowchart LR
  Checkout[Source checkout] -- "install.cmd: code every time" --> App[Installed app]
  Checkout -. "data once, only if missing" .-> App
  App --> Data[(.env, profile, .run, traces)]
  App --> Models[(Models and media folders)]
```
*Code flows from the checkout on every install; data flows once and then lives only in the app.*

## Repository map

The folders form layers. The top layer is the command-line tool and the two windows; they use the library; the
library uses only data files. The services (`orchestrator/`, `infrastructure/litellm/`, `photosearch/`) stand
apart and borrow only two small, standard-library-only modules from the library. Nothing enforces this with a test;
it is a convention.

```mermaid
flowchart TB
  Top["scripts/: stack.py, tray.py, installer.py"] --> Lib["scripts/stacklib/ (library)"]
  Lib --> Data["agents/, machines/_defaults.yaml, policy/, config/"]
  Svc["orchestrator/, infrastructure/litellm/, photosearch/"] -. "claude_access, usage_log only" .-> Lib
  Lib -- "stack.py build" --> Gen["generated: .claude/agents, .opencode, config/openwebui, evals, winget, litellm config"]
```
*Edit the inputs at the bottom; the build writes the generated files on the right.*

| Folder | What is in it |
|---|---|
| `agents/` | One YAML per department plus `_common.md`, the source of every generated agent file |
| `machines/` | `_defaults.yaml` (hardware classes, ports, defaults); each PC's own profile is local and git-ignored |
| `scripts/` | `stack.py` (every command), `tray.py`, `installer.py`, `retro.py`, `hooks/`, `setup.ps1`/`.sh` |
| `scripts/stacklib/` | The library: services, profile, build, install, deploy, features, usage, theme, web filter and more |
| `scripts/stacklib/dictation/` | Voice typing, refine and read aloud; runs in its own environment under the media folder |
| `orchestrator/` | The agent tools MCP server and its job store |
| `infrastructure/litellm/` | Gateway hooks (`custom_auth.py`, `custom_callbacks.py`) and the generated `config.yaml` |
| `photosearch/` | The photo search service (its own environment) |
| `integrations/logseq-refine/` | The Logseq refine plugin (JavaScript, built with npm); it calls voice typing's `/plugin/` routes |
| `config/` | `installer.yaml` (every version, URL and model list), Open WebUI models and functions, ComfyUI workflows, Continue |
| `policy/` | `privacy.yaml` (external models off), `web-filter.yaml` (blocked sites) |
| `evals/` | Generated promptfoo gates per department |
| `tests/` | pytest suite, including the invariant tests below |
| `skills/`, `.claude/skills/` | The owner's skills library; project skills such as `/retro` and `/claude-security-audit` |
| `memory/` | `state.md` (measurements, open items) and `lessons.md` (append-only lessons) |
| `retro/`, `traces/` | Retrospective reports; runtime traces (git-ignored) |
| `docs/` | Manuals, design record, knowledge base, this page |
| `winget/` | Generated Windows package configurations |

## Build and run

To install and run the stack on Windows, double-click `install.cmd` in a checkout; it installs the app and opens
the installer. The [installation manual](../manuals/installation.md) has every step. For development from a
checkout:

```
uv sync
```

```
uv run scripts/stack.py doctor --write-profile
```

```
uv run scripts/stack.py build
```

```
uv run scripts/stack.py tray --here
```

```
uv run --with pytest python -m pytest -q
```

Use `python -m pytest`, not `pytest`: Smart App Control has blocked the `pytest.exe` launcher, and a bare
`uv run pytest` can pick up a pytest outside the project. `uv run scripts/stack.py smoke` checks the gateway and the
agent tools end to end once services are up.

## Ground rules for contributors

These are the rules that break the app or get a change rejected when ignored. The full list is in
[AGENTS.md](../../AGENTS.md).

- **Never edit generated files** (`.claude/agents/`, `.opencode/agents/`, `config/openwebui/*.json`, `evals/*/`,
  `infrastructure/litellm/config.yaml`, `winget/`). Edit `agents/*.yaml`, `machines/*.yaml` or `agents/_common.md`
  and run `stack.py build`, or the next build silently undoes the change.
- **Private first.** No outside model in a router tier, fallback, default or embedding alias. `check_private` in
  `litellm_build.py` fails the build if one appears.
- **The repository is public.** Never write the owner's name, email, computer or account name, or a secret into a
  tracked file, commit or PR. `tests/test_personal_info.py` fails when this machine's names appear in a file git would
  publish. Link the project's own PRs as plain `PR #N`.
- **Hardware values come from the profile**, never from code, and the profile is never committed.
- **Everything the stack adds shows in the tray and is counted.** A new service needs its tray label and role, a
  place in `services.SERVICE_ORDER`, a `PAS-<Name>` process name, and a way its model use is counted.
  `tests/test_tray_coverage.py` and `tests/test_procname.py` check this.
- **Secrets live only in `.env`**, and Claude Code gets keys of its own, never the stack's.
- **Never pass `temperature`, `top_p` or `top_k` to Anthropic models**; they answer HTTP 400.
- **Photo search is for the owner in Open WebUI only.** Never read its index or the owner's photo folders; test with
  `stack.py photos selftest`, which uses generated pictures.
- **Python runs through `uv run`**, scripts stay cross-platform, and commit messages use a conventional prefix.

## Where to start reading

| To change... | Start in | Then read |
|---|---|---|
| A department's prompt, tiers or evals | `agents/<id>.yaml` | `scripts/stacklib/agents_build.py` |
| Which local model or context a PC uses | `machines/_defaults.yaml` | `scripts/stacklib/profile.py`, `stacklib/settings.py` |
| Gateway aliases, routing or the privacy check | `scripts/stacklib/litellm_build.py` | `policy/privacy.yaml` |
| The "Used:" label or trace fields | `infrastructure/litellm/custom_callbacks.py` | `tests/test_model_label.py` |
| Claude's keys and switch | `scripts/stacklib/claude_access.py` | `infrastructure/litellm/custom_auth.py`, `orchestrator/access.py` |
| Add a service | `scripts/stacklib/services.py` | `stacklib/procname.py`, `scripts/tray.py` (LABELS, ROLES), `stacklib/usage.py` |
| How a model call is counted | `scripts/stacklib/usage.py` | `scripts/stacklib/usage_log.py` |
| The tray window | `scripts/tray.py` | `scripts/stacklib/theme.py` |
| Installer features and steps | `scripts/stacklib/features.py` | `scripts/stacklib/install.py`, `config/installer.yaml`, `scripts/installer.py` |
| The installed app's copy rules | `scripts/stacklib/deploy.py` | `tests/test_deploy.py` |
| Voice typing, refine, read aloud | `scripts/stacklib/dictation/app.py` | `cleanup.py`, `refiner.py`, `tts.py`, `control.py` |
| Photo search | `photosearch/server.py` | `photosearch/service.py`, `scripts/stacklib/photos.py` |
| Blocked sites | `policy/web-filter.yaml` | `scripts/stacklib/webfilter.py` |

## Glossary and acronyms

| Term | Meaning in this project |
|---|---|
| Alias | A model name the gateway offers (`docs`, `local-primary`), mapped to one or more real deployments. |
| Agent tools | The orchestrator: an MCP server with `delegate`, `get_job`, `cancel_job`, `record_lesson`. |
| Department | One of six agent roles (`app-dev`, `testing`, `security`, `devops`, `code-review`, `docs`), defined in `agents/`. |
| Deployment | One concrete model behind the gateway, with its options and its `data_class`. |
| Feature | Something the installer can install or remove (images, voice typing, photo search...), listed in `stacklib/features.py`. |
| Installed app | The copy of the stack in `%LOCALAPPDATA%\Programs\AgentStack` that actually runs. |
| Machine profile | `machines/<HOST>.yaml`, this PC's settings; merged over `machines/_defaults.yaml`. |
| Model label | The `**Used:**` line the gateway adds to each chat reply. |
| Profile A / profile B | Claude Code on the owner's subscription (A) or pointed at the local gateway (B). |
| Refine | Rewriting selected text in any app with the local model. |
| Setup worker | The background process that runs install, repair and remove steps. |
| Tier | A level in a department's router: `local-small`, `local-primary`, `local-reviewer`. |
| Tray | The app in the notification area that runs the services and shows their state. |

Domain terms (KV cache, quantization, diffusion and more) are in the knowledge base's
[GLOSSARY.md](../knowledge/GLOSSARY.md).

**Acronyms**

| Acronym | Stands for | In this project |
|---|---|---|
| AI | Artificial intelligence | Here, the local models and the agents that use them. |
| ASR | Automatic speech recognition | The same job as STT; the word benchmarks and model cards use. |
| CPU | Central processing unit | The processor; runs the models that do not fit or need no GPU (Kokoro, Parakeet). |
| CUDA | Compute Unified Device Architecture | NVIDIA's GPU programming platform; Whisper, Kokoro and ComfyUI use it on the GPU. |
| DLL | Dynamic-link library | A Windows code library; CUDA and espeak-ng DLLs need help to load. |
| DPI | Dots per inch | Screen scaling; the installer declares DPI awareness so its text stays sharp at 150 %. |
| FIM | Fill in the middle | Editor autocomplete; the small `qwen2.5-coder` base model does it. |
| G2P | Grapheme to phoneme | The text-to-speech step that turns letters into sounds (espeak-ng, misaki, the Thai front-end). |
| GGUF | GPT-Generated Unified Format | The model file format of llama.cpp and Ollama; Canary-Qwen ships as one too. |
| GPU | Graphics processing unit | The graphics card; it runs the models. |
| HF | Hugging Face | The model hub; `HF_HOME` is its local cache, beside the models. |
| HTTP | Hypertext Transfer Protocol | How every part of the stack talks to another, on 127.0.0.1. |
| IPA | International Phonetic Alphabet | The sound symbols espeak-ng writes and Kokoro reads. |
| JSONL | JSON Lines | One JSON object per line; the format of every file under `traces/`. |
| KV cache | Key-value cache | The memory a model keeps of what it has read; it grows with the context size. |
| LLM | Large language model | The chat and coding models Ollama runs. |
| MCP | Model Context Protocol | How Claude Code, OpenCode and Open WebUI call the orchestrator's tools. |
| MoE | Mixture of experts | A model that uses a few of many sub-networks per token, such as the 35B coder. |
| ONNX | Open Neural Network Exchange | A model file format; ONNX Runtime runs Kokoro, Piper, Parakeet and the voice detector. |
| OTLP | OpenTelemetry Protocol | How LiteLLM sends traces to Phoenix. |
| PAS | Personal agent stack (inferred from the repository name) | The prefix of every process the stack starts: `PAS-<Name>.exe`. |
| PC | Personal computer | The one Windows machine the stack runs on. |
| PR | Pull request | A proposed change on GitHub; cited as plain `PR #N`. |
| RAG | Retrieval-augmented generation | Open WebUI's document search; its embeddings go through the gateway. |
| RANSAC | Random sample consensus | Photo search's check that matched points between two photos agree on one shape. |
| RPC | Remote procedure call | JSON-RPC is the message format MCP uses. |
| SAC | Smart App Control | Windows' reputation check on every program and module; the reason for many install choices. |
| SAPI | Speech Application Programming Interface | Windows' own voices, read aloud's fallback. |
| SIFT | Scale-invariant feature transform | Photo search's way to find the same points in two photos. |
| SQLite | (a name, not an acronym) | The single-file database behind `webui.db`, the job store and the photo catalog. |
| STT / TTS | Speech to text / text to speech | Voice typing and read aloud. |
| UAC | User Account Control | The Windows prompt for administrator rights; a few install steps need it. |
| URL | Uniform Resource Locator | A web address. |
| VAD | Voice activity detection | Finds where speech starts and stops, so voice typing can cut phrases. |
| VRAM | Video RAM | The GPU's own memory (12 GB on the reference machine). |
| YAML | YAML Ain't Markup Language | The text format of agents, profiles, policies and the installer catalog. |

## Further reading

- [Knowledge base](../knowledge/README.md): the subjects the stack rests on, from local inference to text to speech.
- [Design decisions](../design/DECISIONS.md): every decision with its reasons and the options turned down.
- [ORCHESTRATOR-DESIGN.md](../ORCHESTRATOR-DESIGN.md): the original single-user design and its measurements.
- Manuals: [installation](../manuals/installation.md), [user guide](../manuals/user-guide.md),
  [troubleshooting](../manuals/troubleshooting.md), [choosing drives](../manuals/choosing-drives.md).
