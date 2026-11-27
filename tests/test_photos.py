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
        self.assertTrue(any("inside agent_access.allowed_roots" in e for e in errors), errors)

    def test_index_inside_the_repository_is_refused(self):
        errors, _ = paths.check(make_profile(self.tmp, str(REPO / ".run" / "photo-index")))
        self.assertTrue(any("inside the repository" in e for e in errors), errors)

    def test_missing_index_folder_is_refused_when_switched_on(self):
        errors, _ = paths.check(make_profile(self.tmp, ""))
        self.assertTrue(any("data_dir is empty" in e for e in errors), errors)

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
        settings_json = json.loads(spec["env"]["PHOTO_SEARCH_SETTINGS"])
        self.assertEqual(settings_json["data_dir"], r"E:\photo-index")
        self.assertEqual(settings_json["open_webui_port"], 3000)
        self.assertIn(r"D:\huggingface", settings_json["exclude_paths"])
        self.assertNotIn("roots", settings_json)  # the owner's folders never travel through the profile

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

    def test_plan_round_trip_and_step_order(self):
        plan = install.Plan(model_store="D:\\m", setup_photos=True, photo_index="E:\\photo-index")
        self.assertEqual(install.Plan(**json.loads(json.dumps(asdict(plan)))), plan)
        ids = [sid for sid, _, _ in install.STEPS]
        self.assertEqual(ids.index("photos"), ids.index("media") + 1)

    def test_step_skips_when_not_chosen(self):
        with self.assertRaises(install.Skip):
            install.step_photos(install.Plan(model_store="D:\\m"), make_profile(tempfile.gettempdir()), lambda *a: None)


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
