#!/usr/bin/env python3
"""personal-agent-stack CLI. Run with `uv run scripts/stack.py <command>` from PowerShell, Git Bash, WSL or Linux.

Commands
  doctor        detect hardware/tools/ports; --write-profile [--refresh] writes machines/<HOST>.yaml
  profile       print the resolved profile (hardware class, models, Ollama env, cloud on/off)
  build         regenerate .claude/agents, .opencode/agents, config/openwebui, evals, infrastructure/litellm/config.yaml,
                winget/configuration*.winget
  install       installer window: asks which features to install (with their load on this PC) and where models and
                Python tools go, then runs setup in the background (--no-gui asks in the terminal; --status shows the
                background run's progress). From a source checkout it first installs the app into its own folder
                (see deploy) and runs there; --here sets up inside the checkout instead (development)
  deploy        copy this checkout into the app folder (%LOCALAPPDATA%/Programs/AgentStack or AGENT_STACK_HOME) with
                its own .venv, .env, profile, logs and data; --launch opens the app's installer
  features      every feature: required or optional, installed and linked or not, and its disk, GPU, CPU and RAM load
                on this PC, then what the installed ones take together (--details for the reasoning)
  setup         profile + .env secrets + Ollama env + uv tools + build + settings.local.json (+ pull core models unless --no-pull)
  disks         measure each drive's read/write speed and say which drive should hold models, tools and caches
  check         check this PC (GPU, processor, memory, drives, Windows, microphone, languages) and say which models
                and features are recommended on it, which work and which are not recommended (--no-drives, --json)
  pull          pull the profile's models (--all includes the reviewer)
  up/down/status  manage native services: phoenix, litellm, orchestrator, open_webui
  bench         measure tok/s and GPU/CPU split for the primary (or --model) via Ollama
  smoke         end-to-end checks through LiteLLM and the orchestrator MCP
  claude-env    print the env for Claude Code profile B (--shell powershell|bash)
  claude-access whether Claude may use the stack with its own keys: status | on | off | connect (give Claude Code in
                this checkout and its worktrees its own keys instead of the stack's)
  why-routed    show recent gateway routing decisions
  retro         run scripts/retro.py (arguments pass through)
  skills-sync   copy new or changed personal skills into skills/ (--dry-run; rules in skills/sync.yaml)
  tasks         edge-mode supervision: install|remove|start|stop|status|xml one scheduled task per service
                (Windows Task Scheduler, --trigger startup|logon; systemd user units on Linux)
  run           run one service in the foreground and restart it when it exits (what each task runs)
  tray          background tray app: runs the services; its window shows status, usage per model and settings
                (--show, --foreground, --status, --stop, --install-startup, --remove-startup)
  dictate       voice typing in any app: install | run | start | stop | status | toggle | show | hide | reload |
                check | transcribe FILE.wav (the live pipeline on a recording, with the cleanup)
  logseq-plugin build the Logseq refine plugin (integrations/logseq-refine), add REFINE_BEARER to .env and copy it to
                the clipboard (--rebuild, --status)
  read-aloud    read selected text aloud (optional, in the voice typing app): install | off | voices |
                speak "TEXT" [--voice V --speed S --out F.wav] | read | stop
  photos        private photo search for Open WebUI: install [--index FOLDER] | provision | status | index [--rebuild] |
                pause | resume | retry | selftest. No search command: only Open WebUI's Photo search model can search,
                and the folders to index are chosen in the tray (they are personal paths)
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from stacklib import REPO, die, info, warn, which  # noqa: E402
from stacklib import agents_build, claude_env, litellm_build, ollama, services, smoke, tasks, traces, usage_log, winget_build  # noqa: E402
from stacklib import profile as prof  # noqa: E402


def cmd_doctor(a):
    det = prof.detect_hardware()
    defaults = prof.load_defaults()
    info(f"machine     : {prof.machine_name()}")
    for k in ("os", "cpu", "ram_gb", "ram_modules", "gpu", "vram_mib", "idle_vram_mib", "gpu_driver", "disk_free_gb"):
        info(f"  {k:<13}: {det.get(k)}")
    info(f"  class        : {prof.pick_class(defaults, det)}  (from machines/_defaults.yaml)")
    info("tools:")
    for t in ("ollama", "claude", "litellm", "phoenix", "open-webui", "uv", "node", "npx", "docker", "nvidia-smi"):
        info(f"  {t:<11}: {which(t) or '(missing)'}")
    try:
        p = prof.resolve_profile()
        info("services:")
        for r in services.status(p):
            info(f"  {r['service']:<13}: {'UP  ' if r['healthy'] else 'down'}  {r['url']}")
        info(f"external     : {'ON' if p['policy']['external']['enabled'] else 'OFF'} (policy/privacy.yaml)")
    except FileNotFoundError as e:
        warn(str(e))
    if a.write_profile:
        path = prof.write_profile(refresh=a.refresh)
        info(f"profile      : {path.relative_to(REPO)} {'(refreshed)' if a.refresh else '(created or kept)'}")


def cmd_profile(a):
    p = prof.resolve_profile(a.machine)
    p = {k: (str(v) if isinstance(v, Path) else v) for k, v in p.items() if k != "catalog"}
    print(json.dumps(p, indent=2))


def cmd_build(a):
    from stacklib import paths

    p = prof.resolve_profile(getattr(a, "machine", None))
    errors, warnings = paths.check(p)
    for w in warnings:
        warn(w)
    if errors:
        die("path guard: " + "; ".join(errors))
    agents_build.build_all(p)
    litellm_build.build(p)
    winget_build.build()
    info(f"build: machine={p['name']} class={p['hardware_class']} primary={p['models'].get('primary')} external={'on' if p['policy']['external']['enabled'] else 'off'}")


def cmd_setup(a):
    from stacklib import features, install

    _route_to_app(a, ["setup", *(["--no-pull"] if a.no_pull else []), *(["--no-restart"] if a.no_restart else []),
                      *(["--refresh"] if a.refresh else [])])

    path = prof.write_profile(refresh=a.refresh)
    info(f"profile: {path.relative_to(REPO)}")
    p = prof.resolve_profile()
    store = p["ollama_env"].get("OLLAMA_MODELS") or p["model_store"] or str(Path.home() / ".ollama" / "models")
    app_store = features.app_model_store()   # the Ollama app's Model location wins over OLLAMA_MODELS
    if app_store and Path(app_store) != Path(store):
        warn(f"the Ollama app's own Settings > Model location is {app_store}, so setup uses it instead of {store}")
        store = app_store
        install.save_paths(p, store)   # so the profile, OLLAMA_MODELS and the tray name the folder Ollama reads
    if not install.drive_present(store):
        die(f"the models folder {store} is on a drive that is not connected; run `uv run scripts/stack.py install` to choose another")
    behind = install.checkout_behind()
    if behind:
        warn(behind)
    plan = install.Plan(model_store=store, pull=not a.no_pull, restart_ollama=not a.no_restart)
    if not install.run(plan):
        die("setup finished with problems (see the failed steps above)")
    info("setup complete. Next: `uv run scripts/stack.py up` then `uv run scripts/stack.py smoke`.")


def _route_to_app(a, args: list[str]) -> bool:
    """From a source checkout, install or update the app in its own folder, then run `args` there; True when it
    did. The app keeps its own environment, settings, logs and data, so after this nothing it runs touches the
    checkout. `--here` keeps the old behaviour (everything inside this checkout), for working on the stack itself."""
    from stacklib import deploy

    if getattr(a, "here", False) or deploy.is_app():
        return False
    app = cmd_deploy(a)
    raise SystemExit(deploy.run_in_app(app, args))


def cmd_deploy(a):
    """Copy this checkout into the app folder (or update it there), with its own .venv and the checkout's data."""
    from stacklib import deploy, install

    if deploy.is_app():
        die("this folder is the installed app; run install.cmd (or `stack.py deploy`) from the source checkout to update it")
    behind = install.checkout_behind()
    if behind:
        warn(behind)
        if not getattr(a, "yes", False) and sys.stdin and sys.stdin.isatty():
            if not input("Install this older version anyway? [y/N]: ").strip().lower().startswith("y"):
                raise SystemExit(1)
    target = Path(a.to).expanduser() if getattr(a, "to", None) else deploy.default_app_dir()
    info(f"installing the app into {target} (its own environment, settings, logs and data; the source folder is "
         "not used after this)")
    try:
        app = deploy.deploy(REPO, target, behind=behind)
    except (ValueError, RuntimeError) as e:
        die(str(e))
    info(f"app ready in {app}")
    from stacklib import claude_access

    try:   # Claude Code here (and in this checkout's worktrees) uses Claude's own keys, which the tray can switch off
        for path, result in claude_access.connect(env_file=app / ".env"):
            (warn if result.startswith("failed") else info)(f"Claude Code's settings {path}: {result}")
    except Exception as e:  # noqa: BLE001 - the install goes on; `stack.py claude-access connect` can redo this
        warn(f"could not give Claude Code its own keys: {e}")
    if getattr(a, "launch", False):
        deploy.run_in_app(app, ["scripts/installer.py"], detached=True, env={"AGENT_STACK_HIDE_CONSOLE": "1"})
        info("the installer window opens from the app folder")
    return app


def cmd_install(a):
    from stacklib import install

    if a.worker:
        raise SystemExit(0 if install.run_worker(Path(a.worker)) else 1)
    if a.status and not a.here:
        from stacklib import deploy

        app = deploy.installed_app() if not deploy.is_app() else None
        if app:
            raise SystemExit(deploy.run_in_app(app, ["install", "--status"]))
    if not a.status:
        _route_to_app(a, ["install", *(["--no-gui"] if a.no_gui else [])])
    if a.status:
        state = install.read_state()
        info(install.summary(state))
        for s in state.get("steps", []):
            info(f"  {s['status']:<8} {s['title']}{': ' + s['detail'] if s['detail'] else ''}")
        return
    if not a.no_gui:
        try:
            import installer  # scripts/installer.py

            raise SystemExit(installer.main())
        except installer.NoDisplay as e:
            warn(f"no window available ({e}); asking in the terminal instead")
    install_in_terminal()


def print_features(d: dict, chosen: set[str]) -> None:
    """The installer's features table in a terminal: one line per feature, ticked when chosen."""
    from stacklib import features

    hw, status, est = d["hardware"], d["features"], d["estimates"]
    info(f"This PC: {hw.describe()}.")
    info(f"  {'':>6} {'Feature':<40} {'Status':<22} {'Disk GB':>7} {'GPU mem GB':>11} {'RAM GB':>11}  GPU work; CPU while busy")
    for n, f in enumerate(features.FEATURES, 1):
        c = features.cells(est[f.id], hw)
        state = "Required" if f.required else status[f.id].state
        info(f"  {n:>2} [{'x' if f.id in chosen else ' '}] {f.title:<40} {state:<22} {c['disk']:>7} {c['vram']:>11} "
             f"{c['ram']:>11}  {c['gpu']}; {c['cpu']}")


def print_findings(d: dict, chosen: set[str]) -> None:
    from stacklib import features

    installed = {fid for fid, s in d["features"].items() if s.installed}
    for finding in features.assess(chosen, d["estimates"], d["hardware"], installed):
        info(f"  {dict(ok='ok  ', warn='WARN', bad='BAD ').get(finding.level, finding.level)} {finding.text}")


def ask_features(d: dict) -> set[str] | None:
    """Which features, in the terminal. Required and installed-and-on features stay ticked; None means cancel."""
    from stacklib import features

    status = d["features"]
    chosen = {fid for fid, on in d["choice"].items() if on}
    fixed = {f.id for f in features.FEATURES if features.locked(f.id, status)}
    while True:
        print_features(d, chosen)
        optional = [str(n) for n, f in enumerate(features.FEATURES, 1) if f.id not in fixed]
        ticked = ",".join(str(n) for n, f in enumerate(features.FEATURES, 1) if f.id in chosen and f.id not in fixed)
        info("Required and installed features stay. `uv run scripts/stack.py features --details` explains each row.")
        ans = input(f"Optional features to install, by number ({', '.join(optional) or 'none left'}; Enter keeps "
                    f"{ticked or 'none'}; 0 for none): ").strip().lower()
        if ans:
            parts = [p for p in ans.replace(" ", ",").split(",") if p]
            bad = [p for p in parts if p not in ("0", "none")
                   and not (p.isdigit() and 1 <= int(p) <= len(features.FEATURES))]
            if bad:
                warn(f"{', '.join(map(repr, bad))}: give the numbers in the first column; nothing changed")
                continue
            chosen = fixed | {features.FEATURES[int(p) - 1].id for p in parts if p.isdigit() and p != "0"}
        info("Together on this PC:")
        print_findings(d, chosen)
        ans = input("Install this choice? [Y/n, or c to change it]: ").strip().lower()
        if ans in ("", "y", "yes"):
            return chosen
        if ans in ("n", "no"):
            info("cancelled; nothing was written or installed")
            return None


def install_in_terminal():
    """Terminal version of the installer window: same questions, same background worker."""
    import time

    from stacklib import install

    def ask_yes(q, default=True):
        ans = input(f"{q} [{'Y/n' if default else 'y/N'}]: ").strip().lower()
        return default if not ans else ans.startswith("y")

    if not install.worker_running():
        prof.write_profile()
        p = prof.resolve_profile()
        d = install.defaults(p)
        behind = install.checkout_behind()
        if behind:
            warn(behind)
            from stacklib import deploy

            # In the app the owner already answered when the source was copied (cmd_deploy).
            if not deploy.is_app() and not input("Install this older version anyway? [y/N]: ").strip().lower().startswith("y"):
                return
        from stacklib import syscheck

        check = syscheck.load(max_age_s=syscheck.REUSE_S)
        if check is None and ask_yes("Check this PC first (GPU, memory, drive speeds: a 256 MB test file per drive)?"):
            check = syscheck.run(p, lambda text, *_: info(f"  {text}") if text != "done" else None)
        if check is not None:
            for line in syscheck.lines(check, p):
                info(line)
        chosen = ask_features(d)
        if chosen is None:
            return
        if d["model_note"]:
            warn(d["model_note"])

        def ask_dir(label, default, need, models=False):
            """need(answer): the GB that folder needs, which can depend on whether it is the current one."""
            while True:
                ans = input(f"{label} [{default}]: ").strip().strip('"') or default
                chk = install.check_dir(ans, need(ans), models=models)
                info(f"  {chk.message}")
                if chk.ok:
                    return ans

        est, status = d["estimates"], d["features"]
        pull = ask_yes(f"Download models now ({', '.join(d['models'])}, about {d['models_gb']:.1f} GB)?")
        store = ask_dir("Models folder", d["model_store"], lambda ans: install.store_need_gb(d, p, ans, pull),
                        models=True)
        move = ""
        if d["move_from"] and Path(d["move_from"]) != Path(store):
            if ask_yes(f"Move the {d['move_gb']:.1f} GB of models already in {d['move_from']}?"):
                move = d["move_from"]
        tool_dir = ask_dir("Python tools folder", d["tool_dir"], lambda ans: install.tools_need_gb(
            chosen, est, status, moving=bool(d["tool_dir"]) and Path(ans) != Path(d["tool_dir"])))
        tool_dir = "" if d["tool_dir"] and Path(tool_dir) == Path(d["tool_dir"]) else tool_dir
        media_root = ""
        if install.needs_media(chosen):
            media_root = ask_dir("Media folder (ComfyUI, Whisper and their models; agent sessions and media tools may "
                                 "use only this folder)", d["media_root"],
                                 lambda ans: install.media_need_gb(chosen, est, status, install.media_moved(p, ans)))
        photo_index = ""
        if "photos" in install.chosen_with_required(chosen):
            while True:
                ans = input(f"Private photo index folder (thumbnails and search data; outside the media folder and every "
                            f"agent folder) [{d['photo_index']}]: ").strip().strip('"') or d["photo_index"]
                problem = install.photo_index_problem(p, ans, media_root)
                chk = install.check_dir(ans, install.PHOTO_INDEX_GB)
                info(f"  {problem or chk.message}")
                if not problem and chk.ok:
                    photo_index = ans
                    break
        plan = install.Plan(model_store=store, tool_dir=tool_dir, move_models_from=move,
                            install_ollama=d["ollama_missing"] and ask_yes("Ollama is not installed. Install it with winget?"),
                            pull=pull,
                            check_disks=ask_yes("Check how fast each drive is (writes a 256 MB test file per drive)?"),
                            setup_huggingface=ask_yes(f"Put the Hugging Face cache in {install.default_hf_home(store)} "
                                                      "and install the hf command?"),
                            media_root=media_root,
                            start_stack=ask_yes("Start the stack when setup finishes?"),
                            **install.feature_plan(chosen, d["features"]))
        install.save_paths(p, store)
        install.save_features(p, chosen, media_root, d["features"], photo_index=photo_index)
        install.spawn_worker(plan)
        info(f"setup runs in the background (log: {install.LOG_FILE.relative_to(REPO)}). Ctrl+C stops watching, not setup.")
    seen: dict[str, str] = {}
    try:
        while True:
            state = install.read_state()
            for s in state.get("steps", []):
                if seen.get(s["id"]) != s["status"] and s["status"] != "pending":
                    seen[s["id"]] = s["status"]
                    info(f"  {s['status']:<8} {s['title']}{': ' + s['detail'] if s['status'] != 'running' and s['detail'] else ''}")
            if state and state.get("status") != "running":
                info(install.summary(state))
                return
            time.sleep(1)
    except KeyboardInterrupt:
        info("stopped watching; `uv run scripts/stack.py install --status` shows progress")


def cmd_features(a):
    """What the installer's features page and the tray's Features card show, in a terminal."""
    from stacklib import features

    p = prof.resolve_profile()
    hw = features.hardware(p)
    status = features.statuses(p)
    loaded = ollama.ps(f"http://127.0.0.1:{p['ports']['ollama']}")   # the chat model's real GPU memory, when loaded
    d = {"hardware": hw, "features": status, "estimates": features.estimates(p, hw, loaded)}
    in_use = {f.id for f in features.FEATURES if features.locked(f.id, status)}
    print_features(d, in_use)
    info("")
    for f in features.FEATURES:
        s = status[f.id]
        info(f"{f.title}: {'required; ' if f.required else ''}{s.state.lower()}. {s.detail}")
        if a.details:
            info(f"    {f.summary} {features.detail_text(d['estimates'][f.id])}")
    info("")
    info("Installed and on, together on this PC:")
    print_findings(d, in_use)
    info("Add features with the installer (install.cmd, or Add features in the tray); turn them off in the tray's Settings.")


def cmd_disks(a):
    from stacklib import disks, install

    p = prof.resolve_profile()
    store = p["ollama_env"].get("OLLAMA_MODELS") or p["model_store"] or ""
    if not disks.is_admin():
        info("not running as administrator, so winsat cannot run; timing a 256 MB test file per drive instead")
    speeds = disks.measure_all(a.drives or None)
    for s in speeds:
        info(s.summary())
    warnings, suggestion = disks.advise(speeds, store, install.current_tool_dir(),
                                        install.pull_size_gb(p, install.models_to_pull(p)))
    for w in warnings + ([suggestion] if suggestion else []):
        warn(w)
    if not warnings and not suggestion:
        info(f"no slow drives; models in {store}")
    for line in disks.winsat_howto(speeds):
        info(line)


def cmd_check(a):
    """Check this PC and say which models and features are recommended on it (stacklib/syscheck.py); the installer's
    first page and setup's Check this PC step show the same."""
    from dataclasses import asdict

    from stacklib import disks, syscheck

    p = prof.resolve_profile()
    if not a.no_drives and not a.json:
        info("checking this PC" + ("" if disks.is_admin() else "; each drive is timed with a 256 MB test file "
                                                                  "(winsat needs administrator rights)"))
    say = (lambda text, *_: None) if a.json else (lambda text, *_: info(f"  {text}") if text != "done" else None)
    r = syscheck.run(p, say, drives=not a.no_drives)
    if a.json:
        print(json.dumps(asdict(r), indent=1))
        return
    for line in syscheck.lines(r, p):
        info(line)
    info(f"Checked in {r.seconds:.0f} s; the installer and the tray read the report from "
         f"{syscheck.CHECK_FILE.relative_to(REPO)}.")


def cmd_openclaw(a):
    from stacklib import clients

    p = prof.resolve_profile()
    if not a.check:
        try:
            info(clients.setup_openclaw(p, lambda m: info(m)))
        except (RuntimeError, OSError, ValueError, subprocess.TimeoutExpired) as e:
            die(f"OpenClaw setup failed: {e}")
    s = clients.openclaw(p["ports"]["litellm"])
    (info if s.level in ("ok", "off") else warn)(f"OpenClaw: {s.state}. {s.detail}")


def cmd_pull(a):
    p = prof.resolve_profile()
    m = p["models"]
    models = [m.get("fim"), m.get("embed"), m.get("small"), m.get("primary")] + ([m.get("reviewer")] if a.all else [])
    ollama.pull([x for x in models if x])


def cmd_up(a):
    p = prof.resolve_profile()
    usage_log.configure(p)
    usage_log.sync_switch(p)
    svcs = a.services or None
    services.start(p, svcs)
    names = svcs or [s for s in services.SERVICE_ORDER if s in services.commands(p)]
    st = services.wait_healthy(p, names, timeout=a.wait)
    for s, ok in st.items():
        info(f"{'healthy    ' if ok else 'NOT healthy'}  {s:<13} {services.health_url(p, s)}")
    if not a.no_warm:
        info("loading the primary model so the first request does not wait for it (--no-warm skips this)")
        info(ollama.warm_primary(p))


def cmd_down(a):
    services.stop(prof.resolve_profile(), a.services or None)


def cmd_status(a):
    for r in services.status(prof.resolve_profile()):
        info(f"{r['service']:<13} {'UP  ' if r['healthy'] else 'down'}  pid={str(r['pid'] or '-'):<7} {r['url']}")


def cmd_run(a):
    raise SystemExit(tasks.main_run(prof.resolve_profile(), a.service))


def cmd_tasks(a):
    p = prof.resolve_profile()
    names = a.services or None
    if a.action in ("install", "xml"):
        ok = tasks.install(p, names, a.trigger, write_only=a.action == "xml")
        raise SystemExit(0 if ok else 1)
    if a.action == "remove":
        tasks.remove(p, names)
    elif a.action == "start":
        tasks.start(p, names)
    elif a.action == "stop":
        tasks.stop(p, names)
    else:
        rows = tasks.status(p)
        if not rows:
            info("tasks: none registered (`stack.py tasks install` creates them)")
        for r in rows:
            info(f"{r['service']:<13} {'UP  ' if r['healthy'] else 'down'}  task={r['state']:<9} last={r['last_result']:<11} {r['trigger']}")


def cmd_bench(a):
    p = prof.resolve_profile()
    usage_log.configure(p)
    base = f"http://127.0.0.1:{p['ports']['ollama']}"
    m = p["models"]
    for model in a.model or [m.get("primary")]:
        if not model:
            die("no primary model in profile; pass --model")
        ctx = a.num_ctx or m["primary_num_ctx"] or 16384
        # Benchmark with the same load options the gateway uses for this model, unless overridden.
        opts = dict(m.get("primary_options") or {}) if model == m.get("primary") else dict(m.get("reviewer_options") or {}) if model == m.get("reviewer") else {}
        if a.use_mmap != "profile":
            opts["use_mmap"] = a.use_mmap == "true"
        info(f"bench: {model} num_ctx={ctx} options={opts} (loading may take minutes)")
        print(json.dumps(ollama.bench(base, model, ctx, num_predict=a.tokens, runs=a.runs, options=opts), indent=2))


def cmd_smoke(a):
    p = prof.resolve_profile()
    res = smoke.run_media(p) if a.media_only else smoke.run_photos(p) if a.photos_only else smoke.run(p, dept=a.dept, skip_mcp=a.skip_mcp)
    if a.media and not a.media_only:
        res += smoke.run_media(p)
    if a.photos and not a.photos_only:
        res += smoke.run_photos(p)
    failed = [r for r in res if not r["ok"]]
    info(f"smoke: {len(res) - len(failed)}/{len(res)} passed")
    raise SystemExit(1 if failed else 0)


def cmd_claude_env(a):
    p = prof.resolve_profile()
    claude_env.write_local_profile_settings(p)
    print(claude_env.render(claude_env.local_profile_env(p), a.shell))


def cmd_claude_access(a):
    """Claude's own keys and the switch that lets Claude use the gateway and the agent tools (stacklib/claude_access.py)."""
    from stacklib import claude_access, deploy
    from stacklib import settings as cfg

    app = None if a.here or deploy.is_app() else deploy.installed_app()
    if app and a.action in ("status", "on", "off"):
        # The installed app runs the services, keeps the profile and the switch file.
        info(f"claude-access: using the installed app in {app} (--here acts on this checkout's own stack)")
        raise SystemExit(deploy.run_in_app(app, ["claude-access", a.action]))
    p = prof.resolve_profile()
    if a.action in ("on", "off"):
        cfg.apply(p, {"claude_access.enabled": a.action == "on"}, log=info)
        p = prof.resolve_profile(p["name"])
    if a.action == "connect":
        before = claude_access.status(p)["keys"]
        for path, result in claude_access.connect():
            (warn if result.startswith("failed") else info)(f"{path}: {result}")
        info("Claude Code sessions pick up the new keys when they start again.")
        if not before:
            info("The gateway and the agent tools learn Claude's new keys when they start again (tray: Stop and Start).")
    st = claude_access.status(p)
    ports = p["ports"]
    info(f"Claude may use the stack: {'yes' if st['enabled'] else 'no'} (gateway port {ports['litellm']}, agent tools "
         f"port {ports['orchestrator']}; switch file {claude_access.switch_path(p)})")
    info(f"Claude's own keys in {claude_access.stack_env_file()}: {'set' if st['keys'] else 'missing (connect adds them)'}")
    info(f"Claude Code settings with Claude's own keys: {len(st['claude'])} of {st['checkouts']} checkout(s)")
    for path in st["stack"]:
        warn(f"{path} still gives Claude Code the stack's own keys; `stack.py claude-access connect` replaces them")
    info("Not covered: a program that reads the stack's own keys from .env, and Ollama and ComfyUI, which take no key.")


def cmd_why_routed(a):
    rows = traces.litellm_rows(days=a.days)
    print(traces.format_routed(rows[-a.last :]))


def cmd_usage(a):
    """The tray's Usage tab as text: every model the stack ran, gateway or not."""
    from stacklib import usage

    p = prof.resolve_profile()
    data = usage.summarize(a.days, {"model": "served", "alias": "alias", "client": "client"}[a.by])
    first = {"model": "Model", "alias": "Alias or service", "client": "Client"}[a.by]
    print(f"{first:<36}{'Requests':>9}{'Errors':>7}{'Input':>11}{'Output':>11}{'Avg time':>9}{'Speed':>12}"
          f"{'Overall':>12}{'Cost':>9}")

    def line(m: dict, indent: str) -> str:
        c = usage.cells(m)
        where = "" if m["location"] == "local" else f"  ({usage.LOCATION_NAMES[m['location']]})"
        cost = f"${m['cost']:.4f}" if m["cost"] else "-"
        return (f"{(indent + m['model'] + where)[:35]:<36}{m['requests']:>9,}{m['errors'] or '':>7}{c['input']:>11}"
                f"{c['output']:>11}{m['avg_latency_ms'] / 1000:>8.1f}s{c['speed']:>12}{c['overall']:>12}{cost:>9}")

    for m in data["models"]:
        print(line(m, ""))
        if a.clients:
            for c in m["clients"]:
                print(line(c, "    "))
    if not data["models"]:
        print("(no model was used in this period)")
    print()
    print(usage.breakdown_text(data["totals"], "All models"))
    for note in usage.uncounted(p):
        print(f"Not counted: {note}.")


def cmd_tray(a):
    from stacklib import deploy, startup

    app = None if a.here or deploy.is_app() else deploy.installed_app()
    if app:
        # The installed app owns the tray, the Start menu entry and the services; a second tray from this checkout
        # would fight it for the ports and point the shortcuts back here.
        flags = [f"--{k.replace('_', '-')}" for k in ("foreground", "status", "stop", "show", "install_startup", "remove_startup")
                 if getattr(a, k)]
        info(f"tray: using the installed app in {app} (--here runs this checkout's own tray)")
        raise SystemExit(deploy.run_in_app(app, ["tray", *flags]))
    if a.install_startup:
        info(f"tray: start at login enabled ({startup.install()})")
    if a.remove_startup:
        startup.remove()
        info("tray: start at login disabled")
    if a.stop:
        startup.stop_tray()
    elif a.status:
        startup.report()
    elif a.foreground:
        raise SystemExit(subprocess.run([sys.executable, str(startup.TRAY_SCRIPT)], cwd=REPO).returncode)
    elif not (a.install_startup or a.remove_startup):
        try:
            if lnk := startup.ensure_menu_shortcut():
                info(f"tray: Start menu entry {lnk}")
        except Exception as e:  # noqa: BLE001 - a missing shortcut must not stop the tray from starting
            warn(f"tray: could not create the Start menu entry: {e}")
        if startup.running_pid():
            if a.show:
                startup.request_show()
                info(f"tray: already running (pid {startup.running_pid()}); opening its window")
            else:
                info(f"tray: already running (pid {startup.running_pid()}); click its icon in the notification area")
            return
        state, msg = startup.launch_and_wait(show=a.show)
        if state == "failed":
            die(f"tray: {msg}")
        elif state == "running":
            warn(f"tray: {msg}")
        else:
            info(f"tray: {msg}; its icon is in the notification area (Windows: under the ^ hidden icons arrow)")


def cmd_skills_sync(a):
    from stacklib import skills_sync

    skills_sync.sync(dry_run=a.dry_run)


def cmd_media(a):
    from stacklib import media, paths

    p = prof.resolve_profile()
    if a.action == "check":
        errors, warnings = paths.check(p)
        for w in warnings:
            warn(w)
        for e in errors:
            print(f"ERROR {e}")
        info(f"comfyui installed: {media.comfyui_installed(p)}; missing models: "
             f"{[m.name for m in media.missing_models(p, p['media'].get('image_workflow') or 'z_image_turbo')] if p['media'].get('root') else 'n/a'}")
        raise SystemExit(1 if errors else 0)
    if a.action == "install":
        info(media.install_comfyui(p, info))
        info(media.install_models(p, p["media"].get("image_workflow") or "z_image_turbo", lambda d=None, f=None: info(d) if d else None))
    if a.action in ("install", "provision"):
        # Images through ComfyUI, document embeddings through the gateway, and the chat box's microphone through voice
        # typing's Whisper (all counted in the tray's Usage tab). One transaction, after one backup.
        embed = services.openwebui_embedding_settings(p)
        if not embed and p["models"].get("embed"):
            warn("LITELLM_MASTER_KEY is empty: Open WebUI's document embeddings stay on Ollama, outside the Usage tab")
        stt = {}
        if p["services"].get("dictation") == "native":
            from stacklib import dictation

            try:  # voice typing's own key for Open WebUI's requests, added to .env the first time
                stt = services.openwebui_stt_settings(p, dictation.ensure_api_key())
            except OSError as e:
                warn(f"could not add {dictation.KEY_NAME} to .env ({e}); Open WebUI's microphone stays on its own "
                     "Whisper, outside the Usage tab")
        keys = media.provision_openwebui(media.openwebui_db(p), {**embed, **stt, **media.image_settings(p)})
        # Open WebUI reads its speech-to-text rows on every request; the embedding function needs a restart.
        restart = [k for k in keys if not k.startswith("audio.stt.")]
        info(f"Open WebUI: {len(keys)} settings changed" + (
            "; restart it (`stack.py down open_webui` then `up open_webui`)" if restart
            else "; its microphone uses voice typing's Whisper from the next recording" if keys else ""))
    if a.action == "gpu":
        info(media.gpu_mode(p, a.mode))


def cmd_photos(a):
    """Photo search (stacklib/photos.py). There is no search action: only Open WebUI's Photo search model searches."""
    from stacklib import deploy, paths, photos

    app = None if a.here or deploy.is_app() else deploy.installed_app()
    if app:   # the installed app runs the service and keeps the profile, the keys and the index's settings
        if not (app / "photosearch").is_dir():
            die(f"the installed app in {app} has no photo search yet: run install.cmd from this checkout to update it "
                "(or pass --here to act on this checkout's own stack)")
        info(f"photos: using the installed app in {app} (--here acts on this checkout's own stack)")
        flags = [*(["--index", a.index] if a.index else []), *(["--rebuild"] if a.rebuild else []),
                 *(["--device", a.device] if a.device else [])]
        raise SystemExit(deploy.run_in_app(app, ["photos", a.action, *flags]))
    p = prof.resolve_profile()
    if a.action == "install":
        m = p.get("media") or {}
        if not m.get("root"):
            die("photo search installs below the media folder (media.root): choose one in the installer first")
        folder = a.index or str(photos.data_dir(p) or "")
        problem = paths.private_index_problem(p, folder, (m.get("root") or "", m.get("hf_home") or ""))
        if problem:
            die(f"{problem} Pass --index FOLDER (for example D:\\photo-index), or tick Photo search in the installer.")
        if folder != str(photos.data_dir(p) or "") or not photos.enabled(p):
            path = photos.save_settings(p, folder)
            info(f"photo search switched on in {path.name}, with its private index in {folder}")
            p = prof.resolve_profile(p["name"])
        errors, _ = paths.check(p)
        if errors:
            die("path guard: " + "; ".join(errors))
        info(photos.install(p, lambda d=None, f=None: info(d) if d else None))
        info(photos.provision_pipe(p))
        info("next: start Photo search in the tray (or `stack.py up photo_search`), then choose the folders to index on "
             "its Photos tab")
        return
    if a.action == "provision":
        info(photos.provision_pipe(p))
        return
    if a.action == "selftest":
        report = photos.selftest(p, a.device)
        for c in report.get("checks", []):
            info(f"{'PASS' if c['ok'] else 'FAIL'}  {c['name']}  {c.get('detail', '')}")
        if report.get("timings"):
            info(f"timings: {json.dumps(report['timings'])} on {report.get('device')}")
        raise SystemExit(0 if report.get("ok") else 1)
    if a.action == "status":
        info(photos.info_line(p))
        info(photos.summary(photos.status(p)))
        return
    action = "rebuild" if a.action == "index" and a.rebuild else {"index": "scan"}.get(a.action, a.action)
    ok, msg = photos.control(p, action)
    (info if ok else warn)(msg)
    raise SystemExit(0 if ok else 1)


def cmd_dictate(a):
    import os

    from stacklib import dictation, load_dotenv
    from stacklib.dictation import control

    p = prof.resolve_profile()
    port = int(p["ports"]["dictation"])
    if a.action == "install":
        info(dictation.install(p, info))
        if p["services"].get("dictation") != "native":
            from stacklib.yamledit import set_key

            path = prof.machine_file(p["name"])
            text = set_key(path.read_text(encoding="utf-8"), "services", "dictation", "native")
            path.write_text(text, encoding="utf-8", newline="\n")
            info(f"turned voice typing on in {path.name} (services.dictation: native); the tray starts it with the other services")
        info("start it now with `uv run scripts/stack.py dictate start` (or Start on its row in the tray)")
        return
    if a.action in ("start", "stop"):
        if a.action == "start" and p["services"].get("dictation") != "native":
            die("voice typing is off in the machine profile; run `uv run scripts/stack.py dictate install` first")
        problems = (services.start if a.action == "start" else services.stop)(p, ["dictation"])
        if problems.get("dictation"):
            die(problems["dictation"])
        if a.action == "start":
            ok = services.wait_healthy(p, ["dictation"], timeout=30)["dictation"]
            info("voice typing is running: press " + dictation.hotkey_label(p) + " or click the mic button" if ok
                 else "voice typing did not answer within 30 s; see .run/logs/dictation.log")
        return
    if a.action in ("status", "toggle", "show", "hide", "reload"):
        try:
            info(json.dumps(control.call(port, "health" if a.action == "status" else a.action), indent=2))
        except OSError:
            die(f"voice typing is not running (nothing answers on port {port})")
        return
    python = dictation.env_python(p, windowed=False)
    if not python.exists():
        die(f"voice typing is not installed ({python} is missing); run `uv run scripts/stack.py dictate install`")
    env = dictation.app_env(p, {**load_dotenv(), **os.environ})  # .env holds LITELLM_MASTER_KEY for the cleanup
    argv = [str(python), "-P", "-m", "stacklib.dictation", a.action]
    if a.action == "transcribe":
        if not a.file:
            die("transcribe needs a WAV file")
        argv.append(str(Path(a.file).resolve()))
        argv += [x for opt, val in (("--style", a.style), ("--mode", a.mode), ("--language", a.language),
                                    ("--device", a.device), ("--vocabulary", a.vocabulary), ("--model", a.model))
                 if val for x in (opt, val)]
    raise SystemExit(subprocess.run(argv, cwd=REPO, env=env).returncode)


def cmd_read_aloud(a):
    """Read aloud, an optional part of the voice typing app: install it (espeak-ng, comtypes, Kokoro's voices) and turn
    it on, turn it off, list the voices, speak text the way it would, or read the selection in the running app."""
    import os

    from stacklib import dictation, load_dotenv
    from stacklib.dictation import control
    from stacklib.yamledit import set_key

    p = prof.resolve_profile()
    path = prof.machine_file(p["name"])
    enabled = bool((p.get("read_aloud") or {}).get("enabled"))
    restart = ("restart voice typing for the speaker button and hotkey: Stop and Start its row in the tray, or "
               "`uv run scripts/stack.py dictate stop` then `start`")
    if a.action in ("install", "off"):
        if a.action == "install":
            if not dictation.installed(p):
                die("read aloud runs in the voice typing app, which is not installed: run "
                    "`uv run scripts/stack.py dictate install` first")
            info(dictation.install_read_aloud(p, info))
        want = a.action == "install"
        if enabled != want:
            text = set_key(path.read_text(encoding="utf-8"), "read_aloud", "enabled", want)
            path.write_text(text, encoding="utf-8", newline="\n")
            info(f"turned read aloud {'on' if want else 'off'} in {path.name} (read_aloud.enabled: {str(want).lower()})")
        if p["services"].get("dictation") == "native":
            info(restart)
        return
    if a.action in ("read", "stop"):
        try:
            info(json.dumps(control.call(int(p["ports"]["dictation"]), "read" if a.action == "read" else "read_stop")))
        except OSError:
            die("voice typing is not running")
        return
    python = dictation.env_python(p, windowed=False)
    if not python.exists():
        die("voice typing is not installed; run `uv run scripts/stack.py dictate install`, then `read-aloud install`")
    argv = [str(python), "-P", "-m", "stacklib.dictation", "speak"]
    if a.action == "voices":
        argv.append("--list")
    else:
        if not a.text:
            die('speak needs the text: stack.py read-aloud speak "Hello there"')
        argv.append(a.text)
        argv += [x for opt, val in (("--voice", a.voice), ("--speed", a.speed), ("--out", a.out)) if val
                 for x in (opt, str(val))]
    env = dictation.app_env(p, {**load_dotenv(), **os.environ})
    raise SystemExit(subprocess.run(argv, cwd=REPO, env=env).returncode)


def cmd_logseq_plugin(a):
    from stacklib import logseq_plugin

    if a.status:
        s = logseq_plugin.status()
        (info if s.level in ("ok", "off") else warn)(f"Logseq refine plugin: {s.state}. {s.detail}")
        return
    try:
        info(logseq_plugin.setup(info, rebuild=a.rebuild)[0])
    except (RuntimeError, OSError, subprocess.TimeoutExpired) as e:
        die(f"Logseq plugin setup failed: {e}")


def cmd_whisper(a):
    """Recordings for Claude Desktop are no longer set up (the stack keeps no ties to closed-source apps); this only
    takes the server out of Claude Desktop's config. Remove on the tray's Features card also deletes its files."""
    from stacklib import whisper

    info(whisper.unregister_desktop())


def cmd_web_filter(a):
    """Blocked sites (stacklib/webfilter.py): what is blocked and where, download the lists, write Open WebUI's web
    search filter, check one site, or export what the stack cannot enforce (the Claude security audit's list, Claude
    Code WebFetch deny rules, a Chrome URLBlocklist file)."""
    from stacklib import webfilter

    p = prof.resolve_profile()
    if a.action == "check":
        if not a.site:
            die("name a site: `stack.py web-filter check example.com`")
        info(webfilter.check(p, a.site))
        return
    if a.action in ("refresh", "sync"):
        results = webfilter.maintain(p, force=a.action == "refresh")
        for r in results:
            (info if r.ok else warn)(r.text)
        if not results:
            info("nothing to download or change")
    if a.action == "export":
        out = webfilter.export(p)
        sites = webfilter.short_list(p)
        if "audit" in out:
            info(f"Claude security audit's list: {out['audit']} ({len(sites)} sites)")
        else:
            info("the web filter is off: no list for the Claude security audit")
        info(f"Claude Code WebFetch deny rules: {out['claude']}")
        info("  add its permissions.deny entries to ~/.claude/settings.json (or managed settings, to make them "
             "binding). They stop Claude Code's WebFetch only: Claude's web search runs on Anthropic's servers.")
        if "chrome" in out:
            info(f"Chrome URLBlocklist (Claude in Chrome): {out['chrome']}")
            info("  import it yourself (double-click, or `reg import`), then check chrome://policy. It changes a "
                 "browser policy, so the stack does not import it.")
    pl = webfilter.plan(p)
    info(f"Blocked sites: {webfilter.summary(p)}")
    if pl.on and a.action == "status":
        for sid, n in pl.counts.items():
            name = "Your own sites" if sid == webfilter.OWN else webfilter.by_id()[sid].title
            m = webfilter.meta(p, sid)
            when = ""
            if m.get("fetched_at"):
                import time as _t

                when = f", downloaded {_t.strftime('%Y-%m-%d %H:%M', _t.localtime(float(m['fetched_at'])))}"
            err = f" (last try failed: {m['last_error']})" if m.get("last_error") else ""
            info(f"  {name}: {n:,} sites{when}{err}")
        info(f"DNS: {webfilter.dns_text()}")


def cmd_retro(a):
    rest = [x for x in a.rest if x != "--"]
    raise SystemExit(subprocess.run([sys.executable, str(REPO / "scripts" / "retro.py"), *rest], cwd=REPO).returncode)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="stack.py", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("doctor"); s.add_argument("--write-profile", action="store_true"); s.add_argument("--refresh", action="store_true"); s.set_defaults(f=cmd_doctor)
    s = sub.add_parser("profile"); s.add_argument("--machine"); s.set_defaults(f=cmd_profile)
    s = sub.add_parser("build"); s.add_argument("--machine"); s.set_defaults(f=cmd_build)
    s = sub.add_parser("setup"); s.add_argument("--no-pull", action="store_true"); s.add_argument("--no-restart", action="store_true"); s.add_argument("--refresh", action="store_true")
    s.add_argument("--here", action="store_true", help="set up inside this checkout instead of the app folder (development)")
    s.add_argument("--yes", action="store_true"); s.add_argument("--to"); s.set_defaults(f=cmd_setup)
    s = sub.add_parser("install", help="ask where models and tools go, then run setup in the background")
    s.add_argument("--no-gui", action="store_true"); s.add_argument("--status", action="store_true")
    s.add_argument("--worker", help=argparse.SUPPRESS)
    s.add_argument("--here", action="store_true", help="set up inside this checkout instead of the app folder (development)")
    s.add_argument("--yes", action="store_true", help="install even when the checkout is behind origin")
    s.add_argument("--to", help="app folder (default: %%LOCALAPPDATA%%/Programs/AgentStack, or AGENT_STACK_HOME)")
    s.set_defaults(f=cmd_install)
    s = sub.add_parser("deploy", help="install or update the app in its own folder from this checkout (install.cmd runs this)")
    s.add_argument("--to", help="app folder (default: %%LOCALAPPDATA%%/Programs/AgentStack, or AGENT_STACK_HOME)")
    s.add_argument("--launch", action="store_true", help="open the app's installer window afterwards")
    s.add_argument("--yes", action="store_true", help="install even when the checkout is behind origin")
    s.set_defaults(f=cmd_deploy)
    s = sub.add_parser("features", help="each feature: required or optional, installed or not, and its load on this PC")
    s.add_argument("--details", action="store_true", help="also print what each feature does and where its figures come from")
    s.set_defaults(f=cmd_features)
    s = sub.add_parser("check", help="check this PC and say which models and features are recommended on it")
    s.add_argument("--no-drives", action="store_true", help="skip the drive speed test (writes 256 MB per drive)")
    s.add_argument("--json", action="store_true", help="print the report as JSON")
    s.set_defaults(f=cmd_check)
    s = sub.add_parser("disks", help="measure drive speeds and suggest where models, tools and caches go")
    s.add_argument("drives", nargs="*", help="drive roots such as C:\\ D:\\ (default: every local drive)"); s.set_defaults(f=cmd_disks)
    s = sub.add_parser("openclaw", help="make the gateway OpenClaw's only model endpoint (onboards it if needed)")
    s.add_argument("--check", action="store_true", help="only report where OpenClaw's models point"); s.set_defaults(f=cmd_openclaw)
    s = sub.add_parser("pull"); s.add_argument("--all", action="store_true"); s.set_defaults(f=cmd_pull)
    s = sub.add_parser("up"); s.add_argument("services", nargs="*"); s.add_argument("--wait", type=float, default=150)
    s.add_argument("--no-warm", action="store_true", help="do not load the primary model after starting"); s.set_defaults(f=cmd_up)
    s = sub.add_parser("down"); s.add_argument("services", nargs="*"); s.set_defaults(f=cmd_down)
    s = sub.add_parser("status"); s.set_defaults(f=cmd_status)
    s = sub.add_parser("run"); s.add_argument("service", choices=services.SERVICE_ORDER); s.set_defaults(f=cmd_run)
    s = sub.add_parser("tasks"); s.add_argument("action", choices=["install", "remove", "start", "stop", "status", "xml"])
    s.add_argument("services", nargs="*"); s.add_argument("--trigger", choices=["startup", "logon"], default="startup"); s.set_defaults(f=cmd_tasks)
    s = sub.add_parser("bench"); s.add_argument("--model", action="append"); s.add_argument("--num-ctx", type=int); s.add_argument("--tokens", type=int, default=256); s.add_argument("--runs", type=int, default=1); s.add_argument("--use-mmap", choices=["profile", "true", "false"], default="profile"); s.set_defaults(f=cmd_bench)
    s = sub.add_parser("smoke"); s.add_argument("--dept", default="docs"); s.add_argument("--skip-mcp", action="store_true")
    s.add_argument("--media", action="store_true", help="also make a small image through ComfyUI")
    s.add_argument("--media-only", action="store_true", help="only the media checks")
    s.add_argument("--photos", action="store_true", help="also check photo search (generated pictures only)")
    s.add_argument("--photos-only", action="store_true", help="only the photo-search checks"); s.set_defaults(f=cmd_smoke)
    s = sub.add_parser("claude-env"); s.add_argument("--shell", choices=["powershell", "bash"], default="bash"); s.set_defaults(f=cmd_claude_env)
    s = sub.add_parser("why-routed"); s.add_argument("--last", type=int, default=10); s.add_argument("--days", type=int, default=7); s.set_defaults(f=cmd_why_routed)
    s = sub.add_parser("usage", help="every model the stack ran (gateway, Whisper, ComfyUI, direct Ollama): the tray's Usage tab as text")
    s.add_argument("--days", type=int, default=7); s.add_argument("--by", choices=["model", "alias", "client"], default="model")
    s.add_argument("--clients", action="store_true", help="also list each row's clients (aliases with --by client)"); s.set_defaults(f=cmd_usage)
    s = sub.add_parser("skills-sync", help="copy new or changed personal skills into skills/ (rules: skills/sync.yaml)")
    s.add_argument("--dry-run", action="store_true"); s.set_defaults(f=cmd_skills_sync)
    s = sub.add_parser("media", help="ComfyUI and media models under media.root: check, install, provision (Open WebUI's image, embedding and microphone settings), gpu chat|media")
    s.add_argument("action", choices=["check", "install", "provision", "gpu"]); s.add_argument("mode", nargs="?", choices=["chat", "media"])
    s.set_defaults(f=cmd_media)
    s = sub.add_parser("photos", help="private photo search for Open WebUI: install, provision, status, index, pause, resume, retry, selftest")
    s.add_argument("action", choices=["install", "provision", "status", "index", "pause", "resume", "retry", "selftest"])
    s.add_argument("--rebuild", action="store_true", help="index: forget every vector and index again (after a model change)")
    s.add_argument("--device", choices=["cpu", "cuda"], help="selftest: force the device")
    s.add_argument("--index", help="install: the private index folder (outside the media folder and every agent folder)")
    s.add_argument("--here", action="store_true", help="act on this checkout's own stack even when the app is installed")
    s.set_defaults(f=cmd_photos)
    s = sub.add_parser("dictate", help="voice typing in any app: install, run, start/stop, status, transcribe a WAV")
    s.add_argument("action", choices=["install", "run", "start", "stop", "status", "toggle", "show", "hide", "reload", "check", "transcribe"])
    s.add_argument("file", nargs="?"); s.add_argument("--style", choices=["verbatim", "clean", "concise"])
    s.add_argument("--mode", choices=["polish", "live"]); s.add_argument("--language"); s.add_argument("--device", choices=["auto", "cuda", "cpu"])
    s.add_argument("--vocabulary"); s.add_argument("--model", help="a speech model for transcribe (dictation.model by default)")
    s.set_defaults(f=cmd_dictate)
    s = sub.add_parser("logseq-plugin", help="build the Logseq refine plugin, add REFINE_BEARER to .env and copy it to the clipboard")
    s.add_argument("--rebuild", action="store_true"); s.add_argument("--status", action="store_true"); s.set_defaults(f=cmd_logseq_plugin)
    s = sub.add_parser("read-aloud", help="read selected text aloud (optional, in the voice typing app): install, off, "
                                          "voices, speak TEXT, read, stop")
    s.add_argument("action", choices=["install", "off", "voices", "speak", "read", "stop"]); s.add_argument("text", nargs="?")
    s.add_argument("--voice"); s.add_argument("--speed", type=float); s.add_argument("--out", help="speak: write a WAV file")
    s.set_defaults(f=cmd_read_aloud)
    s = sub.add_parser("whisper", help="take the old recordings server out of Claude Desktop's config (no longer set up)")
    s.add_argument("action", choices=["unregister"]); s.set_defaults(f=cmd_whisper)
    s = sub.add_parser("claude-access", help="whether Claude may use the gateway and the agent tools with its own keys")
    s.add_argument("action", nargs="?", default="status", choices=["status", "on", "off", "connect"])
    s.add_argument("--here", action="store_true", help="act on this checkout's own stack even when the app is installed")
    s.set_defaults(f=cmd_claude_access)
    s = sub.add_parser("web-filter", help="blocked sites in Open WebUI: status, refresh (download the lists), sync, "
                                          "check <site>, export (the audit's list, Claude Code rules, Chrome policy)")
    s.add_argument("action", nargs="?", default="status", choices=["status", "refresh", "sync", "check", "export"])
    s.add_argument("site", nargs="?")
    s.set_defaults(f=cmd_web_filter)
    s = sub.add_parser("retro"); s.add_argument("rest", nargs=argparse.REMAINDER); s.set_defaults(f=cmd_retro)
    s = sub.add_parser("tray", help="background tray app that runs the services and shows their status")
    s.add_argument("--foreground", action="store_true"); s.add_argument("--status", action="store_true"); s.add_argument("--stop", action="store_true")
    s.add_argument("--show", action="store_true", help="open the tray window (also when the tray is already running)")
    s.add_argument("--install-startup", action="store_true"); s.add_argument("--remove-startup", action="store_true")
    s.add_argument("--here", action="store_true", help="run this checkout's own tray even when the app is installed (development)")
    s.set_defaults(f=cmd_tray)
    a = ap.parse_args(argv)
    a.f(a)


if __name__ == "__main__":
    main()
