"""Offline preflight regression tests. No account needed."""

import sys, unittest, tempfile, json
from pathlib import Path
from uuid import uuid4
from datetime import datetime

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import quotadip as q
import guard as g


class Pause(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.h = Path(t.name)
        self.b = self.h / "quotadip"
        self.cwd = self.h / "work"
        self.sid = str(uuid4())
        self.now = 1800000000
        self.proj = self.b / "projects" / g.key(str(self.cwd.resolve()))
        self.folder = self.proj / g.key(self.sid)
        self.log = self.h / "sessions" / ("rollout-" + self.sid + ".jsonl")
        self.log.parent.mkdir()
        g.write(self.b / "settings.json", dict(mode="pro"))
        self.snapshot(self.folder, "saved")
        self.history()

    def snapshot(self, folder, note):
        g.write(
            folder / "snapshot.json",
            dict(at=self.now - 3600, turns=2, note=note, roles=["worker-proof"]),
        )

    def history(self, n=50000, age=3600, file=None, parent=None):
        p = file or self.log
        meta = {"id": p.stem[-36:], "parent_thread_id": parent}
        p.write_text(
            json.dumps({"payload": meta})
            + "\n"
            + json.dumps(
                dict(
                    type="event_msg",
                    timestamp=datetime.fromtimestamp(self.now - age).isoformat(),
                    payload=dict(
                        type="token_count",
                        info=dict(
                            last_token_usage=dict(input_tokens=n, cached_input_tokens=0)
                        ),
                    ),
                )
            )
            + "\n"
        )

    def post(self, prompt="继续", sid=None):
        return g.handle(
            dict(
                hook_event_name="UserPromptSubmit",
                session_id=sid or self.sid,
                cwd=str(self.cwd),
                prompt=prompt,
                transcript_path=None if sid else str(self.log),
            ),
            self.b,
            self.h,
            self.now,
        )

    def test_repeat_pause_has_no_turn_or_prompt(self):
        before = (self.folder / "snapshot.json").read_bytes()
        for _ in range(2):
            r = self.post("private junk")
            self.assertEqual(r["decision"], "block")
            self.assertNotIn("hookSpecificOutput", r)
        self.assertFalse((self.folder / "metrics.json").exists())
        self.assertNotIn("private junk", (self.folder / "pause.json").read_text())
        self.assertEqual(before, (self.folder / "snapshot.json").read_bytes())

    def test_exact_override(self):
        self.assertIn("decision", self.post("原线程继续测试"))
        self.assertNotIn("decision", self.post("原线程继续，保留对话"))
        self.assertIn("decision", self.post())

    def test_nonrisk(self):
        for n, age in [(49999, 3600), (50000, 3599), (50000, -1)]:
            self.history(n, age)
            self.assertNotIn("decision", self.post())

    def test_fallback(self):
        self.log.unlink()
        g.write(
            self.folder / "metrics.json",
            dict(last_input=dict(ts=self.now - 3700, n=62000)),
        )
        self.assertIn("decision", self.post())

    def test_core_and_exclusion(self):
        g.write(self.b / "settings.json", dict(mode="basic"))
        self.assertFalse(self.post())
        g.write(self.b / "settings.json", dict(mode="pro"))
        g.write(self.b / "disabled" / self.proj.name, {})
        self.assertFalse(self.post())

    def test_no_pin_when_unavailable(self):
        (self.folder / "snapshot.json").unlink()
        self.assertIn("没有可确认", self.post()["reason"])

    def test_pin_and_roles(self):
        self.snapshot(self.proj / g.key("wrong"), "wrong-thread")
        self.post()
        pin = g.read(self.folder / "pause.json")["ticket"]
        self.assertIn(pin, q.recent_pauses(self.b, self.cwd, self.now))
        r = self.post("继续上次的工作 #" + pin + "，核对证据", "fresh")
        ctx = r["hookSpecificOutput"]["additionalContext"]
        self.assertIn("worker-proof", ctx)
        self.assertNotIn("wrong-thread", ctx)
        self.snapshot(self.folder, "changed")
        self.assertEqual(
            self.post("继续上次的工作 #" + pin, "next")["decision"], "block"
        )
        self.assertNotIn(pin, q.recent_pauses(self.b, self.cwd, self.now))

    def test_invalid_pins_never_choose_the_only_task(self):
        for msg in (
            "继续上次的工作 #123",
            "继续上次的工作 #123abc456XYZ",
            "resume last task #",
        ):
            out = self.post(msg, "fresh")
            self.assertEqual(out["decision"], "block")
            self.assertNotIn("hookSpecificOutput", out)
        self.post()
        pin = g.read(self.folder / "pause.json")["ticket"]
        self.assertIn(
            "hookSpecificOutput", self.post("继续上次的工作 ＃" + pin, "fresh")
        )
        self.assertEqual(
            "block", self.post("继续上次的工作 #" + pin, "fresh")["decision"]
        )

    def test_bad_candidate_scan_keeps_high_risk_pause(self):
        from unittest.mock import patch

        with patch.object(g, "find_candidates", side_effect=OSError("unavailable")):
            self.assertEqual("block", self.post()["decision"])

    def test_warn_only_setting(self):
        g.write(self.b / "settings.json", dict(mode="pro", pause=0))
        out = self.post()
        self.assertNotIn("decision", out)
        self.assertIn("长间隔", out["systemMessage"])

    def test_swarm_parent_proof(self):
        self.history(40000)
        child = str(uuid4())
        path = self.log.parent / ("rollout-" + child + ".jsonl")
        g.write(
            self.folder / ("role-" + g.key(child) + ".json"),
            dict(at=self.now - 3600, note="ok"),
        )
        self.history(18000, file=path, parent="other")
        self.assertNotIn("decision", self.post())
        self.history(18000, file=path, parent=self.sid)
        self.assertIn("58,000", self.post()["reason"])
        g.write(self.b / "settings.json", dict(mode="smart"))
        self.assertNotIn("decision", self.post())
