"""Tests for choosing features in the installer: the profile switches it writes (install.save_features), the plan it
starts (install.feature_plan), the space each folder needs, opening the window from the tray, and
the installer window's two pages (scripts/installer.py) built hidden.

Run with `uv run --with pytest python -m pytest -q tests/test_installer_features.py`.
"""
from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import yaml

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts"))
sys.path.insert(0, str(REPO / "tests"))
from stacklib import features, install, syscheck, uninstall  # noqa: E402
from stacklib import profile as prof  # noqa: E402
from test_features import hw, make_profile  # noqa: E402

S = features.Status
MACHINE = """# header comment
name: TESTBOX
model_store: 'D:\\ollama\\models'     # models live on D:

services:
  comfyui: 'off'   # keep this comment

agent_access:
  allowed_roots: []
"""

_guards: list = []


def _refuse(*_a, **_k):
    raise AssertionError("a test reached a real installer action; mock it inside the test")


def setUpModule():
    # Nothing here may start setup, write the real machine profile, or change Claude Desktop's config.
    from stacklib import whisper

    for target, name in ((install, "spawn_worker"), (install, "save_paths"), (prof, "write_profile"),
                         (whisper, "unregister_desktop"), (uninstall, "remove"), (uninstall, "remove_model")):
        g = mock.patch.object(target, name, _refuse)
        g.start()
        _guards.append(g)


def tearDownModule():
    for g in _guards:
        g.stop()


def statuses(**over) -> dict[str, features.Status]:
    """Everything required installed, every optional feature not installed, unless over says otherwise."""
    out = {f.id: S(True, True, "Installed") if f.required else S(False, False, "Not installed", level="off")
           for f in features.FEATURES}
    out.update(over)
    return out


class Temp(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)


class SaveFeatures(Temp):
    def setUp(self):
        super().setUp()
        self.file = self.tmp / "TESTBOX.yaml"
        self.file.write_text(MACHINE, encoding="utf-8")
        patcher = mock.patch.object(install.prof, "machine_file", return_value=self.file)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.profile = {"name": "TESTBOX", "services": {"open_webui": "native", "comfyui": "off", "dictation": "off",
                                                        "photo_search": "off"},
                        "observability": {"phoenix": True}, "media": {"hf_home": "E:\\hf"}}

    def saved(self) -> dict:
        return yaml.safe_load(self.file.read_text(encoding="utf-8"))

    def test_writes_only_what_changes_and_keeps_comments(self):
        install.save_features(self.profile, {"voice_typing"}, status=statuses())
        doc, text = self.saved(), self.file.read_text(encoding="utf-8")
        self.assertEqual(doc["services"], {"comfyui": "off", "open_webui": "off", "dictation": "native"})
        self.assertIs(doc["observability"]["phoenix"], False)
        self.assertNotIn("media", doc)   # no feature that needs the media folder
        self.assertIn("# keep this comment", text)
        self.assertIn("# models live on D:", text)

    def test_never_turns_off_an_installed_feature_that_is_on(self):
        install.save_features(self.profile, set(), status=statuses(chat=S(True, True, "Installed"),
                                                                    tracing=S(True, True, "Installed")))
        doc = self.saved()
        self.assertNotIn("open_webui", doc["services"])   # stays native: unchanged, so not written
        self.assertNotIn("observability", doc)

    def test_media_folder_for_images(self):
        install.save_features(self.profile, {"chat", "tracing", "images"}, "F:\\media", statuses())
        doc = self.saved()
        self.assertEqual(doc["services"]["comfyui"], "native")
        self.assertEqual(doc["media"]["root"], "F:\\media")
        self.assertEqual(doc["agent_access"]["allowed_roots"], ["F:\\media", "E:\\hf"])

    def test_media_folder_is_ignored_without_a_feature_that_needs_it(self):
        install.save_features(self.profile, {"chat", "tracing", "voice_typing"}, "F:\\media", statuses())
        self.assertNotIn("media", self.saved())

    def test_nothing_to_change(self):
        self.assertIsNone(install.save_features(self.profile, {"chat", "tracing"}, status=statuses()))
        self.assertEqual(self.file.read_text(encoding="utf-8"), MACHINE)

    def test_a_feature_whose_check_failed_keeps_its_switch(self):
        # `uv tool dir` failed: Open WebUI and Phoenix are unknown. Unticking them must not turn a working one off.
        unknown = S(False, True, features.NOT_CHECKED, "uv did not answer", "warn")
        self.assertIsNone(install.save_features(self.profile, set(), status=statuses(chat=unknown, tracing=unknown)))
        self.assertEqual(self.file.read_text(encoding="utf-8"), MACHINE)


class OptionEdits(unittest.TestCase):
    def setUp(self):
        self.p = make_profile(Path("S"))
        self.p["models"].update(primary_options={})

    def test_a_new_moe_chat_model_maps_its_experts_and_keeps_tiers_apart(self):
        out = install.option_edits(self.p, {"models"}, {("models", "primary"): "qwen3.6:35b-a3b-coding",
                                                        ("models", "primary_num_ctx"): "32768"})
        self.assertEqual(out, {("models", "primary"): "qwen3.6:35b-a3b-coding",
                               ("models", "primary_options"): {"use_mmap": True}})

    def test_a_new_context_follows_the_small_model_when_it_is_the_same_model(self):
        out = install.option_edits(self.p, {"models"}, {("models", "primary_num_ctx"): "16384"})
        self.assertEqual(out, {("models", "primary_num_ctx"): 16384, ("models", "small_num_ctx"): 16384})

    def test_only_chosen_features_and_changed_values(self):
        opts = {("dictation", "model"): "small", ("media", "image_steps"): "8", ("models", "primary"): "qwen3.5:9b"}
        self.assertEqual(install.option_edits(self.p, {"models", "images"}, opts), {})   # voice typing not chosen
        self.assertEqual(install.option_edits(self.p, {"voice_typing"}, opts), {("dictation", "model"): "small"})

    def test_saved_into_the_machine_file(self):
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "TESTBOX.yaml"
            f.write_text(MACHINE, encoding="utf-8")
            with mock.patch.object(install.prof, "machine_file", return_value=f):
                install.save_features({**self.p, "media": {}}, {"chat", "tracing", "voice_typing"},
                                      status=statuses(), options={("dictation", "hotkey"): "pause"})
            doc = yaml.safe_load(f.read_text(encoding="utf-8"))
        self.assertEqual(doc["dictation"], {"hotkey": "pause"})


class PlanAndSpace(Temp):
    def test_feature_plan(self):
        plan = install.feature_plan({"images", "openclaw"}, statuses(openclaw=S(True, False, "Not set up", level="warn")))
        self.assertEqual(plan, {"setup_media": True, "install_openclaw": False, "setup_openclaw": True})
        plan = install.feature_plan({"recordings", "openclaw"}, statuses())   # recordings: no longer set up
        self.assertEqual(plan, {"setup_media": False, "install_openclaw": True, "setup_openclaw": True})
        self.assertLessEqual(set(plan), set(vars(install.Plan(model_store="x"))))   # every key is a Plan field

    def test_space_each_folder_needs(self):
        with mock.patch.object(features, "_whisper_cached", return_value=False):
            est = features.estimates(make_profile(self.tmp), hw())
        status = statuses(gateway=S(True, True, "Installed"))
        self.assertAlmostEqual(install.tools_need_gb({"chat", "tracing"}, est, status), 1.9 + 0.5)
        self.assertAlmostEqual(install.tools_need_gb({"chat"}, est, status, moving=True), 0.6 + 1.9)
        self.assertEqual(install.tools_need_gb(set(), est, status), 0.1)
        self.assertAlmostEqual(install.media_need_gb({"images", "recordings", "voice_typing"}, est, status),
                               16.8 + 0.3 + 1.6)   # recordings is no longer installed, so it needs no room
        self.assertAlmostEqual(install.media_need_gb({"images"}, est, statuses(images=S(True, True, "Installed"))), 0.1)
        self.assertTrue(install.needs_media({"images"}))
        self.assertFalse(install.needs_media({"voice_typing", "chat"}))
        # A new media folder gets everything again, installed or not, even what is only partly there in the old one.
        self.assertAlmostEqual(install.media_need_gb({"images"}, est, statuses(images=S(True, True, "Installed")),
                                                     moved=True), 16.8)
        partly = {**est, "images": features.Estimate(disk_gb=16.8, todo_gb=6.2)}   # ComfyUI there, a model missing
        model_missing = statuses(images=S(False, True, "Model missing", level="warn"))
        self.assertAlmostEqual(install.media_need_gb({"images"}, partly, model_missing), 6.2)
        self.assertAlmostEqual(install.media_need_gb({"images"}, partly, model_missing, moved=True), 16.8)
        self.assertTrue(install.media_moved({"media": {"root": "D:\\media"}}, "E:\\media"))
        self.assertFalse(install.media_moved({"media": {"root": "D:\\media"}}, "D:\\media"))
        self.assertFalse(install.media_moved({"media": {}}, "E:\\media"))   # no folder yet: nothing installed to move

    def test_space_the_models_folder_needs(self):
        p = make_profile(self.tmp / "models")
        with mock.patch.object(features, "_whisper_cached", return_value=False):
            est = features.estimates(p, hw())
        d = {"estimates": est, "models_gb": 7.9, "move_gb": 3.0}
        here = str(self.tmp / "models")
        self.assertEqual(install.store_need_gb(d, p, here, pull=True), 7.9)   # nothing pulled yet
        self.assertEqual(install.store_need_gb(d, p, here, pull=False), 0.1)
        for m in features.models_to_pull(p):
            path = features.manifest_path(here, m)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("{}", encoding="utf-8")
        est = features.estimates(p, hw())
        d["estimates"] = est
        self.assertEqual(install.store_need_gb(d, p, here, pull=True), 0.1)    # all there already
        elsewhere = str(self.tmp / "other")
        self.assertEqual(install.store_need_gb(d, p, elsewhere, pull=True), 7.9)
        self.assertEqual(install.store_need_gb(d, p, "Z:\\models", pull=True, move_from=here), 7.9 + 3.0)


class LaunchWindow(unittest.TestCase):
    def test_opens_the_installer_in_its_own_process(self):
        with mock.patch.object(install.subprocess, "Popen", return_value=mock.Mock(pid=4321)) as popen:
            self.assertEqual(install.launch_window(), 4321)
        cmd, kwargs = popen.call_args.args[0], popen.call_args.kwargs
        self.assertEqual(Path(cmd[1]), REPO / "scripts" / "installer.py")
        self.assertEqual(kwargs["env"]["AGENT_STACK_HIDE_CONSOLE"], "1")
        self.assertEqual(Path(kwargs["cwd"]), REPO)
        if os.name == "nt":
            self.assertEqual(kwargs["creationflags"], install.services.WINDOWS_FLAGS)

    @unittest.skipUnless(os.name == "nt", "job breakaway is Windows only")
    def test_retries_inside_the_job_when_breakaway_is_refused(self):
        calls = []

        def popen(cmd, **kwargs):
            calls.append(kwargs["creationflags"])
            if len(calls) == 1:
                raise PermissionError("breakaway refused")
            return mock.Mock(pid=7)

        with mock.patch.object(install.subprocess, "Popen", side_effect=popen):
            self.assertEqual(install.launch_window(), 7)
        self.assertFalse(calls[1] & install.services.CREATE_BREAKAWAY_FROM_JOB)


def _tk():
    try:
        import tkinter as tk

        root = tk.Tk()
    except Exception:  # noqa: BLE001 - no Tk or no display
        return None
    root.withdraw()
    return root


class InstallerWindow(Temp):
    """The real window, never shown: page 1 (features), page 2 (folders), Install."""

    def setUp(self):
        super().setUp()
        self.root = _tk()
        if self.root is None:
            self.skipTest("Tk cannot open a window here")
        self.addCleanup(self.root.destroy)
        import tkinter as tk
        from tkinter import filedialog, ttk

        import installer
        self.profile = make_profile(self.tmp / "models")
        self.status = statuses(
            chat=S(True, True, "Installed"),                                   # locked
            tracing=S(True, False, "Installed, off", level="off"),             # off on purpose: stays unticked
            openclaw=S(True, False, "Bypasses the gateway", level="warn"),     # offered the fix: ticked
        )
        h = hw()
        with mock.patch.object(features, "_whisper_cached", return_value=False):
            est = features.estimates(self.profile, h)
        self.d = {"model_store": str(self.tmp / "models"), "model_note": "", "move_from": "", "move_gb": 0.0,
                  "tool_dir": str(self.tmp / "tools"), "tools_missing": [], "ollama_missing": False,
                  "openclaw_installed": True, "openclaw_state": "Bypasses the gateway",
                  "models": features.models_to_pull(self.profile), "models_gb": 7.9,
                  "media_root": str(self.tmp / "media"), "media_installed": False, "hardware": h,
                  "features": self.status, "estimates": est, "choice": features.initial_choice(self.status, h),
                  "options": features.current_options(self.profile)}
        self.calls = {"save_paths": mock.Mock(), "save_features": mock.Mock(), "spawn_worker": mock.Mock(return_value=1)}
        patches = [
            mock.patch.object(install, "worker_running", return_value=False),
            mock.patch.object(install, "defaults", return_value=self.d),
            mock.patch.object(install, "checkout_behind", return_value=""),
            mock.patch.object(install, "check_dir", return_value=install.PathCheck(True, "fine", 100.0)),
            mock.patch.object(install, "read_state", return_value={"status": "running", "steps": []}),
            mock.patch.object(prof, "write_profile", return_value=None),
            mock.patch.object(prof, "resolve_profile", return_value=self.profile),
            mock.patch.object(uninstall, "model_rows", return_value=[]),   # not this PC's Ollama
            # Not this PC's hardware or drives: no saved report, and a check that never runs the real probes.
            mock.patch.object(syscheck, "load", return_value=None),
            mock.patch.object(syscheck, "run", return_value=syscheck.Report()),
            mock.patch.object(install, "explicit_options", return_value=set()),
            *[mock.patch.object(install, name, m) for name, m in self.calls.items()],
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        self.app = installer.Installer(self.root, tk, ttk, filedialog)

    def summary(self) -> str:
        return " | ".join(w.cget("text") for w in self.app.summary_box.winfo_children() if len(w.cget("text")) > 2)

    def test_required_and_installed_features_cannot_be_unticked(self):
        boxes = self.app.feature_boxes
        for fid in ("models", "gateway", "chat"):
            self.assertTrue(boxes[fid].instate(["disabled"]), fid)
            self.assertTrue(self.app.feature_vars[fid].get(), fid)
        for fid in ("tracing", "web_filter", "images", "voice_typing", "openclaw"):
            self.assertFalse(boxes[fid].instate(["disabled"]), fid)
        self.assertNotIn("recordings", boxes)   # no longer offered, and nothing of it here: not listed
        ticked = {fid for fid, v in self.app.feature_vars.items() if v.get()}
        self.assertEqual(ticked, {"models", "gateway", "chat", "web_filter", "images", "openclaw"})

    def test_the_summary_follows_the_ticks(self):
        self.assertIn("An image needs about 10.5 GB", self.summary())
        self.assertNotIn("voice typing 1.2", self.summary())
        self.app.feature_vars["voice_typing"].set(True)
        self.app.feature_vars["images"].set(False)
        self.app.update_summary()
        self.assertIn("voice typing 1.2", self.summary())
        self.assertNotIn("An image", self.summary())

    def test_read_aloud_comes_with_voice_typing(self):
        """Read aloud runs in the voice typing app: ticking it ticks voice typing, unticking voice typing unticks it."""
        v = self.app.feature_vars
        self.assertFalse(self.app.feature_boxes["read_aloud"].instate(["disabled"]))
        self.assertFalse(v["read_aloud"].get())
        v["read_aloud"].set(True)
        self.app.feature_ticked("read_aloud")
        self.assertTrue(v["voice_typing"].get())
        v["voice_typing"].set(False)
        self.app.feature_ticked("voice_typing")
        self.assertFalse(v["read_aloud"].get())

    def test_the_detail_box_explains_a_row(self):
        self.app.show_detail("openclaw")
        text = self.app.detail.cget("text")
        self.assertIn("Bypasses the gateway", text)
        self.assertIn("Tick it to make the gateway its only model provider", text)
        self.app.show_detail("chat")
        self.assertIn("To turn it off, use Settings in the tray", self.app.detail.cget("text"))

    def test_media_folder_only_for_features_that_need_it_and_back_keeps_the_ticks(self):
        self.app.show_folders()
        self.assertIsNotNone(self.app.media_msg)   # images are ticked
        self.app.show_features()
        self.app.feature_vars["images"].set(False)
        self.app.feature_vars["voice_typing"].set(True)
        self.app.show_folders()
        self.assertIsNone(self.app.media_msg)
        self.app.show_features()
        self.assertTrue(self.app.feature_vars["voice_typing"].get())
        self.assertFalse(self.app.feature_vars["images"].get())

    def test_moving_models_is_offered_only_for_another_folder(self):
        self.d["move_from"], self.d["move_gb"] = self.d["model_store"], 7.8
        self.app.show_folders()
        self.assertFalse(self.app.move_box.winfo_ismapped() or self.app.move_box.grid_info())
        self.app.store.set(str(self.tmp / "elsewhere"))
        self.assertTrue(self.app.move_box.grid_info())

    def test_choosing_a_model_changes_the_estimates_and_is_saved(self):
        box = self.app.option_boxes[("models", "primary")]
        moe = next(n for n in box.cget("values") if n.startswith("qwen3.6:35b-a3b-coding"))
        self.assertEqual(self.app.cell_labels["models"]["vram"].cget("text"), "5.7")
        box.set(moe)
        box.event_generate("<<ComboboxSelected>>")
        self.assertEqual(self.app.cell_labels["models"]["vram"].cget("text"), "8.7")   # the MoE measured at 32k
        self.assertIn("chat model 8.7", self.summary())
        self.assertEqual(self.app.options()[("models", "primary")], "qwen3.6:35b-a3b-coding")
        self.app.show_folders()
        self.app.on_install()
        options = self.calls["save_features"].call_args.args[4]
        self.assertEqual(options[("models", "primary")], "qwen3.6:35b-a3b-coding")

    def test_the_folders_page_says_what_install_will_do(self):
        self.app.show_folders()
        text = self.app.plan_label.cget("text")
        self.assertIn(f"Installs {features.BY_ID['web_filter'].short}, {features.BY_ID['images'].short}.", text)
        self.assertIn("Starts the stack", text)
        self.app.start.set(False)
        self.app.validate()
        self.assertIn("Leaves the stack stopped", self.app.plan_label.cget("text"))
        self.assertEqual(str(self.app.install_btn.cget("style")), "Accent.TButton")   # the page's one primary action

    def test_progress_bar_covers_the_whole_run(self):
        steps = [{"id": f"s{i}", "title": f"Step {i}", "status": st, "detail": "", "fraction": fr}
                 for i, (st, fr) in enumerate((("done", None), ("running", 0.5), ("pending", None), ("pending", None)))]
        install.read_state.return_value = {"status": "running", "steps": steps}
        self.app.show_progress()
        self.assertAlmostEqual(float(self.app.bar["value"]), 1.5 / 4)
        self.assertIn("Step 2 of 4: Step 1", self.app.bar_text.cget("text"))
        self.assertIn("50%", self.app.bar_text.cget("text"))
        steps[1].update(status="failed", fraction=None)
        install.read_state.return_value = {"status": "failed", "steps": steps}
        self.app.poll()
        self.assertTrue(self.app.retry_btn.winfo_manager())
        self.assertEqual(str(self.app.retry_btn.cget("style")), "Accent.TButton")   # run again is the next step

    def test_a_long_step_list_scrolls_and_keeps_the_buttons_on_screen(self):
        """Long step details pushed the log and Close below a 1080-pixel screen's edge with no way to scroll."""
        long = "a detail that wraps over several lines in the step list; " * 6
        steps = [{"id": f"s{i}", "title": f"Step {i}", "status": "done", "detail": long, "fraction": None}
                 for i in range(18)]
        install.read_state.return_value = {"status": "done", "steps": steps}
        with mock.patch.object(self.root, "winfo_screenheight", return_value=700):
            self.app.show_progress()
            for _ in range(4):
                self.root.update()   # <Configure> events size the steps box
        canvas = self.app.canvas
        self.assertLessEqual(self.root.winfo_reqheight(), 700 - 60)   # the window fits, title bar and taskbar too
        self.assertLess(canvas.winfo_reqheight(), float(str(canvas.cget("scrollregion")).split()[3]))
        canvas.event_generate("<MouseWheel>", delta=-120, when="now")
        self.assertGreater(canvas.yview()[0], 0)   # the wheel scrolls the steps
        top = canvas.yview()[0]
        self.app.log.event_generate("<MouseWheel>", delta=-120, when="now")
        self.assertEqual(canvas.yview()[0], top)   # but not while the pointer is over the log, which scrolls itself

    def check(self) -> syscheck.Report:
        import time

        return syscheck.Report(checked_at=time.time(), verdicts=[
            syscheck.Verdict("images", "", "not_recommended", "Too little GPU memory."),
            syscheck.Verdict("web_filter", "", "recommended", "Lists only."),
            syscheck.Verdict("dictation.model", "parakeet-tdt-0.6b-v3", "recommended", "Quick on the CPU."),
            syscheck.Verdict("dictation.model", "canary-qwen-2.5b", "not_recommended", "English only."),
        ])

    def test_the_check_marks_rows_and_applies_its_recommendations(self):
        self.assertTrue(self.app.feature_vars["images"].get())   # the first tick, before the check
        self.app.check = self.check()
        self.app._check_done()
        self.assertFalse(self.app.feature_vars["images"].get())   # untouched and not installed: unticked
        self.assertEqual(self.app.verdict_labels["images"].cget("text"), "!")
        self.assertEqual(self.app.verdict_labels["web_filter"].cget("text"), "✓")
        self.assertNotIn("models", self.app.verdict_labels)   # required: no mark
        self.assertEqual(self.app.options()[("dictation", "model")], "parakeet-tdt-0.6b-v3")
        values = self.app.option_boxes[("dictation", "model")].cget("values")
        self.assertIn("NVIDIA Parakeet TDT 0.6B v3 (0.7 GB, CPU, 25 languages)  · recommended", values)
        self.assertIn("NVIDIA Canary-Qwen 2.5B (2.8 GB, English)  · not recommended", values)
        self.app.show_detail("images")
        self.assertIn("For this PC: Not recommended. Too little GPU memory.", self.app.detail.cget("text"))

    def test_the_owners_own_choices_stay(self):
        box = self.app.option_boxes[("dictation", "model")]
        box.set(next(n for n in box.cget("values") if n.startswith("Whisper large-v3 ")))
        box.event_generate("<<ComboboxSelected>>")
        self.app.feature_ticked("images")   # a tick the owner made (here: kept on)
        self.app.feature_vars["images"].set(True)
        self.app.check = self.check()
        self.app._check_done()
        self.assertEqual(self.app.options()[("dictation", "model")], "large-v3")
        self.assertTrue(self.app.feature_vars["images"].get())
        self.assertIn("Image generation (ComfyUI): not recommended here. Too little GPU memory.", self.summary())

    def test_a_working_feature_keeps_its_options(self):
        self.d["features"]["voice_typing"] = features.Status(True, True, "Installed")
        self.app.check = self.check()
        self.app._check_done()
        self.assertEqual(self.app.options()[("dictation", "model")], "large-v3-turbo")   # tagged only

    def test_a_choice_the_machine_file_sets_stays(self):
        self.app.explicit = {("dictation", "model")}
        self.app.check = self.check()
        self.app._check_done()
        self.assertEqual(self.app.options()[("dictation", "model")], "large-v3-turbo")

    def test_the_card_shows_the_check_running_then_this_pc(self):
        self.app.check, self.app.check_progress = None, ["measuring D: (2 of 3)", 0.4]
        self.app._show_check()
        self.assertIn("Now measuring D: (2 of 3)", self.app.check_label.cget("text"))
        self.assertTrue(self.app.check_btn.instate(["disabled"]))
        self.app.check = self.check()
        self.app._show_check()
        self.assertIn("Checked at", self.app.check_label.cget("text"))
        self.assertFalse(self.app.check_btn.instate(["disabled"]))

    def test_install_writes_the_choice_and_starts_the_plan(self):
        self.app.show_folders()
        self.assertTrue(self.app.validate())
        self.app.on_install()
        _profile, chosen, media_root, status, options = self.calls["save_features"].call_args.args
        self.assertEqual(chosen, {"models", "gateway", "chat", "web_filter", "images", "openclaw"})
        self.assertEqual(media_root, str(self.tmp / "media"))
        self.assertIs(status, self.status)
        plan = self.calls["spawn_worker"].call_args.args[0]
        self.assertEqual((plan.setup_media, plan.install_openclaw, plan.setup_openclaw, plan.remove),
                         (True, False, True, []))
        self.assertFalse(hasattr(plan, "setup_recordings"))
        self.assertEqual(plan.media_root, str(self.tmp / "media"))
        self.assertEqual(self.app.heading.cget("text"), install.summary({"status": "running"}))


if __name__ == "__main__":
    unittest.main()
