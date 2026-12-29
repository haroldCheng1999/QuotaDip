"""Isolated Core and Autopilot packaging and runtime regressions."""

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import quotadip as q


class Packaging(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        self.base = self.home / "quotadip"

    def test_default_catalog_is_core_only(self):
        for root in (ROOT, q.stage(self.base, "basic")):
            self.assertEqual(
                [e["name"] for e in q.guard.read(root / q.MARKET)["plugins"]], [q.CORE]
            )
            self.assertFalse(list((root / "plugins").rglob("hooks.json")))
            self.assertFalse(list((root / "plugins").rglob("guard.py")))
            self.assertNotIn(
                "hooks", q.guard.read(root / "plugins" / q.CORE / q.MANIFEST)
            )

    def test_autopilot_only_contains_requested_events(self):
        for mode in ("smart", "pro"):
            p = q.stage(self.base, mode)
            events = q.guard.read(p / "plugins" / q.AUTO / "hooks/hooks.json")["hooks"]
            self.assertEqual(len(events), 2 if mode == "smart" else 5)
            if mode == "smart":
                self.assertEqual(set(events), {"UserPromptSubmit", "Stop"})
            self.assertFalse((p / "plugins" / q.CORE / "hooks").exists())

    def test_unknown_is_not_an_empty_response(self):
        with patch.object(q, "hook_records", return_value=None):
            self.assertFalse(q.check_runtime(self.home, ROOT)[0])
        with patch.object(q, "hook_records", return_value=[]):
            self.assertTrue(q.check_runtime(self.home, ROOT)[0])

    def test_residual_legacy_event(self):
        with patch.object(
            q, "hook_records", return_value=[dict(pluginId="quotadip@quotadip")]
        ):
            self.assertFalse(q.check_runtime(self.home, ROOT)[0])

    def test_disabled_skills(self):
        with patch.object(
            q, "runtime_records", return_value=[dict(enabled=False, path="/tmp/skill")]
        ):
            self.assertFalse(q.check_skills(self.home)[0])

    def test_smart_trust_and_unexpected_pro_event(self):
        q.guard.write(self.base / "settings.json", {"mode": "smart"})
        rows = [
            dict(
                pluginId=q.AUTO + "@quotadip",
                eventName=e,
                trustStatus="trusted",
                enabled=True,
                sourcePath=f"/cache/{q.guard.VERSION}/hooks/hooks.json",
            )
            for e in ("stop", "userPromptSubmit")
        ]
        with patch.object(q, "hook_records", return_value=rows):
            self.assertTrue(q.check_runtime(self.home, ROOT)[0])
            rows.append(dict(rows[0], eventName="preCompact"))
            self.assertFalse(q.check_runtime(self.home, ROOT)[0])

    def test_previously_observed_activity_is_not_new_activation(self):
        q.guard.write(self.base / "settings.json", {"mode": "smart"})
        q.guard.write(self.base / "configured", {"activated": 100})
        q.guard.write(
            self.base / "projects/p/s/metrics.json",
            {"checked": 1, "version": q.guard.VERSION},
        )
        self.assertFalse(q.check_activity(self.home)[0])

    def test_stray_guard_cannot_opt_in_on_fresh_machine(self):
        p = subprocess.run(
            [sys.executable, "-I", "-B", str(ROOT / "autopilot/guard.py")],
            input=json.dumps(
                dict(
                    session_id="abc",
                    hook_event_name="Stop",
                    cwd=str(self.home),
                    last_assistant_message="do not store",
                )
            ),
            env=dict(os.environ, CODEX_HOME=str(self.home)),
            check=True,
            text=True,
            capture_output=True,
        )
        self.assertEqual(json.loads(p.stdout), {})
        self.assertFalse(self.base.exists())
