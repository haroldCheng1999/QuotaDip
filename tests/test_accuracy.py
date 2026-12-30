"""Regression tests for the five v0.7.0 onboarding findings."""

import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import quotadip as q

g = q.guard


class Accuracy(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.home = Path(d.name).resolve()
        self.base = self.home / "quotadip"
        self.cwd = self.home / "parent" / "project"
        self.cwd.mkdir(parents=True)
        self.project = self.base / "projects" / g.key(str(self.cwd))
        self.t = 1800000000
        g.write(self.base / "settings.json", {"mode": "pro"})

    def send(self, sid, prompt=None, note=None):
        self.t += 1
        return g.handle(
            dict(
                session_id=sid,
                cwd=str(self.cwd),
                hook_event_name="Stop" if note else "UserPromptSubmit",
                prompt=prompt,
                last_assistant_message=note,
            ),
            self.base,
            self.home,
            self.t,
        )

    def seed(self):
        self.send("a", "plan")
        self.send("a", note="DRAFT")
        self.send("a", "finish")
        self.send("a", note="ALPHA")

    def test_new_short_task(self):
        self.seed()
        self.send("b", "plan")
        self.send("b", note="BETA")
        menu = str(self.send("c", "Resume last task"))
        self.assertIn("Multiple", menu)
        self.assertNotIn("ALPHA", menu)
        self.assertNotIn("BETA", menu)
        self.assertIn("BETA", str(self.send("c", "Choose 1")))

    def test_explicit_new_alone(self):
        self.send("b", "新任务，迁移数据")
        self.send("b", note="BETA")
        self.assertIn("BETA", str(self.send("c", "继续上次的工作")))

    def test_smart_explicit_and_older(self):
        g.write(self.base / "settings.json", {"mode": "smart"})
        self.seed()
        self.send("b", "New task: migrate")
        self.send("b", note="BETA")
        menu = str(self.send("c", "Resume last task"))
        self.assertIn("Multiple", menu)
        self.assertNotIn("ALPHA", menu)
        self.assertIn("BETA", str(self.send("c", "选 1")))

    def test_unconfirmed_single(self):
        self.send("b", "a short request")
        self.send("b", note="BRIEF")
        r = str(self.send("c", "Resume last task"))
        self.assertIn("Choose 1", r)
        self.assertNotIn("BRIEF", r)
        self.assertIn("BRIEF", str(self.send("c", "选 1")))

    def pause(self):
        f = self.project / g.key("a")
        g.write(f / "metrics.json", dict(last_input=dict(ts=self.t - 4000, n=54000)))
        self.send("a", "keep going")
        return g.read(f / "pause.json")["ticket"]

    def test_excluded_parent_blocks_code_and_menu(self):
        self.seed()
        ticket = self.pause()
        self.assertTrue(ticket)
        self.assertIn(ticket, q.recent_pauses(self.base, now=self.t))
        g.write(self.base / "disabled" / g.key(str(self.cwd.parent)), {})
        self.assertNotIn(ticket, q.recent_pauses(self.base, now=self.t))
        self.assertNotIn(ticket, q.recent_pauses(self.base, self.cwd, self.t))
        self.assertEqual(
            self.send("d", "Resume last task #" + ticket).get("decision"), "block"
        )
        self.assertEqual(self.send("d", "continue"), {})
        self.assertFalse((self.project / g.key("d")).exists())

    def test_legacy_pause_during_exclusion(self):
        self.seed()
        code = self.pause()
        g.write(self.project / g.key("a") / "pause.json", dict(at=self.t, ticket=code))
        g.write(self.base / "disabled" / g.key("another directory"), {})
        self.assertNotIn(code, q.recent_pauses(self.base, now=self.t))
        self.assertIn(code, q.recent_pauses(self.base, self.cwd, self.t))

    def test_superseded_checkpoint_no_auto_redirect(self):
        self.seed()
        pin = self.pause()
        self.assertIn("ALPHA", str(self.send("b", "Resume last task #" + pin)))
        self.send("b", note="BETA")
        info = q.recent_pauses(self.base, now=self.t)
        self.assertIn("newer", info.lower())
        self.assertNotIn(pin, info)
        self.assertNotIn("BETA", info)
        self.assertEqual(
            self.send("c", "Resume last task #" + pin).get("decision"), "block"
        )
        self.assertIsNone(self.pause())
        self.assertIn("newer", q.recent_pauses(self.base, now=self.t).lower())

    def test_removed_doctor(self):
        g.write(self.base / "configured", {"version": g.VERSION})
        g.write(self.base / "removed.json", {"removed": True})
        out = q.run_doctor(self.home)["output"]
        self.assertIn("not installed", out.lower())
        self.assertNotIn("hooks/list", out)
        self.assertNotIn("activity", out)

    def test_cleanup_retains_modified_and_unknown(self):
        gone = q.stage(self.base, "pro")
        keep = q.stage(self.base, "pro")
        (keep / "user.txt").write_text("mine")
        edited = q.stage(self.base, "smart")
        (edited / "plugins" / q.AUTO / "hooks/guard.py").write_text("edited")
        unknown = self.base / "release-unknown"
        unknown.mkdir()
        (self.base / "release-link").symlink_to(unknown)
        q.clean_releases(self.base, None)
        self.assertFalse(gone.exists())
        for path in (keep, edited, unknown, self.base / "release-link"):
            self.assertTrue(path.exists())

    def test_menu_and_english(self):
        self.assertIn("installed", q.welcome("basic").lower())
        for arg, rc in (("9\n", 2), ("\n", 0)):
            p = subprocess.run(
                [str(ROOT / "管理 QuotaDip.command")],
                env=dict(
                    os.environ,
                    HOME=str(self.home),
                    CODEX_HOME=str(self.home),
                    LANG="en_US.UTF-8",
                ),
                input=arg,
                text=True,
                capture_output=True,
            )
            self.assertEqual(p.returncode, rc)
            if rc:
                self.assertIn("Invalid", p.stdout + p.stderr)

    def test_new_task_filtered_same_thread(self):
        self.seed()
        self.send("a", "新任务，检查迁移")
        self.send("a", note="sk-" + "xyz0123456789" * 4)
        self.assertNotIn("ALPHA", str(self.send("c", "Resume last task")))
        self.assertEqual(
            g.read(self.project / g.key("a") / "previous.json")["note"], "ALPHA"
        )

    def test_redaction_does_not_silently_choose_earlier(self):
        self.seed()
        self.send("b", "review")
        self.send("b", note="sk-" + "xyz0123456789" * 4)
        result = str(self.send("c", "Resume last task"))
        self.assertNotIn("ALPHA", result)
        self.assertIn("Choose 1", result)

    def test_late_change_wont_attach_different_brief(self):
        self.seed()
        self.send("b", "check")
        self.send("b", note="BETA")
        self.send("c", "Resume last task")
        self.send("b", "more")
        self.send("b", note="CHANGED-BRIEF")
        result = str(self.send("c", "Choose 1"))
        for note in ("ALPHA", "BETA", "CHANGED-BRIEF"):
            self.assertNotIn(note, result)
        self.assertIn("Choose 1", result)

    def test_no_redirect_if_parent_changes(self):
        self.seed()
        pin = self.pause()
        self.send("b", "Resume last task #" + pin)
        self.send("b", note="BETA")
        self.send("a", "Continue in place, update")
        self.send("a", note="CHANGED")
        info = q.recent_pauses(self.base, now=self.t)
        self.assertNotIn(pin, info)
        self.assertNotIn("Newer continuation", info)
        self.assertIn("Multiple", str(self.send("c", "Resume last task")))

    def test_no_leaked_path_or_prompt(self):
        self.seed()
        self.pause()
        self.assertNotIn(
            str(self.cwd), (self.project / g.key("a") / "pause.json").read_text()
        )
        self.assertNotIn("ALPHA", q.recent_pauses(self.base, now=self.t))
        self.assertNotIn(str(self.cwd), q.recent_pauses(self.base, now=self.t))

    def test_do_not_collect_active_or_rollback(self):
        active = q.stage(self.base, "pro")
        backup = q.stage(self.base, "pro", {q.CORE: active / "plugins" / q.CORE})
        q.clean_releases(self.base, active)
        self.assertTrue(active.is_dir())
        self.assertTrue(backup.is_dir())
