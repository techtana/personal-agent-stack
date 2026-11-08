# User manual

This guide covers everyday use: checking that the stack is running, working with the department agents and reading
what happened. To set the stack up, see [installation.md](installation.md).

## The tray app

The tray app keeps the services running and shows whether they are up. On Windows its icon is in the notification
area, under the **^** hidden-icons arrow.

**Icon colour**

| Colour | Meaning |
|---|---|
| Green | Every service is up. |
| Amber | One of Phoenix, the orchestrator or Open WebUI is down. |
| Red | The LiteLLM gateway or Ollama is down, so the agents cannot reach a model. |
| Grey | The tray is starting or busy. |

Hover over the icon to see `Agent Stack: N/M up`. The tray checks the services every 10 seconds.

**Menu** (right-click the icon)

- **Show status**: opens the status window on the Overview tab (a left-click does the same).
- **Usage by model**, **Settings**: open the window on that tab.
- **Open installer...**: opens the installer on its features page (see *Features* below).
- One line for each module, named for what it does (**Local models**, **Gateway**, **Agent tools**, **Chat in the
  browser**, **Trace viewer**, **Image generation**, **Voice typing**, **Read aloud**): `● up`, `○ down`,
  `not installed` (its feature was not installed) or `not available yet`.
- **Open chat (Open WebUI)**, **Open traces (Phoenix)**, **Open gateway admin (LiteLLM)**: open each one in your browser.
- **Start all services**, **Stop all services**.
- **Open logs folder**: opens `.run/logs`.
- **Start at login**: turns the login shortcut on or off.
- **Quit (keep services running)**: closes only the tray.
- **Stop services and quit**: stops the services, then closes the tray.

**Status window** (since 2026-10-27)

The window is titled **Agent Stack** and follows Windows light or dark mode. The header shows the machine name, the
primary model and its context size, and `private only` or `external models allowed`. The pill on the right shows
`N/M running · checked HH:MM:SS`. Closing the window only hides it. It has five tabs: Overview, Usage, Settings,
Resources and Photos (photo search; see [Searching your photos](#searching-your-photos)).

*Overview*

- **Services**: one row per module, named for what it does, with the program behind it, its port and its state on
  the line below: **Local models** (Ollama), **Gateway** (LiteLLM), **Agent tools** (the orchestrator), **Chat in the
  browser** (Open WebUI), **Trace viewer** (Phoenix), **Image generation** (ComfyUI), **Photo search**, **Voice typing**
  (Whisper) and **Read aloud** (Kokoro, inside voice typing). The line under the name ends in `· pid N` while the module runs. The
  state is a tinted badge: `Running` (green), `Starting... N s` or `Stopping... N s` (amber), `Stopped` (red; `Not
  running` for Ollama), `Off in settings` (grey: turned off in the Settings tab), `Not installed` (its feature was not
  installed; amber when the profile still has it turned on) or `Not available yet`.

  Each module the tray starts (Gateway, Agent tools, Chat in the browser, Trace viewer, Image generation, Photo
  search, Voice typing, when they are on in Settings) has a **Start with the tray** switch under its name. Turn it off and the tray
  leaves that module stopped the next time it starts; it does not stop what runs now. The choice is saved at once
  under `autostart:` in your machine profile. A module left stopped this way still counts as down in the tray icon.
  Local models have no switch, because the Ollama app starts them; read aloud starts with voice typing.

  On the right are two columns:
  - **Open**, **Hide**/**Show** (one per line): Open opens the module in your browser; voice typing has **Hide mic**
    and **Hide pencil**, read aloud **Hide speaker**;
  - **Start**/**Stop**, blank where the stack does not start or stop the module: Ollama belongs to the Ollama app
    (its row shows **Start** only while it is down), and read aloud starts and stops with voice typing.

  A model that runs in a process of its own gets a row of its own with that process's pid: every model Ollama has
  loaded runs in a runner process (`qwen3.5:9b · model runner · 32k context · 5.7 GB on the GPU`, `Loaded · pid N`)
  with **Unload** (the next request loads it again). Models that run inside their module's process (voice typing's
  Whisper, read aloud's Kokoro, ComfyUI's image models) share its pid; the GPU card lists them.
- **Claude**: whether Claude Code may use the gateway and the agent tools with its own keys (`Claude can use the
  stack` or `Claude is blocked`), with **Block Claude** or **Allow Claude**. It applies at the next request, without
  a restart. **Use own keys** shows when Claude Code still holds the stack's own keys, or has none yet. The card
  also says what the switch cannot stop. See [Claude's access to the stack](#claudes-access-to-the-stack).
- **GPU: loaded models**: each model on the card with **Used by**, **Size**, **On GPU** (share of the model in VRAM),
  **Context** and **Unloads** (when it will be dropped), and the **Chat** and **Media** switch. "No model is loaded" is
  normal: the first request loads one.
- **Features**: one row per feature the installer offers, checked once a minute. Each row shows what the feature
  takes on this PC (`GPU 1.2 GB · RAM 0.4 GB · disk 0.3 GB · ~0.6 s per phrase`; the same figures as the installer)
  and its state:
  - `Installed` (green), or `Gateway only` for OpenClaw;
  - `Installed, off` (grey): turned off in Settings;
  - `Not installed` (grey), or amber when the profile turns it on but its program is missing;
  - `Models missing` or `Model missing` (amber): the program is there, a model is not;
  - for OpenClaw, `Not set up`, `Bypasses the gateway` or `Uses an outside model`, with a **Use gateway** button that
    makes the gateway its only model provider ([details](choosing-drives.md#openclaw)).

  Each row has **Install**, **Remove** or **Repair** (where a model or files are missing). Install and Repair run setup
  for that feature alone, with the folders the installer chose before; a feature that needs a folder the installer has
  not asked for yet (images need the media folder) opens the installer instead. **Remove** first shows what it deletes, with sizes, and what it keeps: your chats and uploads,
  traces, the images and transcripts you made, OpenClaw's own settings and every setting in your machine profile stay.
  Removing voice typing removes read aloud too, which runs inside it.

  The stack keeps no ties to closed-source apps, so **Recordings in Claude Desktop** (a Whisper server for Claude
  Desktop, offered until 2026-11-08) is no longer installed. Its row shows only while an old install is on this PC
  (`Linked`, amber), with **Remove**: it takes the server out of Claude Desktop's config (after a backup), and deletes
  the server, its environment and the Whisper models voice typing does not use. Quit Claude Desktop first, which keeps
  the server's files in use. `uv run scripts/stack.py whisper unregister` takes out only the config entry.

  Under **Local models** is every model in the installer's catalog (`config/installer.yaml`) and any other model
  Ollama has, each with its size and what the stack uses it for, and **Download** or **Remove**. A model the stack uses
  cannot be removed until Settings names another one. While setup runs, a line under the features shows its step and
  progress; one setup runs at a time. **Open installer...** opens the installer, which changes folders and options.
- **Storage**: everything the stack keeps on disk, measured when the window opens (at most every 10 minutes) and on
  **Refresh**: a bar split into **Models**, **Programs** and **Data**, the total per drive with the space left, and a
  table of every item with its size, a note and its folder. Items the stack does not use (an Ollama model no setting
  names, a Hugging Face download from another tool) are grey; download caches say they can be deleted. Double-click a
  row, or select it and press **Open folder**, to open its folder. A missing drive (the Hugging Face cache on an
  unplugged USB drive) shows in amber.
- At the bottom: **Open chat**, **Start all**, **Stop all**, **Logs** and the **Start at login** switch. **Open chat**
  and each row's **Open** are greyed while their service is not up.

The keyboard works everywhere in the window: Tab moves between controls (a control below the visible part scrolls
into view), and Enter or Space presses the focused button.

*Usage*

Counts every model the stack ran, local or outside API:

- Gateway requests (chat, titles, document embeddings, Claude Code profile B, OpenClaw, the orchestrator, voice
  typing's clean-up), read from `traces/litellm/<date>.jsonl`.
- Models that run outside the gateway, each written to `traces/usage/<source>/<date>.jsonl`:
  - Whisper in voice typing (the live previews shown while you speak re-read the phrase so far, so they are listed
    under the table and kept out of the totals), including the microphone in Open WebUI's chat box once it uses voice
    typing's Whisper (client **Open WebUI**);
  - Whisper in the recordings server Claude Desktop used (records written before it was retired);
  - images made by ComfyUI (the tray reads ComfyUI's job history every few seconds while ComfyUI runs);
  - `stack.py bench` and the start-up warm-up.

What is in the tab:

- **Period**: **Today**, **7 days** (default) or **30 days**.
- **Group by**: **Model** (the model that did the work, such as `qwen3.5:9b`, `large-v3-turbo` or
  `Z-Image-Turbo int8`; the default), **Alias or service** (the gateway name the client asked for, such as
  `local-primary`, or the service that ran the model, such as **Voice typing** or **ComfyUI**) or **Client** (who
  asked, such as **Open WebUI**, **Claude Code**, **Voice typing** or **Claude Desktop**). Each row opens into its
  clients (into its aliases and services when grouped by client).
- Tiles: **Requests**, **Tokens in / out**, **Speech audio**, **Images**, **Errors** (red when above 0) and **API
  cost**. Local models cost $0; cost is what outside APIs charge.
- The table has **Requests**, **Errors**, **Input**, **Output**, **Avg time**, **Speed**, **Overall**, **Cost** and
  **Last used**. Input, output and speed are in the units of the row:
  - chat and embeddings: tokens, and tokens per second while generating;
  - speech: seconds or minutes of audio, and how many times faster than real time (for example `28x`);
  - images: images made, and seconds per image.

  **Overall** adds the time spent loading the model and waiting in the queue. An outside API's row ends in `· API`.
  Click a heading to sort. A red row means every request in it failed.
- The line under the table says what the selected row's requests were and where their time went.
- **Not counted** names model use the tab cannot see yet, while it can happen. On an existing install that is the
  microphone in Open WebUI's chat box, which runs Open WebUI's own Whisper, and Open WebUI's document embeddings, both
  until the provisioning step below. It also names a speech-to-text engine outside the stack, if one is chosen in
  Open WebUI's **Admin Settings > Audio**.
- The chart shows requests per day for all models together. Select a row to see that row in its own unit: tokens,
  minutes of audio, or images per day.

`uv run scripts/stack.py usage --days 7` prints the same table in a terminal (`--by alias|client`; `--clients` for
the sub-rows).

If the table says "No model was used in this period", either nothing ran a model in that period or **Write usage
traces** is off in Settings. That switch also stops the usage records, including those of programs that were already
running (they find a `RECORDING_OFF` file in `traces/usage`). Records hold the model, times, sizes and counts, and
the type of an error, never a prompt, transcript, image or file path.

Two steps apply this to an existing install:

- On a fresh install, Open WebUI's document embeddings go through the gateway, and its chat-box microphone goes to
  voice typing's Whisper while voice typing is on (see [Voice typing](#voice-typing)); both are counted. On an
  existing install, run `uv run scripts/stack.py media provision`: it backs up Open WebUI's database, then writes both
  settings. Restart Open WebUI for the embeddings; the microphone switches with the next recording.
- *(Retired 2026-11-08: the recordings server for Claude Desktop is no longer set up; its old records still show.)*
  Recordings were counted once `uv run scripts/stack.py whisper install` had been run again from the main checkout
  (a worktree would point the records at its own folder): it copied the new server and added its usage folder to
  Claude Desktop's config. Restart Claude Desktop afterwards.

*Settings*

Changes the most common values in your machine profile, `machines/<HOST>.yaml`, without editing the file. Each group
is a card of its own with a line on what it covers; in a card, each setting has its name and help on the left and its
control on the right.

| Group | Setting | What it does |
|---|---|---|
| Models | **Primary model**, **Primary context (tokens)** | The model behind `local-primary` and every `<department>-local`, and its context size. |
| Models | **Memory-map primary weights** | Needed for the 35B MoE model; leave off for dense models. |
| Models | **Small model**, **Small context (tokens)** | The model behind `local-small`. Keep the context equal to the primary's when both use the same model. |
| Services and tracing | **Write usage traces** | Writes `traces/litellm/` and `traces/usage/`. The Usage tab and `retro` need it. |
| Services and tracing | **Trace viewer (Phoenix)** | Runs Phoenix. Leave off on the reference machine: Smart App Control blocks it. |
| Services and tracing | **Chat in the browser (Open WebUI)**, **Image generation (ComfyUI)**, **Voice typing** | Runs the module (off keeps it installed; **Remove** on the Features card takes it off this PC). |
| Voice typing | **Voice typing hotkey**, **When to type**, **Cleanup**, **Stop after quiet**, **Language**, **Whisper model**, **Insert text by**, **Show the mic button** | See [Voice typing](#voice-typing). |
| Voice typing, under **Show advanced** | **Cleanup prompt** | The instructions the local model follows when it cleans up a dictation. See [Your own cleanup instructions](#your-own-cleanup-instructions). |
| Claude | **Let Claude use the stack** | The same switch as the Claude card on the Overview: off, the gateway and the agent tools refuse Claude Code's own keys from the next request. Nothing restarts. |
| Ollama runtime | **Keep models loaded for**, **KV cache precision**, **Flash attention**, **Parallel requests per model** | Ollama's memory and speed options. |

A changed row is marked **changed**. The bar at the bottom says what **Apply** will do. **Apply** saves the changed
lines (comments are kept), rebuilds the configs and restarts only what the change needs. Changing an Ollama runtime
option asks **Restart Ollama?** first (**Restart Ollama and apply** or **Not now**), because requests in progress
will fail. **Revert** discards unsaved changes;
**Open profile file** opens the YAML.

Cloud tiers are shown but cannot be changed here. Turning them on is a deliberate `.env` decision.

## What normal looks like

- `uv run scripts/stack.py status` lists each service as `UP`.
- `uv run scripts/stack.py smoke` prints `smoke: 8/8 passed`.
- A reply from the 9B model starts within a few seconds once the model is loaded. The first request after a long idle
  period reloads the model, which takes about 2 minutes from the USB drive on the reference machine.

| Service | Address | What it is for |
|---|---|---|
| Ollama | http://127.0.0.1:11434 | Runs the local models on the GPU. |
| LiteLLM gateway | http://127.0.0.1:4000 (admin UI at `/ui`) | Sends each request to a local or cloud model. |
| Phoenix | http://127.0.0.1:6006 | Shows a trace of every request. |
| Orchestrator MCP | http://127.0.0.1:8765/mcp | Lets agents hand tasks to departments. |
| Open WebUI | http://127.0.0.1:3000 | A chat interface. |
| ComfyUI | http://127.0.0.1:8188 | Makes images for the chat's image button; its own page edits workflows. |
| Photo search | http://127.0.0.1:8190 | Private photo search; answers only Open WebUI's Photo search model (no page of its own). |

## Making images

When ComfyUI is installed (the installer's media option, or `uv run scripts/stack.py media install`), Open WebUI's
image button works:

1. In a chat, click **Image** under the message box (or ask the model to draw something; Open WebUI turns the
   request into an image prompt), then send your description.
2. The image appears in the chat. The first one after a start or a GPU switch takes about 30 s on the reference machine while
   the model loads from D:; later ones take about 11 s at 1024 x 1024.

The model is Z-Image-Turbo (Apache-2.0) with 8 steps. Images are saved in `<media.root>\outputs\open-webui`.
Change the size or steps in `machines/<HOST>.yaml` under `media:` (`image_size`, `image_steps`), then run
`uv run scripts/stack.py media provision`.

Chat and images share the 12 GB card. The tray's **GPU** card has two buttons: **Media** unloads Ollama's models
so image jobs get the whole card, and **Chat** asks ComfyUI to free its memory so the next chat loads quickly. Image
generation also works without switching: ComfyUI runs with `--lowvram` and moves weights to RAM when the chat model
holds the card, which is slower.

The chat model itself (`local-primary`) still cannot draw; it is a text model. "Draw me a picture" in a plain chat
gets a text answer unless the image button is on.

## Searching your photos

Photo search finds your own photos by a description or by a photo. It runs on this computer, and only Open WebUI's
**Photo search** model can use it: Claude and other tools have no access. Set it up once: tick **Photo search** in the
installer (it comes with Open WebUI and needs the media folder; the folders page asks for a folder for the private
index, outside the media folder and every agent folder), or click **Install** on the tray's Features card. It downloads
about 8 GB: its own Python environment and two Apache-2.0 models (SigLIP 2 and DINOv2) in the Hugging Face cache. Then:

1. Open the tray's **Photos** tab, click **Add folder...** for each folder of photos, and click **Save folders**.
   The list is kept in the private index folder (`photo_search.data_dir`, for example `D:\photo-index`), not in the
   machine profile.
2. Indexing starts by itself. A big first index waits until chat has been idle for 10 minutes, then takes the GPU
   (the chat model is unloaded and loaded again afterwards). On the reference machine (an RTX 3060) that is about 4
   photos a second: roughly an hour for 15,000 photos. If you start chatting, it steps aside at once and resumes after
   the next quiet 10 minutes. A few new photos are indexed on the CPU. The Photos tab shows progress; **Pause** stops
   it.
3. In Open WebUI, pick **Photo search** in the model list (or click **Open Photo search** in the tray), then:
   - type a description: `dog on the beach at sunset`, in any language;
   - or attach a photo, or a crop of one, to find **Exact copy or crop** (the crop is literally part of a photo),
     **Same object** (the same thing photographed elsewhere) and **Similar** photos;
   - add filters if you like: `after:2023-06 before:2023-09` (June to August 2023), `drive:E`, `top:48`.
4. Click a thumbnail to open its details page: where the file is (every copy), the date, camera and size, and for a
   match, the box where the crop or object was found. **Open full size** shows the original.

What stays where: the chat keeps only thumbnails and links that stop working after a day; the path, date and camera
are shown live by the photo service and never saved in the chat. Keep photo searches in their own chats: switching a
photo chat to another model would send its history, including an attached photo, to that model. Open WebUI keeps the
chats and attached photos in its own data folder (`.run\open-webui` in the app's folder).

The Usage tab counts photo search's work (source **Photo search**): each indexing batch and each search, with its time
and number of photos, never a query or a path.

**Run self-test** on the Photos tab checks the install without touching your photos: it indexes generated pictures
in a throwaway index, searches them by words, by a crop and by an object, and checks that searches from anything but
Open WebUI are refused (about half a minute on the GPU). The result shows under the buttons; each check is in the
tray log.

Unplugged drives keep their photos in the index: they are still found, but cannot be opened or checked for exact
copies until the drive is back. OneDrive files that are only in the cloud are skipped, not downloaded.

**Remove** on the Features card deletes photo search's environment and its two models and switches Open WebUI's Photo
search model off. The private index stays (delete its folder yourself to remove it); installing photo search again
picks it up.

## Voice typing

Speak instead of typing, in any app: Logseq, Word, Notion, a browser text field, Open WebUI. The speech model runs on
this PC (Whisper by default, on the GPU when it can) and the cleanup uses the gateway's local model, so nothing leaves
the machine.

Set it up once with `uv run scripts/stack.py dictate install`. It builds its own Python environment under
`<media.root>\dictation`, fetches the Whisper model into `HF_HOME` if it is not there yet (1.6 GB) and turns voice
typing on in `machines/<HOST>.yaml`. From then on the tray starts it with the other services (the **Voice typing** row
on the Overview tab). To start it right away: `uv run scripts/stack.py dictate start`.

1. Click where the text should go.
2. Press **Ctrl+Alt+D**, or click the round mic button at the bottom right, and speak. The button turns red, and the
   bubble above it shows what Whisper hears.
3. Stop talking. After 3 seconds of quiet it stops by itself; or press Ctrl+Alt+D again. To talk only while you hold
   the keys, hold Ctrl+Alt+D. **Esc** cancels.
4. The text appears at the caret.

Two modes, chosen with a right-click on the button (or in the tray's Settings tab):

- **Type when I finish, cleaned up** (the default, `polish`): the local model removes um, uh, "you know", false starts
  and self-corrections ("Tuesday, no wait, Wednesday" becomes "Wednesday") and fixes punctuation. **Concise** also
  shortens sentences; **Verbatim** types exactly what Whisper heard. It adds about a second after you stop.
- **Type as I speak** (`live`): each phrase is typed when you pause for 0.7 seconds. Only the filler sounds (um, uh)
  are removed; there is no model cleanup.

How the text is made: two models, both on this PC.

1. **Whisper writes down what was said.** faster-whisper (`dictation.model`, `large-v3-turbo` by default) transcribes
   each phrase when you pause, verbatim, fillers included. It gets the text so far as a prompt (for continuity) and
   `dictation.vocabulary` as hints. Whisper does not clean or shorten anything.
2. **The chat model cleans it up (polish mode, Clean or Concise only).** When you stop, the joined transcript goes
   to the gateway alias `dictation.cleanup_model` (`local-small`, the 9B in Ollama on the reference machine), with
   instructions to remove fillers and false starts, keep only self-corrections, fix punctuation, keep your words and
   meaning, and never answer what you said. Concise also asks it to shorten. The request uses JSON output and turns
   the model's thinking off (with thinking on, the 9B returned nothing after 49 s).

The reply is checked before it is typed. If it grew, shrank too much or reads like an answer, or the gateway does not
answer, the raw transcript is typed instead, with only um/uh/er removed by a simple text rule (no model).

| Mode | Whisper | Chat-model cleanup |
|---|---|---|
| Polish, Clean or Concise | yes | yes |
| Polish, Verbatim | yes | no |
| Live | yes | no (only the um/uh rule) |

On the reference machine (RTX 3060 with the 9B chat model loaded) Whisper takes 0.3 to 0.5 s per phrase and the
cleanup about 1 s. Whisper holds about 1.2 GB of VRAM and frees it after 30 idle minutes; the next dictation loads it
again (5 s, while you are already talking).

Good to know:

- **Pasting.** The text goes in with Ctrl+V: the clipboard is saved first and restored a second later, and your
  dictations stay out of clipboard history (Win+V). For an app that blocks pasting, choose **Insert by: typing** in the
  button's menu. Typed keystrokes can double brackets in Logseq, which pairs them automatically; pasting does not.
- **The right window.** If you switch windows while it works, it does not type into the new window: the text goes to
  the clipboard and the bubble says so. Programs running as administrator cannot receive typed input from a normal
  program, so their text goes to the clipboard too. In live mode with the hotkey held down, the phrases are typed when
  you let go (keys still held would turn Ctrl+V into Ctrl+Alt+V).
- **Privacy.** The microphone is open only while the button is red (Windows shows its microphone icon in the taskbar
  then). Audio stays in memory and is never saved; the app log keeps lengths and timings, not words. Your words
  are kept only in the voice typing history, for 30 minutes (below).
- **History.** **Voice typing history...** in the button's right-click menu lists what you dictated in the last
  30 minutes, newest first: what Whisper heard next to what was typed, with the cleanup's changes marked. **Copy
  transcript**, **Copy typed text**, or **Type again in the app** to put it into the window you were in. **Paste last
  text again** and **Copy last text** in the same menu use the newest entry. The file is
  `.run\dictation\voice-history.jsonl`; an entry is deleted 30 minutes after it was made (`dictation.keep_minutes`,
  or **Keep voice typing history for** in the tray's Settings tab, which applies without a restart). The app checks
  once a minute, and the file goes with its last entry. Delete the file to forget everything at once.
- **Names and jargon.** Add words Whisper should expect to `dictation.vocabulary` in `machines/<HOST>.yaml`, for
  example `vocabulary: 'Logseq, LiteLLM, Ollama'`. In a test, "Logseq" came out as "Logsake" without it. Parakeet and
  Canary-Qwen take no hints: both wrote "Ollama" as "Alama".
- **Language.** It is detected from your first phrase. If short phrases come out in the wrong language, set one:
  **Language** in the button's menu (or on the tray's Settings tab) opens a search box over all 100 languages the
  Whisper model knows. Type part of a name, another common name or a code (`nor`, `farsi`, `pt`), move with the arrow
  keys and press Enter, or click a language. Esc closes it. English-only models (`small.en`, distil) offer English only.
- **Hotkey.** Ctrl+Alt+D by default, because the Claude desktop app uses Ctrl+Alt+Space for its quick entry. Change
  it in the tray's Settings tab. If another program already has the key, the bubble says so at start; the button still
  works.
- **Starting and hiding.** The tray starts voice typing with the other services. **Hide button** in the button's
  menu keeps only the hotkey; bring it back with **Show mic** on the **Voice typing** row of the tray window's
  Overview tab, or the tray menu's **Voice typing button** check item. Either one switches it at once and remembers
  the choice (`dictation.button`).
- **Try it on a recording.** `uv run scripts/stack.py dictate transcribe note.wav --style concise` prints each phrase,
  the transcript and the cleaned text. `stack.py dictate check` lists the microphones and shows whether the GPU is used.
- **Open WebUI's microphone.** While voice typing runs, the mic in Open WebUI's chat box uses the same Whisper
  (`dictation.model` on the GPU) instead of Open WebUI's own small Whisper `base`. Audio files dropped into a chat use
  it too.
  - Open WebUI sends each recording to `http://127.0.0.1:8790/v1/audio/transcriptions` with voice typing's own key,
    `DICTATION_BEARER` in `.env` (not the gateway's key, so a program that takes the port while voice typing is off
    learns nothing that opens the gateway). It arrives as webm, ogg or mp4 from the browser, or as the file's own
    format. Each one is counted in the tray's Usage tab under client **Open WebUI**.
  - A fresh install is set up for it. On an existing one, run `uv run scripts/stack.py media provision` once: it adds
    the key to `.env` (the rest of the file stays as it is) and points Open WebUI at voice typing.
  - The language is detected for each recording unless Open WebUI's own **Speech-to-Text Language** setting names one.
    Voice typing's **Language** setting is for dictation only.
  - Open WebUI gets Whisper's words as heard; the chat-model cleanup is only for text typed into apps.
  - Limits: 25 MB and 30 minutes of audio per file (longer recordings belong to the recordings server), and one file
    at a time. Whisper is shared with dictation, so a long file holds a dictation until it is done.
  - If voice typing is stopped, Open WebUI's mic shows a connection error. Start voice typing again, or set
    **Speech-to-Text Engine** back to **Whisper (Local)** in Open WebUI's **Admin Settings > Audio**.

Every setting is under `dictation:` in `machines/_defaults.yaml`; copy a line into `machines/<HOST>.yaml` to change it.

### Choosing the speech model

**Speech model** in the installer (beside Voice typing) or on the tray's Settings tab picks the model that writes down
what you say (`dictation.model`). The installer's check marks the one it recommends for this PC. Measured on the
reference PC (RTX 3060 12 GB, Ryzen 5 5500), with 15 s of speech:

| Model | Languages | Runs on | 15 s of speech | Memory | Download | Licence |
|---|---|---|---|---|---|---|
| Whisper large-v3-turbo (default) | 100 | GPU | 0.6 s | 1.2 GB GPU | 1.6 GB | MIT |
| Whisper large-v3 | 100 | GPU | about 1.4 s (estimate) | about 2.1 GB GPU | 3.1 GB | MIT |
| NVIDIA Parakeet TDT 0.6B v3 | 25 European, found by itself | processor | 0.7 s | 1.1 GB RAM, no GPU | 0.7 GB | CC-BY-4.0 |
| NVIDIA Canary-Qwen 2.5B | English only | GPU (Vulkan) | 0.55 s | 3.3 GB GPU | 2.8 GB | CC-BY-4.0 |
| Whisper medium, small, base | 100 | GPU, or the processor without one | 0.2 to 0.8 s (estimates) | 0.3 to 1.1 GB | 0.15 to 1.5 GB | MIT |

- **Whisper** knows the most languages and is the only one that takes `dictation.vocabulary`'s hints. On a PC without
  an NVIDIA GPU, voice typing runs `dictation.cpu_model` (Whisper small) on the processor instead.
- **Parakeet** runs on the processor at about 24 times real time and holds no GPU memory, so it leaves the card to
  the chat model, images and read aloud. It knows Bulgarian, Croatian, Czech, Danish, Dutch, English, Estonian,
  Finnish, French, German, Greek, Hungarian, Italian, Latvian, Lithuanian, Maltese, Polish, Portuguese, Romanian,
  Russian, Slovak, Slovenian, Spanish, Swedish and Ukrainian, and finds the language itself. It shows the words while
  you speak, as Whisper does on the GPU. Its int8 weights ran slower with CUDA than on the processor, so
  `dictation.device: auto` keeps it there; `cuda` puts it on the GPU (with read aloud's GPU libraries).
- **Canary-Qwen** is the most accurate for English (5.6% of words wrong on the Open ASR Leaderboard, against 6.3% for
  Parakeet). It runs on the GPU through Vulkan, which needs no CUDA, so it works on AMD and Intel cards too. The first
  start on a new graphics driver compiles its shaders, about 20 s; later starts take 4 to 5 s. On the processor alone it
  is too slow (2x real time), so without a GPU voice typing runs Whisper small instead.

Picking Parakeet or Canary-Qwen adds its engine to voice typing's environment the first time (onnx-asr, pure Python,
or transcribe.cpp, 18 MB) and downloads the model; the tray's Settings tab starts this in the background, and the
Features card shows it. Voice typing uses the new model from its next dictation. The words in the tray's Usage tab and
Open WebUI's microphone come from the same model. To compare models on your own recording:
`uv run scripts/stack.py dictate transcribe note.wav --model parakeet-tdt-0.6b-v3 --style verbatim`.

SenseVoice Small (FunAudioLLM) was considered and left out: its weights use a custom licence (FunASR Model Open Source
License 1.1), and the stack offers open licences only.

### Your own cleanup instructions

The instructions the chat model gets are a setting. In the tray window, go to **Settings**, then **Voice typing**, and
click **Show advanced**. The **Cleanup prompt** box shows the built-in instructions until you change them. Edit them
there, for example add a line such as `- Use British spelling.` or `- Write numbers as digits.`, then click **Apply**.
Voice typing uses them from the next dictation, without a restart. **Restore default** puts the built-in text back
(Ctrl+Z undoes it until you apply). When your own instructions are saved, a note beside **Show advanced** says so.

Three things stay the same whatever you write:

- **Concise** adds its rule to shorten.
- The app adds the reply format (JSON with a `text` field), because it reads the answer from that field.
- The checks above still run. Instructions that ask for more than cleaning (summarise, translate, add a heading) can
  make the model's reply too long or too short, and then the transcript is typed instead (see
  [Troubleshooting](troubleshooting.md)).

The prompt is saved as `dictation.cleanup_prompt` in `machines/<HOST>.yaml`, as a block of lines; `''` means the
built-in text, so later improvements to it still reach you. If you edit the file by hand, run
`uv run scripts/stack.py dictate reload` so the running app reads it. `stack.py dictate transcribe` (**Try it on a
recording** above) uses the saved prompt too, so you can compare instructions on the same recording.

On the reference machine, adding `- Use American spelling and write every number as digits.` to the built-in text
took effect in 6 of 6 tries on the 9B, and the other rules still held (the self-correction "blue, no wait, green"
became "green" every time).

## Refine selected text

Rewrite text you selected in any app (Word, Logseq, Notion, a browser field) with the local model, and put the
original back within 30 minutes. It is part of the voice typing app, so it runs whenever voice typing runs.

1. Select the text.
2. Click the pencil button left of the mic button, or press **Ctrl+Alt+R**.
3. The pencil turns blue while the model works (about 1 to 2 seconds for a paragraph). Then the selection is replaced
   and the bubble shows the new text.

The bubble also has a **Copy** button, which puts the new text on the clipboard. Refine leaves your clipboard alone
otherwise, so whatever you copied before is still there. Moving the pointer over the bubble keeps it open until you
move away. If nothing could be replaced (see step 4 below), the bubble says **Nothing was replaced** and Copy is how you
get the text; when the reply fails the checks, **Copy suggestion** gives you the model's text anyway. To have every
refined text land on the clipboard by itself, turn on **Copy refined text to the clipboard** in the tray's Settings tab
(`refine.auto_copy`); then it replaces what you had copied.

To pick the style each time instead, press **Ctrl+Alt+Shift+R** after selecting. A menu of every style opens at the
text cursor: press a number (**1** Polish, **2** Fix spelling and grammar only, and so on) or click a style, and the
selection is refined with it. **R** (Revert to the original) puts back the text of an earlier refine; **Esc** closes
the menu and leaves the text alone. Browsers, Electron apps such as Logseq and Notion, and some editors draw their own
text cursor and do not tell Windows where it is; there the menu opens at the mouse pointer. Change or turn off the key
with **Refine style menu hotkey** in the tray's Settings tab (`refine.menu_hotkey`; restarts voice typing).

To undo it right away, press **Ctrl+Z** in the app, as for any paste. To undo it later (within 30 minutes), select the
refined text, right-click the pencil and choose **Revert selected text to the original**. **Refine history...** in the
same menu lists the refines of the last 30 minutes, newest first: the text before and after side by side, removed
words struck through and added words underlined. **Copy original**, **Copy suggestion** and **Revert in the app** work
on the entry you pick. After 30 minutes an entry is deleted, and only the app's own undo can bring the original back.

Styles, all in the pencil's right-click menu: **Polish** (the default: fixes mistakes and smooths sentences), **Fix
spelling and grammar only**, **Concise**, **Professional**, **Friendly**, **Plain language** and **Bullet points**.
Clicking a style refines with it once; **Click and hotkey use** changes the default. To add your own styles, choose
**Add or edit styles...**. It opens `machines/<HOST>.yaml` (adding an example `refine:` section if there is none):

```yaml
refine:
  prompts:
    my-voice: Rewrite in my voice. Short sentences, active verbs, no jargon.
    email-reply:
      name: Email reply
      prompt: Turn my notes into a short, polite email reply. Keep every fact and date.
```

Save the file; the styles appear the next time you open the menu, no restart needed. An entry named like a built-in
style (`polish`, `grammar`, `concise`, `professional`, `friendly`, `simple`, `bullets`) replaces that style's
instructions.

How it works, all on this PC:

1. It presses Ctrl+C in the app to read the selection, then puts back what was on your clipboard.
2. The gateway alias `refine.model` (`local-primary`, the 9B on the reference machine) rewrites the text. With the
   style's instructions it gets fixed rules: keep the language; keep names, numbers, links, `[[page links]]`,
   `#tags`, `((block references))` and markdown; never answer a question in the text, only rewrite it.
3. The reply is checked. If it reads like an answer to you, grew or shrank far more than the style allows, or is empty,
   your text stays as it was. The suggestion still goes into the history.
4. It presses Ctrl+C once more. Only if the same text is still selected in the same window does it paste the new text
   over it. If you clicked elsewhere or switched windows meanwhile, nothing changes and the bubble offers **Copy**
   (with `refine.auto_copy` on, the new text is already on the clipboard).

The log is `.run\dictation\refine-log.jsonl`, one line per refine: time, app, window title, style, model, the text
before, the suggestion and what happened to it (replaced, rejected, copied, unchanged, cancelled). Unlike the voice
typing log it holds your words, so it holds them briefly: an entry is kept for 30 minutes (`refine.keep_minutes`, or
**Keep refine history for** in the tray's Settings tab), then deleted. The app checks once a minute, so an entry is
gone from the file within a minute of expiring, and the file itself goes when its last entry does. Deleted text can
stay in the drive's free space until it is overwritten. To forget everything at once, delete the file.

Good to know:

- **Right-click menus of other apps.** Windows has no shared right-click menu that a program can add to: Word, Logseq
  and Notion each draw their own. Refine therefore lives on its own button, its hotkeys, the button's menu and the style menu at the cursor.
- **Formatting.** The new text is pasted as plain text and takes the formatting where it lands. Bold, italics or links
  inside the selection are not kept. A selection with a picture or a table is refused, because pasting plain text
  would delete them.
- **Word.** Ctrl+Alt+R is Word's shortcut for the (R) sign; while voice typing runs, it refines instead. Choose another
  **Refine hotkey** in the tray's Settings tab if you need it. Selected paragraph marks are kept.
- **Logseq.** Select text inside the block you are editing (Ctrl+A selects the whole block). Selected blocks (Esc, then
  Shift+click) are copied as a list and do not fit.
- **Clipboard history.** Reading the selection uses the app's own copy, so the selected text shows up in Win+V history
  if that is on. The new text and your restored clipboard stay out of it.
- **Refused on purpose.** Terminals (Ctrl+C there could stop the running program), apps running as administrator
  (Windows blocks simulated keys), and the whole-line copy that VS Code, Notepad++ and Visual Studio make when nothing
  is selected. In VS Code, Cursor and JetBrains IDEs it copies with Ctrl+Insert, which cannot stop a program in their
  terminal panel; still, do not refine text in a terminal panel, where the new text would land on the command line.
- **Moving on.** If you switch to another app while the model works, it does not pull you back: the new text goes to
  the clipboard instead.
- **Limits.** Up to 10,000 characters at a time (`refine.max_chars`). Esc cancels while the model works; nothing is
  replaced then.
- **Settings.** The tray's Settings tab has a **Refine selected text** group: hotkey, default style, model, how long
  the history keeps an entry, and whether the pencil button shows. Every setting is under `refine:` in `machines/_defaults.yaml`. **Hide this button** in the
  pencil's menu keeps only the hotkey; **Show pencil** on the tray's **Voice typing** row, the tray menu's **Refine
  button (pencil)** item or **Show the refine button** in the mic button's menu brings it back.

## Read aloud

Have the text you selected in any app read to you by a voice on this PC. It is an optional part of the voice typing
app: **Install** on its row in the tray's Features card, tick **Read aloud (Kokoro)** in the installer, or run

```
uv run scripts/stack.py read-aloud install
```

which adds espeak-ng and comtypes to voice typing's environment, downloads the Kokoro voices (about 0.35 GB into the
Hugging Face cache) and turns it on (`read_aloud.enabled: true`). Then restart voice typing (Stop and Start on its tray
row). Ticking read aloud in the installer ticks voice typing too, since it runs in that app. Without it nothing
changes: no speaker button, no hotkey.

1. Select the text.
2. Click the speaker button, right of the mic, or press **Ctrl+Alt+S**.
3. The button turns blue while the first sentence is prepared (under a second; about two the first time, while Kokoro
   loads), then shows a stop sign while it reads. The bubble shows the sentence being read and a line along the
   button's bottom edge shows how far it has got.

To stop, press **Ctrl+Alt+S** again, click the button, or press **Esc** (Esc belongs to read aloud only while it reads;
turn that off with **Esc stops reading** under Show advanced). Right-click the button for **Pause** and **Resume**,
**Read it again**, the **Voice**, the **Speed** (0.75x to 2x) and **Other languages get their own voice**.

Voices:

- **Kokoro** (Apache-2.0, 82 million parameters) speaks naturally in US and UK English, Spanish, French, Hindi,
  Italian and Brazilian Portuguese. **Runs on** (`read_aloud.device`) picks where it works:
  - **gpu**: about 0.3 s per sentence on the reference machine's RTX 3060, 12-20 times faster than real time, holding
    1.0 GB of GPU memory. It needs the GPU libraries (onnxruntime-gpu and cuDNN, about 0.8 GB), which
    `read-aloud install` adds for gpu, or for auto on a PC with an NVIDIA card. If the card is full (ComfyUI working),
    Kokoro moves to the CPU until voice typing restarts.
  - **cpu**: about 1.5 s per sentence on the Ryzen 5 5500 (3-4 times faster than real time), no GPU memory, 0.5 GB of
    RAM.
  - **auto** (the default): the GPU when its libraries are installed, else the CPU.

  Kokoro loads when the pointer rests on the speaker button or while the selection is copied, so the first sentence
  rarely waits for it, and it is freed after 30 idle minutes (`read_aloud.unload_after_min`). **Kokoro weights** under
  Show advanced picks fp32 (326 MB), int8 (92 MB and 0.3 GB of RAM, as fast on the CPU, slower on the GPU) or off.
- **More voices** (Piper, optional downloads, since 2026-11-08) for languages Kokoro does not speak and more voices for
  some it does: German (Thorsten, 114 MB), Russian (Dmitri, 63 MB), Vietnamese (VAIS-1000, 63 MB), Italian (Paola),
  Spanish from Argentina (Daniela), Portuguese from Portugal (Tugão) and French (Jessica and Pierre). Tick them under
  **Read aloud > More voices** in the installer, or use **Download** under Read aloud on the tray's Features card
  (**Remove** deletes one again). They go to `<media folder>\voices` (or `.run\voices`), each in its own folder, and
  run on the CPU in read aloud's own environment: nothing else is installed. On the reference machine a medium voice
  made a 3.3 s sentence in 0.14 s, the high-quality German one 3.8 s in 0.9 s, after about 3 s to load. Each was
  fine-tuned from a Piper voice whose training data is licensed for research only; their own recordings are open
  (CC0, CC BY or CC BY-SA), and the tray and the installer say so on each row. Not offered: Arabic and Indonesian
  Piper voices (their recordings carry no clear licence) and every Piper voice trained on non-commercial data
  (Japanese, Chinese, Korean, Thai, Hindi). Versions and files are pinned in `config/installer.yaml` (`voice_packs`).
- **Mandarin Chinese** (Kokoro v1.1-zh, Apache-2.0, an optional download since 2026-11-08): eight voices, four female
  and four male, listed as *Voice 003 (Chinese, Mandarin, female)* and so on, because the model's 100 voices have
  numbers, not names. Tick **Chinese, Mandarin** under **Read aloud > More voices** in the installer, or use
  **Download** on its row under Read aloud on the tray's Features card. That installs misaki, the open text-to-phonemes
  front-end Kokoro was trained with (with jieba, pypinyin and cn2an, about 131 MB, into voice typing's environment), and
  downloads the model with the weights **Kokoro weights** names (fp32 339 MB, int8 127 MB) and the eight voices into
  the Hugging Face cache: about 0.47 GB in all with fp32. Voice typing keeps running and finds the new voices within a
  minute. **Remove** on the same row deletes the model and takes misaki out again (voice typing restarts for that).
  - It runs where Kokoro runs (**Runs on**): on the reference machine about 0.5 s per sentence on the RTX 3060 (10
    times faster than real time, 0.7 GB of GPU memory) or 3 times faster than real time on the CPU (0.9 GB of RAM
    with fp32, 0.7 GB with int8). It is a second model: the first Chinese reading loads it (about 2 s) and it is freed
    after the same idle minutes as Kokoro.
  - Numbers and dates are read out in Chinese (2026年11月8日 becomes 二零二六年十一月八日), full-width digits included.
    English words inside Chinese text are read through espeak-ng, with an accent. Long Chinese sentences are cut at
    their commas (，、；：), so the first piece still starts quickly.
  - The eight were chosen with Whisper standing in for a listener: each of the 100 voices read ten sentences (plain
    ones, a tongue twister, words with two readings, long sentences), and Whisper transcribed them back. All 100 read
    the plain sentences right; the eight offered got every syllable right and Whisper was surest of them. The
    front-end sometimes picks the wrong reading of a character with two (上调, "raise", came out as shàng diào).
  - About its data: the Mandarin recordings were "freely and permissively granted" for it by LongMaoData, a dataset
    company (no public licence text; nothing non-commercial or research-only is stated), and 3 hours of crowdsourced
    synthetic English joined the training, the same kind of data as in Kokoro v1.0. The installer's footnote and the
    tray's row say so. Pinned in `config/installer.yaml` (`kokoro_zh`): the repository revision, both weights'
    sha256 (checked after a download), the voices and the package versions that load under Smart App Control.
- **Thai** (Kokoro Thai, kunato/wayu-kokoro-thai-v1, Apache-2.0, an optional download since 2026-11-08): twelve
  voices, eight female and four male, named by age and timbre: *Young, clear (Thai, female)* is the default, then
  *Middle-aged, warm*, *Elderly, low* and so on. Tick **Thai** under **Read aloud > More voices** in the installer, or
  use **Download** on its row under Read aloud on the tray's Features card. That installs pythainlp and tltk, the open
  Thai text tools its front-end needs (about 101 MB, into voice typing's environment), and downloads the model (326 MB)
  into the Hugging Face cache: about 0.43 GB in all. Voice typing keeps running and finds the new voices within a
  minute. **Remove** on the same row deletes the model and takes the packages out again (voice typing restarts for
  that).
  - It runs where Kokoro runs (**Runs on**): on the reference machine about 0.3 s per sentence on the RTX 3060 (11-13
    times faster than real time, 1.0 GB of GPU memory) or 3 times faster than real time on the CPU (0.8 GB of RAM). It
    is one more model: the first Thai reading loads it (2.5-4 s) and it is freed after the same idle minutes as Kokoro.
  - Numbers, dates, money and abbreviations are read out in Thai first (35 บาท, 8 พ.ย. as พฤศจิกายน, ๆ repeats the word
    before it). English words inside Thai text are read through espeak-ng, the way Kokoro reads English. Thai text has
    no full stops, so long passages are cut at spaces.
  - Checked with Whisper standing in for a listener: each voice read eight sentences, and Whisper wrote back the same
    text with 3-5% of the characters different, mostly its own tone marks; mixed sentences such as "วันนี้ผมจะสอนการใช้
    Python กับ machine learning บน Google Cloud" came back with the English words right.
  - About its data: the model's training speech is synthetic, made with OmniVoice, a model licensed for
    non-commercial use only (CC BY-NC) because of the recordings it learned from. The model itself is published under
    Apache-2.0, but keep its voices to personal use. The installer's footnote and the tray's row say so. Pinned in
    `config/installer.yaml` (`kokoro_th`): the repository revision, every file's sha256, the voices and the package
    versions.
- **Windows voices** (David, Zira and Mark on an English Windows; any voice added in Windows Settings > Time & language
  > Speech) start at once and sound flatter. They cover the languages neither Kokoro nor the more voices do (Windows
  is closed source, but these come with it; the stack installs nothing for them).

Choosing a voice in the button's menu (a search list) plays a short sample in it and saves the choice
(`read_aloud.voice`). With **Other languages get their own voice** on, text that is clearly in another language is
read by a voice for that language: Kokoro's when it has one, else a downloaded Piper voice, else an installed Windows
voice; the bubble says which. When none is installed for that language and one can be downloaded (German, Chinese and
the others above), the bubble says where to get it.
Thai, Russian, Japanese, Chinese and other scripts are recognised by their letters (a Chinese character counts as
three letters, so Chinese text with an English name in it still reads as Chinese; Japanese is told apart by its kana);
Latin-script languages by common words, so a short phrase keeps your chosen voice. Pick per-language voices in the
machine file:

```yaml
read_aloud:
  voices: {fr: ff_siwis, de: 'windows:Microsoft Katja', zh: 'kokoro-zh:zm_031', th: 'kokoro-th:m_mid_warm'}
```

`uv run scripts/stack.py read-aloud voices` lists every voice id; `read-aloud speak "Some text" --voice bf_emma` says
it (or writes a WAV with `--out file.wav`), with the time each piece took.

How it works, all on this PC:

1. It presses Ctrl+C in the app to read the selection, then puts back what was on your clipboard, as refine does.
   Pictures and tables in the selection are fine: only the text is read.
2. The text is cleaned for listening: Markdown and Logseq markup (`**bold**`, `[[page links]]`, `#tags`,
   `key:: value` properties, block references) is dropped, a link is read as its site's name, and every list item or
   heading gets a short pause.
3. It is cut into pieces of about a sentence. The first is made on its own, so the voice starts quickly; while it
   plays, the next ones are made ahead, two at once on the CPU (they share Kokoro's threads: about 30% more speech per
   second, no more processors), up to 30 seconds of speech ahead (60 on the GPU). While the PC is busy (its processors
   more than 85% in use) it makes one at a time and keeps only one ready, leaving room for the rest. Kokoro on the CPU
   uses at most half the logical processors.
4. Between pieces it plays the pauses you set. The voices put their own silence around every sentence (Kokoro about
   0.3 s before and 0.4-0.7 s after, a Windows voice up to 0.8 s after), so that is trimmed to 40 ms first. Then:

   | Setting (Settings > Read aloud > Show advanced) | Default | After |
   |---|---|---|
   | Pause after a sentence (`pause_sentence_ms`) | 300 ms | each sentence in a paragraph |
   | Pause after a list item or heading (`pause_item_ms`) | 600 ms | each bullet, numbered item, heading or table row |
   | Pause after a paragraph (`pause_paragraph_ms`) | 1000 ms | each paragraph |
   | Longer break every (`break_every`) / Longer break (`break_ms`) | 5 sentences / 1500 ms | every 5th sentence in a row within a paragraph, to take them in; a paragraph or list item starts the count again; 0 turns it off |

   A sentence split at a comma (very long ones) gets 120 ms between its parts. Changes apply at the next reading.
5. Nothing is saved to disk. The text and the sound of the last reading stay in memory until the app quits or you
   read something else, so **Read it again** replays the sound without running the model again (with the same voice
   and speed; up to about 23 minutes of speech is kept). The tray's Usage tab counts each reading (seconds of speech,
   the voice, the time it took to make), never the words; a replay counts nothing, since no model ran.

Good to know:

- **Not installed or half installed.** With read aloud on but its packages missing, the button says so and how to
  add it. If Kokoro's weights are missing or Kokoro fails to load, a Windows voice of the same language reads instead
  and the bubble says why. Reading never starts a download.
- **Voice typing first.** Starting to dictate stops a reading, so the microphone does not hear the voice. Read aloud
  waits while you dictate.
- **Refused on purpose,** as for refine: terminals (Ctrl+C there could stop the running program) and apps running as
  administrator.
- **Ctrl+Alt+S** splits the window in Word and opens Settings in JetBrains IDEs; while voice typing runs, it reads
  instead. Choose another **Read aloud hotkey** in the tray's Settings tab (restarts voice typing).
- **Limits.** Up to 20,000 characters at a time (`read_aloud.max_chars`); a longer selection is cut at a sentence and
  the bubble says so.
- **The tray.** The **Kokoro** row on the Overview tab shows read aloud (it runs Kokoro inside voice typing): Read
  aloud off, Not installed, Starts with voice typing, Ready, Loaded on the GPU or CPU, Reading, Paused, or Failed. Its
  **Hide speaker** / **Show speaker** button hides or shows the speaker button; it starts and stops with voice typing.
- **Settings.** The tray's Settings tab has a **Read aloud** group: on or off, hotkey, voice, speed, **Runs on** and
  the per-language switch; Show advanced has Esc and the Kokoro weights. Every setting is under `read_aloud:` in
  `machines/_defaults.yaml`. **Hide this button** in the speaker's menu keeps only the hotkey; **Show speaker** on the
  tray's **Kokoro** row, the tray menu's **Read aloud button (speaker)** item or **Show the read aloud button** in the
  mic button's menu brings it back.

### Refine a Logseq block from its right-click menu

Logseq can have the refine in its own right-click menu, through the plugin in `integrations\logseq-refine`. It refines
a whole block without selecting its text, with the same styles, model and refine history as the pencil. It needs
Logseq 2 (database graphs; tested with 2.0.2) and voice typing running, because the plugin hands the text to voice
typing on this PC.

Set it up once:

1. In the tray, **Overview > Features**, the **Logseq refine plugin** row under Voice typing: **Set up**. It builds
   the plugin (this needs Node.js, which the OpenClaw step installs; `winget install OpenJS.NodeJS.LTS` otherwise),
   adds the plugin's key `REFINE_BEARER` to `.env` and copies the key to the clipboard. Or run:

   ```bash
   uv run scripts/stack.py logseq-plugin
   ```

2. In Logseq, **Settings > Advanced**: turn on **Developer mode**.
3. Open **Plugins** (the **...** menu at the top right, or **Settings > Plugins**), click **Load unpacked plugin** and
   choose the folder `integrations\logseq-refine` inside the installed app (`%LOCALAPPDATA%\Programs\AgentStack`;
   the tray row names it), the one with `package.json`.
4. Open the plugin's settings (the gear on its card, **Refine with the local AI**) and paste the key into **Refine key**.
   **Copy key** on the tray row copies it again. Leave **Voice typing port** at 8790 unless you changed
   `ports.dictation`.

Use it: right-click a block's bullet (the dot left of the block).

- **Refine with Polish** (or whatever your default style is) rewrites the block in that style.
- **Refine with...** lists every style, your own from `refine.prompts` included. Up and Down move, Enter picks, Esc
  closes.
- **Put back the original (undo refine)** restores the block's text from before its newest refine. When you edited
  the block after the refine, those edits go too, and the message says so.
- In a block you are typing in, `/Refine this block` does the same as the first item.

A Logseq message says what happened: refined, no changes needed, or why your text was kept.

What it does, all on this PC:

1. It sends the block's text as you see it, with links and tags by name, to voice typing on 127.0.0.1, with the key.
2. Voice typing has the gateway's `refine.model` rewrite it, with the same instructions and checks as the pencil. Lines
   that look like properties (`key:: value`) are not sent and stay as they were. Page links, tags, block references,
   `{{embeds}}`, code and URLs must come back exactly as many times as they were; otherwise the suggestion is
   rejected and your text stays.
3. The plugin reads the block again. Only if it is unchanged does it ask voice typing to log the change, and only
   after that does it write the block. If you edited the block while the model worked, your edit stays, and the
   suggestion is logged as not replaced. So no block changes without an entry in the refine history.

The entries are in the same `.run\dictation\refine-log.jsonl`, with app **logseq** and the page and graph as the window.
**Refine history...** in the pencil's menu lists them next to the others, and **Copy original** works on them. To put a
block back, use **Put back the original** in the block's menu.

Good to know:

- **Only the block's own text** is refined, not its child blocks.
- **Menu labels** are set when the plugin starts. After you change the default style, or the **More styles in the
  right-click menu** setting (style ids separated by commas, for example `concise, grammar`), reload the plugin: turn
  it off and on in **Plugins**, or restart Logseq.
- **Messages and their fixes.** "Voice typing is not running": start **Voice typing** on the tray's Overview tab. "The
  refine key is missing or wrong": **Copy key** on the tray row, then paste it into the plugin's settings. "Kept your
  text: the model changed Logseq markup": the model changed a link or tag. Try again or try another style; the
  suggestion is in the history.
- **The key** lets a program refine text and add refine history entries, nothing else. Voice typing still refuses every
  request that comes from a web page. The plugin's requests come from Logseq itself.
  - Other Logseq plugins can read this plugin's settings, so they can get the key; install only plugins you trust.
    That is also why entries made from Logseq are undone only from Logseq, with **Put back the original**. The
    pencil's Revert never pastes them into another app.
  - **Copy key** keeps the key out of Windows' clipboard history, and the tray empties the clipboard a minute later
    unless you copied something else meanwhile.
- **Limits.** A block may have up to 8 stretches of text between property lines, and all of them together get
  `refine.timeout_s`. While you type in a block, a refine that comes back for it is not written; it is kept in the
  history.

## Working with the departments

There are six department agents: `app-dev`, `testing`, `security`, `devops`, `code-review` and `docs`.

**In Claude Code (your subscription)**

- Open this repository in Claude Code. The departments appear as subagents. Mention one by name: `@security review src/auth.py`.
- Run one department as the main agent: `claude --agent docs`.
- Skills: `/retro`, `/harden`, `/brainstorm`, `/why-routed`, `/ux-rules` to review a screen, page or flow against
  a researched catalog of UX rules (for example `/ux-rules scripts/tray.py`), and `/claude-security-audit` (see
  [Checking your Claude setup](#checking-your-claude-setup)).
- The orchestrator MCP server provides `delegate(department, task, tier)`, `get_job`, `cancel_job`, `list_departments` and
  `record_lesson`. Approve the server the first time Claude Code asks.

**In Claude Code on local models (profile B)**

```powershell
.\scripts\claude-local.ps1
```

This runs Claude Code against the gateway and uses a separate config folder (`~/.claude-local`), so it uses none of
your plan quota. Nobody has tried a full live session this way yet (2026-10-26).

**Other tools**

- OpenCode: `opencode.json` sets up the gateway as provider `litellm`.
- VS Code autocomplete: `config/continue/config.yaml` (Continue).
- Open WebUI: pick a department or model from the model list at the top of the chat, or type `@` in the input box
  to pick one for a single message. Writing "use Claude" in a message does not switch models: the message goes to the
  model you picked, and `local-primary` always answers locally. Only models the gateway offers appear in the list.

## Changing an agent or a model

To change the primary or small model, a context size, tracing or an Ollama option, use the tray's **Settings** tab.
For anything else:

1. Edit `agents/<id>.yaml`, `agents/_common.md` or `machines/<HOST>.yaml`. Never edit the generated files.
2. Regenerate the configs:

   ```powershell
   uv run scripts/stack.py build
   ```

3. Restart the gateway: in the tray, click **Stop** and then **Start** on the LiteLLM row.

## Your skills library

Skills you write in `~/.claude/skills` or in claude.ai are copied into `skills/` by the weekly `skills-sync`
scheduled task (set up in the installation manual, step 8). To run it by hand:

```powershell
uv run scripts/stack.py skills-sync --dry-run   # report only
uv run scripts/stack.py skills-sync             # copy new and changed skills
```

The report names each skill as:

- `added`: new, now copied into `skills/`.
- `updated`: changed at its source; the copy in `skills/` was replaced.
- `unchanged`: nothing to do.
- `orphaned`: gone from its source (deleted or renamed). The copy stays until you delete it in a commit.
- `skipped`: Anthropic's, proprietary, or listed under `exclude` in `skills/sync.yaml`.

Edit a skill at its source, not in `skills/`; the next sync overwrites the copy. The weekly task holds back any skill
whose new content looks personal and names it in its report. To keep it out for good, add its name to `exclude`.

## Claude's access to the stack

Claude Code uses two services the stack runs. The stack starts and stops them; Claude Code only connects:

- the **gateway** (port 4000), when you start Claude Code with `scripts/claude-local.ps1` (profile B, local models);
- the **agent tools** (the orchestrator, port 8765), through `.mcp.json` in this repository.

Claude Code connects with keys of its own: `LITELLM_CLAUDE_KEY` for the gateway and `ORCHESTRATOR_CLAUDE_BEARER` for
the agent tools. They sit in the stack's `.env` and in `.claude/settings.local.json` of your checkout and its
worktrees. Claude Code never gets the stack's own keys (`LITELLM_MASTER_KEY`, `ORCHESTRATOR_BEARER`), which Open
WebUI, OpenClaw, voice typing and the stack's scripts use. The Usage tab names a request made with Claude's key
**Claude Code**, whatever name the request gives itself.

**Block Claude** on the Overview's Claude card (or **Let Claude use the stack** in Settings, or
`uv run scripts/stack.py claude-access off`) makes both services refuse Claude's keys from the next request. The
gateway answers `403` with "Claude's access to the personal agent stack is turned off", and the agent tools answer
`401`, so Claude Code shows the orchestrator as failed. Nothing restarts, and the stack's own clients keep working.
**Allow Claude** (`claude-access on`) lets Claude back in the same way. Even while Claude is allowed, its gateway key
works only for model calls: admin pages, health checks, config and key routes refuse it.

What the switch cannot stop:

- Every program on this PC can connect to every local port. Claude Code runs commands as you, so it could read the
  stack's own keys from `.env` and use them, or turn the switch back on (`stack.py claude-access on`, or by editing
  the switch file or your machine profile). A separate Windows account for the stack would be the only real wall.
- Ollama (port 11434) and ComfyUI (port 8188) take no key at all.

Installing or updating the app from a checkout (`install.cmd`) gives Claude Code in that checkout and its worktrees
its own keys, in place of the stack's. To do it again by hand, run this in the checkout:

```
uv run scripts/stack.py claude-access connect
```

Claude Code sessions pick up new keys when they start again. `uv run scripts/stack.py claude-access` shows the
switch, whether the keys exist, and any settings file that still holds the stack's own keys.

## Checking your Claude setup

`/claude-security-audit` checks Claude Code and Claude Desktop on this computer for privacy and safety, and removes
your identity from what Claude writes. A weekly scheduled task runs it on Monday mornings; you can also run it any
time by asking Claude Code for it in this repository.

It looks at:

- **Versions:** whether your Claude Code installs (the command line, the VS Code extension and Claude Desktop's own
  copy) are behind, and whether a published advisory affects them.
- **Data leaving the computer:** telemetry, error reports, `/feedback` uploads and claude.ai connectors.
- **Retention:** how long conversation transcripts stay on this computer.
- **Access:** whether Claude can read credential files, and allow rules that let it run anything of a kind unasked.
- **Extensions:** MCP servers, plugins and hooks, and anything that changed since the last audit.
- **New settings:** what Claude Code's docs and changelog have added since the last audit.
- **Your identity:** your email, name or Windows user name in repositories, `CLAUDE.md`, Claude's memory, skills and
  scheduled tasks, and scripts that send an email address to web APIs.
- **Blocked sites:** which of the stack's [blocked sites](#blocked-sites) Claude Code's WebFetch can still reach,
  whether this PC uses protective DNS, and what no setting on this PC can filter.

What it does about them:

- **Settings:** it never changes them. The report gives the exact setting and file for each fix, and you apply it.
- **Identity:** it replaces your identity with placeholders such as `you@example.com`, `Your Name`, `%USERPROFILE%`
  and `%USERNAME%`. A scheduled run opens a pull request for this repository and fixes Claude's own files in place.
  Files with uncommitted changes and skills that hold personal data on purpose are left alone.
- **Reports:** each run writes one to `%LOCALAPPDATA%\claude-security-audit\reports\`, outside every repository.
  Nothing identifying goes into it.

What it cannot do: stop Claude Code or Claude Desktop from sending your prompts, files and account details to
Anthropic. Only managed settings, the sandbox (WSL2 on Windows) or the local-only profile B
(`scripts/claude-local.ps1`) enforce anything.

A standing rule in `~/.claude/CLAUDE.md` tells every session to keep your identity out of what it writes. Its text is
in `.claude/skills/claude-security-audit/references/identity.md`.

To set up the weekly run on another computer, create the scheduled task from
`.claude/skills/claude-security-audit/scheduled-task.md` in the Claude desktop app (**Scheduled tasks**, weekly,
Monday 09:30).

## Blocked sites

The stack keeps its web reader away from sites with security problems or that take data from you. Open WebUI is that
reader: its web search, the links you paste into a chat and its fetch tool. Results from a blocked site are dropped
before the model sees them, and its pages are not opened. It is on after install (the installer's **Blocked sites (web
filter)**), and the tray's **Settings > Blocked sites** changes it.

What it blocks, in this order:

1. **Your blocked sites**, one per line. A site covers its subdomains: `evil.com` also blocks `www.evil.com`.
2. **Request catchers and tunnels** (webhook.site, ngrok, interact.sh and 37 more). A page with hidden instructions can
   tell a model to fetch `https://<catcher>/?q=<your data>`; this list stops that kind of leak.
3. **People-search and data broker sites** (Spokeo, Whitepages and 36 more), so models do not gather personal data
   about people, you included, from search results.
4. **Phishing sites** from [Phishing Army](https://phishing.army/), about 124,000, downloaded and refreshed daily.
5. **Malware and scam sites** from Hagezi (about 190,000), off by default because it is large.

Lists 2 and 3 ship in `policy/web-filter.yaml`. Lists 4 and 5 are downloaded into `.run\webfilter` and refreshed every
24 hours. When a download fails, the last copy stays in use. **Never block** takes sites off the lists. A site whose
parent domain is blocked stays blocked, though, because Open WebUI has no exceptions. Downloaded lists may never block
a shared platform whole (Google Docs, GitHub Pages, Weebly and others listed under `keep:`); their phishing subdomains
stay blocked.

Open WebUI has two filters:

- **Web search:** up to 25,000 sites (Settings > Blocked sites > Advanced). Open WebUI compares every search result
  with every blocked site in turn. On the reference PC that takes 0.8 s per search at 25,000 sites with 5 results, and
  4 s at all 124,000 phishing sites. Your sites and the shipped lists always come first. The tray updates this filter
  every 10 minutes, without restarting Open WebUI.
- **Page fetches:** the first sites that fit in about 24,000 characters (about 1,200 sites). It is read when Open
  WebUI starts, so Apply restarts Open WebUI when it changes.

Check a site, or see where things stand:

```
uv run scripts/stack.py web-filter check example.com
uv run scripts/stack.py web-filter status
uv run scripts/stack.py web-filter refresh
```

### Claude Desktop, Claude Code and every other app

The stack cannot block anything in Claude Desktop or Claude Code: they talk to Anthropic directly, and the web search
in Claude's chats (and Claude Code's WebSearch) runs on Anthropic's servers. No setting on this PC can filter those;
only turning web search off for a chat does. What does work on this PC:

- **Protective DNS** blocks malware and phishing sites for every app, including Claude Desktop's browser, Claude in
  Chrome, computer use and `curl` in a terminal. Set Quad9 (`9.9.9.9`, `149.112.112.112`) or Cloudflare for Families
  (`1.1.1.2`, `1.0.0.2`) in **Windows Settings > Network & internet >** your connection **> DNS server assignment**.
  `web-filter status` and the installer say whether this PC uses one.
- **Claude Code's WebFetch** obeys deny rules. `uv run scripts/stack.py web-filter export` writes them to
  `.run\webfilter\claude-webfetch-deny.json`. Add its `permissions.deny` entries to `~/.claude/settings.json`, or to
  managed settings to make them binding. They stop WebFetch only, not `curl` in Bash.
- **Claude in Chrome** obeys Chrome's `URLBlocklist` policy. The same command writes
  `.run\webfilter\chrome-urlblocklist.reg` (your sites and the shipped lists, at most 1,000). Import it yourself,
  then check `chrome://policy`.
- **`/claude-security-audit`** reports which blocked sites Claude Code can still fetch and whether protective DNS is
  on ([Checking your Claude setup](#checking-your-claude-setup)). It never changes a setting.

## Seeing what happened

```powershell
uv run scripts/stack.py why-routed --last 20
```

This shows which model handled each recent request, and why.

```powershell
uv run scripts/stack.py retro -- --days 7
```

This writes a weekly report on cost and outcomes for each department. Then run `/retro` in Claude Code to propose
changes. A person reviews every change, and nothing merges on its own.

```powershell
uv run scripts/stack.py bench
```

This measures the primary model's speed in tokens per second. Compare the result with the benchmark table in
`memory/state.md`.

Traces are written to `traces/litellm/` (gateway), `traces/usage/` (models run outside the gateway: Whisper,
ComfyUI, direct Ollama calls) and `traces/claude/` (Claude Code hooks). The tray's **Usage** tab and `stack.py usage`
summarise the first two. Gateway traces also appear in Phoenix when Phoenix runs.
