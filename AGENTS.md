# AGENTS.md - personal-agent-stack

Private-first agent stack: Ollama on owned GPUs (or confidential cloud VMs), a LiteLLM gateway with a local privacy
gate, Open WebUI as the user surface, Claude Code as the owner's development tool, and a human-gated retrospective
that improves prompts and routing from traces. External model APIs are optional, explicit and gated
(`docs/plans/`). Stable instructions live here; mutable state
is in `memory/state.md`; durable lessons in `memory/lessons.md`; the design in `docs/ORCHESTRATOR-DESIGN.md`.

## Departments

`app-dev`, `testing`, `security`, `devops`, `code-review`, `docs`. Each is defined once in
`agents/<id>.yaml` and generated into every surface by `uv run scripts/stack.py build`:

- Claude Code: `.claude/agents/<id>.md` (mention `@<id>`, let Claude delegate, or `claude --agent <id>`).
- Gateway: model `<id>` (complexity router over private local deployments only), `<id>-local`. External models
  are off (`policy/privacy.yaml`); the build fails if a tier, fallback or default names a non-private deployment.
- OpenCode: `.opencode/agents/<id>.md`; Open WebUI: import `config/openwebui/<id>.json`.
- Orchestrator MCP (`.mcp.json`): `delegate(department, task, tier)` returns a job handle; `get_job`, `record_lesson`.

## Rules for agents working in this repo

1. Never edit generated files (`.claude/agents/*.md`, `.opencode/agents/*.md`, `config/openwebui/*.json`,
   `evals/*/promptfooconfig.yaml`, `evals/*/prompt.json`, `infrastructure/litellm/config.yaml`, `winget/*.winget`). Edit
   `agents/*.yaml`, `machines/*.yaml` or `agents/_common.md`, then run `uv run scripts/stack.py build`.
2. Hardware-dependent values (models, context sizes, Ollama env, ports) come from `machines/<HOST>.yaml`
   plus `machines/_defaults.yaml`. The profile is local: the installer (or `uv run scripts/stack.py doctor
   --write-profile`) writes it on each machine, git ignores it, and a worktree uses the main checkout's. Never commit it.
3. Never pass `temperature`, `top_p` or `top_k` to Anthropic models (HTTP 400 since 2026-10-21). Local
   deployments may set them under `local:` in the agent YAML.
4. Secrets live only in `.env` (gitignored) and `.claude/settings.local.json`. Claude Code gets keys of its own
   (`LITELLM_CLAUDE_KEY`, `ORCHESTRATOR_CLAUDE_BEARER`; `.mcp.json` reads the latter, a name Claude Code does not
   blank), never the stack's; the tray's Claude switch refuses them (`scripts/stacklib/claude_access.py`).
5. Work in bounded tasks with human checkpoints. Say `ESCALATE: <reason>` when stuck twice.
6. Append lessons as dated bullets to `memory/lessons.md` (or via the orchestrator `record_lesson` tool);
   never rewrite earlier bullets. Record measurements and open items in `memory/state.md`.
7. Python code runs through `uv run` (see `pyproject.toml`); gateway, Phoenix and Open WebUI are `uv tool`
   installs, not project dependencies. Keep scripts cross-platform (PowerShell + bash wrappers call Python).
8. Commit messages: conventional prefix (`feat:`, `fix:`, `docs:`, `retro:`), imperative, one topic.
9. Private first: never put an external model in a router tier, fallback, default, task or embedding alias; external
   models are explicit aliases behind the privacy gate (`docs/plans/SHARED-COMPONENTS.md` section 2). Do not build
   privacy skills, hooks or MCP add-ons for clients outside the privacy boundary (Claude Code profile A, Claude
   Desktop): they can only advise and would imply enforcement that does not exist. The exception is an audit that
   only reports and says plainly what it cannot enforce (`/claude-security-audit`).
10. The repository is public. Never write the owner's identity (a person's name, an email address, account IDs, a
   computer or account name, the OS user name in paths or prose), guesses about the owner or a secret into a
   tracked file, a commit message, a pull request, memory or a request. Write "the owner" and "the reference
   machine", and placeholders such as `machines/<HOST>.yaml`, `%USERPROFILE%` or `~` (or `C:\Users\<owner>`),
   `%USERNAME%`, `you@example.com` and `Your Name`. Values that differ per machine are set during install and stay
   in the local profile or `.env`. `tests/test_personal_info.py` fails when this machine's own names appear in a
   file git would publish (add other private words to `.personal-terms`); `/claude-security-audit` finds and
   replaces leftovers.
11. Everything the stack adds shows in the tray (`scripts/tray.py`). A new service gets its `LABELS` and `ROLES` row
   and a place in `services.SERVICE_ORDER`; a new profile section gets Settings entries (`stacklib/settings.py`) or
   a reason in `tests/test_tray_coverage.py`. Every model call is counted in the Usage tab: through the gateway with
   `User-Agent: agent-stack-<id>` (id in `stacklib/usage.py` COMPONENTS), or recorded with
   `stacklib.usage_log.record(<source>, ...)` (source in SOURCES); say in SERVICE_MODELS how a new service's model
   use is counted, and put use that cannot be counted yet in UNCOUNTED. `tests/test_tray_coverage.py` checks this. Every process the stack starts runs as `PAS-<Name>.exe`
   (`stacklib/procname.py` NAMES; start Python through `procname.named`); `tests/test_procname.py` checks services.
12. Photo search is for the owner in Open WebUI only (decision P4). Never read `photo_search.data_dir` (the private
   index: thumbnails, keys, folder list), the owner's photo folders or Open WebUI's chats; never call the photo
   service's search; never start an index over the owner's folders. Test with `stack.py photos selftest`, which
   uses generated pictures only. `config/openwebui/functions/*.py` are hand-written, not generated.

## Everyday commands

```
uv run scripts/stack.py tray                      # tray app: runs the services; window shows status, usage per model, settings
uv run scripts/stack.py status | up | down        # native services (phoenix, litellm, orchestrator, open_webui)
uv run scripts/stack.py tasks install|status|stop # edge mode: one Task Scheduler task per service (install: elevated)
uv run scripts/stack.py smoke                     # gateway + MCP end-to-end checks
uv run scripts/stack.py bench                     # tok/s and GPU/CPU split of the primary local model
uv run scripts/stack.py check                     # this PC (GPU, CPU, RAM, drives, Windows): which models and features are recommended
uv run scripts/stack.py why-routed --last 20      # routing decisions from traces
uv run scripts/stack.py usage --days 7            # every model the stack ran (the tray's Usage tab as text)
uv run scripts/stack.py retro --days 7            # retrospective report (then /retro in Claude Code)
uv run scripts/stack.py dictate install|start|transcribe f.wav  # voice typing in any app (Whisper, Parakeet or Canary-Qwen, Ctrl+Alt+D); refine selected text (Ctrl+Alt+R; style menu Ctrl+Alt+Shift+R)
uv run scripts/stack.py read-aloud install|voices|speak "text"  # optional: read selected text aloud (Kokoro on the CPU or Windows voices, Ctrl+Alt+S)
uv run scripts/stack.py photos status|selftest     # photo search: counts only; self-test on generated pictures
uv run scripts/stack.py logseq-plugin                  # Logseq refine plugin (integrations/logseq-refine): build it, copy its key
scripts/claude-local.ps1 | .sh                    # Claude Code on the local gateway (profile B)
```
