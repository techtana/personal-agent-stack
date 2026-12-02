"""Tests for photo search's place in the stack (scripts/stacklib/photos.py and its hooks in profile, paths, services,
settings, install and stack.py). Nothing here installs, downloads, starts a service or reads the owner's photos.

Run with `uv run --with pytest pytest -q`.
"""
from __future__ import annotations

import json
import os
import sqlite3
import sys
import tempfile
import unittest
from dataclasses import asdict
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from stacklib import REPO, install, paths, photos, services, settings  # noqa: E402
from stacklib import profile as prof  # noqa: E402

_guards: list = []


def _refuse(*_a, **_k):
    raise AssertionError("a test reached a real install, self-test or service call; mock it inside the test")


def setUpModule():
    for name in ("install", "selftest"):
        g = mock.patch.object(photos, name, _refuse)
        g.start()
        _guards.append(g)


def tearDownModule():
    for g in _guards:
        g.stop()


def make_profile(tmp: str, data_dir: str = r"E:\photo-index", native: bool = True) -> dict:
    media = prof.resolve_media({}, {"root": r"D:\media", "hf_home": r"D:\huggingface"})
    defaults = prof.load_defaults()
    return {
        "name": "TEST",
        "ports": dict(defaults["ports"]),
        "services": {**defaults["services"], "photo_search": "native" if native else "off"},
        "observability": dict(defaults["observability"]),
        "media": media,
        "photo_search": prof.resolve_photo_search(defaults["photo_search"], {"data_dir": data_dir}, media),
        "agent_access": {"allowed_roots": [r"D:\media", r"D:\huggingface"]},
        "ollama_env": {"OLLAMA_KEEP_ALIVE": "4h", "OLLAMA_MODELS": r"D:\ollama\models"},
        "model_store": r"D:\ollama\models",
        "models": {"primary": "qwen3.5:9b", "primary_num_ctx": 32768, "primary_options": {}},
        "data_dir": Path(tmp) / ".run",
    }


class Profile(unittest.TestCase):
    def test_program_dir_defaults_below_media_root(self):
        p = make_profile(tempfile.gettempdir())
        self.assertEqual(p["photo_search"]["program_dir"], r"D:\media\photo-search")
        self.assertIn("exact_inliers", p["photo_search"]["thresholds"])

    def test_environment_variables_expand(self):
        with mock.patch.dict(os.environ, {"LOCALAPPDATA": r"C:\Users\x\AppData\Local"}):
            ps = prof.resolve_photo_search({}, {"data_dir": r"%LOCALAPPDATA%\photo-index"}, {})
        if os.name == "nt":
            self.assertEqual(ps["data_dir"], r"C:\Users\x\AppData\Local\photo-index")

    def test_machine_file_resolves(self):
        p = prof.resolve_profile()
        self.assertIn("photo_search", p)
        self.assertIn("photo_search", p["ports"])


class PathGuard(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def test_index_outside_the_agent_folders_passes(self):
        errors, _ = paths.check(make_profile(self.tmp, r"E:\photo-index"))
        self.assertEqual(errors, [])

    def test_index_inside_an_allowed_root_is_refused(self):
        errors, _ = paths.check(make_profile(self.tmp, r"D:\media\photo-index"))
        self.assertTrue(any("photo_search.data_dir" in e and "every folder agent sessions may use" in e for e in errors),
                        errors)

    def test_index_inside_the_stack_folder_is_refused(self):
        errors, _ = paths.check(make_profile(self.tmp, str(REPO / ".run" / "photo-index")))
        self.assertTrue(any("outside the Agent Stack folders" in e for e in errors), errors)

    def test_index_inside_a_source_checkout_is_refused(self):
        p = make_profile(self.tmp)
        with mock.patch.object(paths, "_source_checkouts", return_value=(r"C:\Code\personal-agent-stack",)):
            self.assertIn("outside the Agent Stack folders",
                          paths.private_index_problem(p, r"C:\Code\personal-agent-stack\photo-index"))
            self.assertEqual(paths.private_index_problem(p, r"E:\photo-index"), "")

    def test_relative_and_empty_folders_are_refused(self):
        p = make_profile(self.tmp)
        self.assertIn("full path", paths.private_index_problem(p, "photo-index"))
        self.assertIn("Choose a folder", paths.private_index_problem(p, "  "))

    def test_missing_index_folder_is_refused_when_switched_on(self):
        errors, _ = paths.check(make_profile(self.tmp, ""))
        self.assertTrue(any("Choose a folder for the private photo index" in e for e in errors), errors)

    def test_switched_off_and_unset_means_no_photo_checks(self):
        p = make_profile(self.tmp, "", native=False)
        self.assertEqual(paths.photo_index_errors(p), [])

    def test_program_folder_must_be_inside_the_allowed_roots(self):
        p = make_profile(self.tmp)
        p["photo_search"]["program_dir"] = r"F:\elsewhere"
        errors, _ = paths.check(p)
        self.assertTrue(any("photo_search.program_dir" in e for e in errors), errors)


class ServiceCommand(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def test_not_listed_until_installed(self):
        p = make_profile(self.tmp)
        with mock.patch.object(photos, "installed", return_value=False):
            self.assertIsNone(photos.service_command(p))

    def test_environment_has_no_secrets_and_runs_the_package(self):
        p = make_profile(self.tmp)
        with mock.patch.object(photos, "installed", return_value=True), \
                mock.patch.dict(os.environ, {"LITELLM_MASTER_KEY": "sk-secret", "ORCHESTRATOR_BEARER": "b", "SYSTEMROOT": r"C:\Windows"}):
            spec = photos.service_command(p)
        self.assertEqual(spec["cmd"][-3:], ["-m", "photosearch", "serve"])
        self.assertEqual(spec["cwd"], str(REPO))
        self.assertNotIn("LITELLM_MASTER_KEY", spec["env"])
        self.assertNotIn("ORCHESTRATOR_BEARER", spec["env"])
        self.assertEqual(spec["env"]["HF_HUB_OFFLINE"], "1")
        self.assertEqual(spec["env"]["PYTHONPATH"], str(REPO / "scripts"))   # for stacklib.usage_log
        self.assertIn("AGENT_STACK_USAGE_DIR", spec["env"])
        settings_json = json.loads(spec["env"]["PHOTO_SEARCH_SETTINGS"])
        self.assertEqual(settings_json["data_dir"], r"E:\photo-index")
        self.assertEqual(settings_json["open_webui_port"], 3000)
        self.assertIn(r"D:\huggingface", settings_json["exclude_paths"])
        self.assertNotIn("roots", settings_json)  # the owner's folders never travel through the profile

    def test_without_media_hf_home_the_saved_hf_home_reaches_the_service(self):
        # 2026-12-01: the installed app's profile had no media.hf_home, so the trimmed environment dropped HF_HOME and
        # the service looked for its models in the default cache.
        from stacklib import clients

        p = make_profile(self.tmp)
        p["media"]["hf_home"] = ""
        with mock.patch.object(photos, "installed", return_value=True), \
                mock.patch.object(clients, "user_env", return_value=r"D:\huggingface"):
            spec = photos.service_command(p)
        self.assertEqual(spec["env"]["HF_HOME"], r"D:\huggingface")
        self.assertEqual(json.loads(spec["env"]["PHOTO_SEARCH_SETTINGS"])["hf_home"], r"D:\huggingface")

    def test_registered_with_the_services(self):
        self.assertIn("photo_search", services.SERVICE_ORDER)
        self.assertLess(services.SERVICE_ORDER.index("photo_search"), services.SERVICE_ORDER.index("open_webui"))
        self.assertTrue(services.health_url(make_profile(self.tmp), "photo_search").endswith(":8190/healthz"))

    def test_client_cannot_search(self):
        with self.assertRaises(ValueError):
            photos.api(make_profile(self.tmp), "POST", "/v1/search", {"text": "x"})


class Summary(unittest.TestCase):
    def test_counts_and_letters_only(self):
        st = {"photos": 1200, "pending_now": 30, "files": {"failed": 2, "unsupported": 1}, "folders": 2,
              "volumes": [{"letter": "E", "online": False, "photos": 5}],
              "indexing": {"state": "indexing", "device": "cuda", "done": 10, "total": 30, "rate": 4.2}}
        s = photos.summary(st)
        self.assertIn("1,200 photos indexed", s)
        self.assertIn("not connected: E:", s)
        self.assertIn("indexing on cuda", s)
        self.assertEqual(photos.summary(None), "not running")


class Folders(unittest.TestCase):
    def test_round_trip_in_the_index_folder(self):
        with tempfile.TemporaryDirectory() as d:
            p = make_profile(d, data_dir=str(Path(d) / "idx"))
            with mock.patch.object(photos, "api", return_value=(200, {})) as call:
                photos.write_folders(p, [str(Path(d) / "pics")], ["Screenshots"])
                call.assert_called_once()
            self.assertEqual(photos.read_folders(p), ([str(Path(d) / "pics")], ["Screenshots"]))

    def test_refuses_relative_folders_and_the_index_itself(self):
        with tempfile.TemporaryDirectory() as d:
            p = make_profile(d, data_dir=str(Path(d) / "idx"))
            with mock.patch.object(photos, "api", return_value=(200, {})):
                with self.assertRaises(ValueError):
                    photos.write_folders(p, ["relative"], [])
                with self.assertRaises(ValueError):
                    photos.write_folders(p, [str(Path(d) / "idx" / "thumbs")], [])


class Provision(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.p = make_profile(self.tmp.name)
        db = Path(self.p["data_dir"]) / "open-webui" / "webui.db"
        db.parent.mkdir(parents=True)
        con = sqlite3.connect(db)
        con.execute("CREATE TABLE user (id TEXT PRIMARY KEY, role TEXT, created_at INTEGER)")
        con.execute("CREATE TABLE function (id TEXT PRIMARY KEY, user_id TEXT NOT NULL, name TEXT NOT NULL, type TEXT NOT NULL, "
                    "content TEXT NOT NULL, meta TEXT NOT NULL, valves TEXT, is_active INTEGER NOT NULL DEFAULT 0, "
                    "is_global INTEGER NOT NULL DEFAULT 0, created_at INTEGER NOT NULL, updated_at INTEGER NOT NULL)")
        con.execute('CREATE TABLE config ("key" TEXT PRIMARY KEY, value TEXT, updated_at INTEGER)')
        con.commit()
        con.close()
        self.db = db

    def tearDown(self):
        self.tmp.cleanup()

    def add_admin(self):
        con = sqlite3.connect(self.db)
        con.execute("INSERT INTO user VALUES ('u1', 'admin', 1)")
        con.commit()
        con.close()

    def test_no_admin_means_manual_steps(self):
        self.assertIn("no admin account", photos.provision_pipe(self.p))

    def test_installs_with_a_key_file_not_a_key_then_is_idempotent(self):
        self.add_admin()
        self.assertIn("installed the Photo search model", photos.provision_pipe(self.p))
        con = sqlite3.connect(self.db)
        valves, active = con.execute("SELECT valves, is_active FROM function WHERE id='photo_search'").fetchone()
        con.close()
        valves = json.loads(valves)
        self.assertTrue(valves["key_file"].endswith("keys.json"))
        self.assertNotIn("api", valves)
        self.assertEqual(active, 1)
        self.assertEqual(photos.pipe_state(self.p), "")
        self.assertIn("already up to date", photos.provision_pipe(self.p))
        self.assertEqual(len(list(self.db.parent.glob("webui.db.bak-*"))), 1)

    def test_warns_about_an_external_task_model(self):
        self.add_admin()
        con = sqlite3.connect(self.db)
        con.execute("INSERT INTO config VALUES ('task.model.external', '\"local-small\"', 1)")
        con.commit()
        con.close()
        self.assertIn("task.model.external", photos.provision_pipe(self.p))


class SettingsAndInstall(unittest.TestCase):
    def test_settings_read_the_photo_section(self):
        p = prof.resolve_profile()
        vals = settings.current_values(p)
        self.assertIn("photo_search.gpu", vals)
        self.assertIn("services.photo_search", vals)

    def test_photo_index_problems(self):
        p = make_profile(tempfile.gettempdir())
        self.assertEqual(install.photo_index_problem(p, r"E:\photo-index"), "")
        self.assertIn("outside the media folder", install.photo_index_problem(p, r"D:\media\idx"))
        self.assertIn("outside the Agent Stack folder", install.photo_index_problem(p, str(REPO / "idx")))

    def test_step_order_and_the_trays_install_steps(self):
        plan = install.Plan(model_store="D:\\m")
        self.assertEqual(install.Plan(**json.loads(json.dumps(asdict(plan)))), plan)
        ids = [sid for sid, _, _ in install.STEPS]
        self.assertEqual(ids.index("photos"), ids.index("media") + 1)
        self.assertEqual(install.FEATURE_STEPS["photos"], ["photos"])

    def test_step_runs_only_where_the_profile_turns_it_on(self):
        with self.assertRaises(install.Skip):
            install.step_photos(install.Plan(model_store="D:\\m"), make_profile(tempfile.gettempdir(), native=False),
                                lambda *a: None)

    def test_step_refuses_an_index_inside_an_agent_folder(self):
        p = make_profile(tempfile.gettempdir(), data_dir=r"D:\media\photo-index")
        with self.assertRaises(RuntimeError):
            install.step_photos(install.Plan(model_store="D:\\m"), p, lambda *a: None)

    def test_a_missing_index_folder_sends_the_tray_to_the_installer(self):
        p = make_profile(tempfile.gettempdir(), data_dir="")
        self.assertEqual(install.folder_missing(p, "photos"), "a folder for the private photo index")
        self.assertEqual(install.folder_missing(make_profile(tempfile.gettempdir()), "photos"), "")
        p["media"] = {}
        self.assertEqual(install.folder_missing(p, "photos"), "a media folder")
        with self.assertRaises(ValueError), mock.patch.object(install, "worker_running", return_value=False):
            install.start_feature(p, "photos", status={})


MACHINE = """name: TESTBOX
services:
  open_webui: native   # keep this comment
  photo_search: 'off'
"""


class SaveFeatures(unittest.TestCase):
    """The installer writes photo search's switch and its private index folder together, before setup starts."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.file = Path(tmp.name) / "TESTBOX.yaml"
        self.file.write_text(MACHINE, encoding="utf-8")
        patcher = mock.patch.object(install.prof, "machine_file", return_value=self.file)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.profile = {"name": "TESTBOX", "services": {"open_webui": "native", "photo_search": "off", "comfyui": "off",
                                                        "dictation": "off"},
                        "observability": {"phoenix": False}, "media": {"root": "D:\\media"}, "photo_search": {}}

    def test_switch_and_index_folder(self):
        from stacklib import features

        status = {f.id: features.Status(f.required, f.required, "x") for f in features.FEATURES}
        install.save_features(self.profile, {"chat", "photos"}, "D:\\media", status, photo_index="E:\\photo-index")
        import yaml

        doc = yaml.safe_load(self.file.read_text(encoding="utf-8"))
        self.assertEqual(doc["services"]["photo_search"], "native")
        self.assertEqual(doc["photo_search"]["data_dir"], "E:\\photo-index")
        self.assertIn("# keep this comment", self.file.read_text(encoding="utf-8"))

    def test_no_index_folder_without_the_feature(self):
        from stacklib import features

        status = {f.id: features.Status(f.required, f.required, "x") for f in features.FEATURES}
        install.save_features(self.profile, {"chat"}, "", status, photo_index="E:\\photo-index")
        self.assertNotIn("data_dir", self.file.read_text(encoding="utf-8"))


class Feature(unittest.TestCase):
    """Photo search in the installer's and the tray's feature catalog (stacklib/features.py)."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.p = make_profile(tmp.name, data_dir=str(self.tmp / "idx"))
        self.p["media"] = prof.resolve_media({}, {"root": str(self.tmp / "media"), "hf_home": str(self.tmp / "hf")})
        self.p["photo_search"] = prof.resolve_photo_search(prof.load_defaults()["photo_search"],
                                                           {"data_dir": str(self.tmp / "idx")}, self.p["media"])

    def fake_install(self, models: bool = True) -> None:
        venv = Path(self.p["photo_search"]["program_dir"]) / ".venv"
        (venv / ("Scripts" if os.name == "nt" else "bin")).mkdir(parents=True)
        (venv / ("Scripts/python.exe" if os.name == "nt" else "bin/python")).write_bytes(b"")
        (venv / "pyvenv.cfg").write_text("home = x\n", encoding="utf-8")
        if models:
            for repo, _rev in photos.models(self.p):
                d = self.tmp / "hf" / "hub" / f"models--{repo.replace('/', '--')}"
                (d / "refs").mkdir(parents=True)
                (d / "refs" / "main").write_text("a" * 40, encoding="utf-8")
                (d / "snapshots" / ("a" * 40)).mkdir(parents=True)
                # over storage.MIN_BYTES, so the Storage card lists it
                (d / "snapshots" / ("a" * 40) / "model.safetensors").write_bytes(b"x" * 1_100_000)

    def test_declared_with_open_webui_and_the_media_folder(self):
        from stacklib import features

        f = features.BY_ID["photos"]
        self.assertEqual(f.services, ("photo_search",))
        self.assertTrue(f.needs_media)
        self.assertIn("chat", features.with_requirements({"photos"}))
        self.assertFalse(features.RECOMMENDED["photos"](features.Hardware(vram_gb=24.0, ram_gb=64.0)))

    def test_estimate_never_holds_gpu_memory_next_to_chat(self):
        from stacklib import features

        e = features.estimate("photos", self.p, features.Hardware(gpu="RTX", vram_gb=12.0, desktop_vram_gb=1.0,
                                                                  ram_gb=32.0, threads=12))
        self.assertEqual(e.vram_gb, 0.0)
        self.assertGreater(e.vram_busy_gb, 1.0)
        self.assertGreater(e.disk_gb, 5.0)
        self.assertIn("idle", e.gpu)

    def test_status_follows_the_program_the_models_and_the_switch(self):
        from stacklib import features

        self.assertEqual(features._status_photos(self.p).state, "Not installed")
        self.fake_install(models=False)
        self.assertEqual(features._status_photos(self.p).state, "Models missing")
        shutil_rm = __import__("shutil").rmtree
        shutil_rm(Path(self.p["photo_search"]["program_dir"]))
        self.fake_install()
        self.assertTrue(photos.models_cached(self.p))
        s = features._status_photos(self.p)
        self.assertTrue(s.installed and s.on, s)
        self.p["services"]["photo_search"] = "off"
        self.assertEqual(features._status_photos(self.p).state, "Installed, off")

    def test_removal_deletes_the_program_and_models_and_keeps_the_index(self):
        from stacklib import features, uninstall

        self.fake_install()
        self.p["agent_access"]["allowed_roots"] = [str(self.tmp / "media"), str(self.tmp / "hf")]
        status = {f.id: features.Status(True, True, "Installed") for f in features.FEATURES}
        r = uninstall.plan(self.p, "photos", status)
        kinds = sorted(i.kind for i in r.deletes)
        self.assertEqual(kinds, ["hf", "hf", "venv"], r.deletes)
        self.assertTrue(any("private photo index" in k for k in r.keeps))
        self.assertFalse(any(str(self.tmp / "idx") == i.path for i in r.deletes))
        self.assertEqual(uninstall.SWITCH_SETTING["photos"], "services.photo_search")

    def test_storage_lists_the_program_the_models_and_the_index(self):
        from stacklib import storage

        self.fake_install()
        (self.tmp / "idx").mkdir()
        (self.tmp / "idx" / "catalog.sqlite").write_bytes(b"x" * 2_000_000)
        out: list = []
        storage._programs(self.p, out)
        storage._data(self.p, out)
        storage._hf_models(self.p, out, {})
        names = {e.name: e for e in out}
        self.assertIn("Private photo index (thumbnails, search data)", names)
        self.assertEqual(names["siglip2-so400m-patch14-384"].note, "photo search's model")


class PipeOff(unittest.TestCase):
    def test_removal_switches_the_pipe_off_after_a_backup(self):
        with tempfile.TemporaryDirectory() as d:
            p = make_profile(d)
            db = Path(p["data_dir"]) / "open-webui" / "webui.db"
            db.parent.mkdir(parents=True)
            con = sqlite3.connect(db)
            con.execute("CREATE TABLE function (id TEXT PRIMARY KEY, is_active INTEGER, updated_at INTEGER)")
            con.execute("INSERT INTO function VALUES ('photo_search', 1, 0)")
            con.commit()
            con.close()
            self.assertTrue(photos.deactivate_pipe(p))
            self.assertFalse(photos.deactivate_pipe(p))   # already off: nothing to do
            con = sqlite3.connect(db)
            self.assertEqual(con.execute("SELECT is_active FROM function").fetchone()[0], 0)
            con.close()
            self.assertEqual(len(list(db.parent.glob("webui.db.bak-*"))), 1)


class NoClaudeAccess(unittest.TestCase):
    """Owner decision P4: no Claude client can search."""

    def test_cli_has_no_search(self):
        import stack  # scripts/stack.py

        with self.assertRaises(SystemExit), mock.patch("sys.stderr"):
            stack.main(["photos", "search"])

    def test_mcp_config_lists_only_the_orchestrator(self):
        servers = json.loads((REPO / ".mcp.json").read_text(encoding="utf-8"))["mcpServers"]
        self.assertEqual(list(servers), ["orchestrator"])
        self.assertNotIn("8190", json.dumps(servers))

    def test_claude_settings_do_not_preallow_photo_commands(self):
        text = (REPO / ".claude" / "settings.json").read_text(encoding="utf-8")
        self.assertNotIn("stack.py photos", text)
        self.assertNotIn("8190", text)


if __name__ == "__main__":
    unittest.main()
