"""Isolated replay of multi-turn Pro checkpoints."""

import concurrent.futures
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root))
import quotadip as q

g = q.guard


class Swarm(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.cwd = self.home / "project"
        self.cwd.mkdir()
        self.base = self.home / "quotadip"
        self.project = self.base / "projects" / g.key(str(self.cwd.resolve()))
        self.folder = self.project / g.key("a")
        self.now = int(g.time.time()) - 1000
        self.cfg = self.base / "settings.json"
        g.write(self.cfg, dict(mode="pro"))

    def fire(self, sid="a", event="UserPromptSubmit", **kw):
        self.now += 1
        return g.handle(
            dict(session_id=sid, hook_event_name=event, cwd=str(self.cwd), **kw),
            self.base,
            self.home,
            self.now,
        )

    def worker(self, i, note=None, sid="a"):
        self.fire(
            sid,
            "SubagentStop",
            agent_id=str(i),
            last_assistant_message=note or f"RESULT-{i}.",
        )

    def stop(self, note="done", sid="a"):
        self.fire(sid, "Stop", last_assistant_message=note)

    def resume(self, sid="b"):
        out = self.fire(sid, prompt="继续上次的工作")
        self.notice = out.get("systemMessage", "")
        return out["hookSpecificOutput"]["additionalContext"]

    def seed(self):
        self.fire(prompt="audit")
        for i in range(6):
            self.worker(i)
        self.stop("Decision: preserve API\n下一步：核对文件")

    def test_incremental_and_successive_handoff(self):
        self.seed()
        self.fire(prompt="amend one rule")
        self.worker(3, "AMENDED")
        self.stop()
        ctx = self.resume()
        self.assertIn("6/6", ctx)
        self.assertNotIn("RESULT-3.", ctx)
        self.assertIn("AMENDED", ctx)
        self.assertIn("preserve API", ctx)
        self.assertIn("核对文件", ctx)
        self.assertNotIn(
            "AMENDED", (self.project / g.key("b") / "metrics.json").read_text()
        )
        self.worker("new", "INTEGRATION", "b")
        self.stop("done", "b")
        c = self.resume("c")
        self.assertIn("7/7", c)
        self.assertIn("AMENDED", c)
        self.assertIn("INTEGRATION", c)
        self.assertIn("preserve API", c)

    def test_source_changes_do_not_mutate_inherited_results(self):
        self.seed()
        self.resume()
        self.fire(prompt="change branch")
        self.worker(2, "OTHER-BRANCH")
        self.stop()
        self.stop("forked", "b")
        w = g.read(self.project / g.key("b") / "snapshot.json")["workers"]
        self.assertEqual(w[g.key("2")]["note"], "RESULT-2.")
        self.assertEqual(
            len(g.find_candidates(self.project, None, self.now, g.settings(self.base))),
            2,
        )
        with self.assertRaisesRegex(ValueError, "Choose --ticket"):
            q.role_report(self.base, self.cwd)

    def test_interrupted_update(self):
        self.seed()
        self.fire(prompt="amend")
        self.worker(1, "PARTIAL")
        ctx = self.resume()
        self.assertIn("Incomplete", ctx)
        self.assertIn("6/6", ctx)
        self.assertNotIn("RESULT-1.", ctx)
        self.assertIn("PARTIAL", ctx)
        self.fire(prompt="finish")
        self.stop()
        self.assertIn("PARTIAL", self.resume("c"))

    def test_reset_before_and_after_stop(self):
        self.seed()
        self.fire(prompt="新任务，第二个项目")
        self.worker(8)
        for sid in ("b", "c"):
            ctx = self.resume(sid)
            self.assertIn("RESULT-8.", ctx)
            self.assertNotIn("RESULT-0.", ctx)
            self.assertNotIn("preserve API", ctx)
            self.stop("done")

    def test_marked_middle_and_large_reports(self):
        self.fire(prompt="work")
        self.worker(1, "x" * 5900 + "\n约束：NO_SCHEMA_CHANGE\n" + "y" * 5100)
        self.stop("p" * 4200 + "\n**Decision**: KEEP_API\n" + "s" * 4200)
        ctx = self.resume()
        self.assertIn("NO_SCHEMA_CHANGE", ctx)
        self.assertIn("KEEP_API", ctx)
        self.assertLessEqual(
            len(g.read(self.folder / "snapshot.json")["workers"][g.key("1")]["note"]),
            4096,
        )
        self.assertIn("MIDDLE", g.clipped("x" * 900 + "MIDDLE" + "y" * 900, 1600))

    def test_detail_cli_size_and_expired_ticket(self):
        self.fire(prompt="work")
        for i in range(12):
            self.worker(
                i,
                "test"
                + str(i)
                + "界" * 350
                + "detail-marker"
                + "测" * 1900
                + "\npassword: abc-secrethere",
            )
        self.stop()
        ctx = self.resume()
        self.assertIn("12/12", ctx)
        self.assertIn("已缩短", self.notice)
        self.assertLessEqual(len(ctx.encode()), 8192)
        self.assertNotIn("detail-marker", ctx)
        listing = q.role_report(self.base, self.cwd)
        code = listing.split()[1]
        command = [
            sys.executable,
            "-B",
            str(root / "quotadip.py"),
            "roles",
            "--ticket",
            code,
            "--role",
            g.key("5")[:10],
            "--cwd",
            str(self.cwd),
        ]
        detail = subprocess.check_output(
            command, env=dict(os.environ, CODEX_HOME=str(self.home)), text=True
        )
        self.assertIn("detail-marker", detail)
        self.assertNotIn("abc-secrethere", detail)
        self.fire(prompt="amend")
        self.stop()
        with self.assertRaises(ValueError):
            q.role_report(self.base, self.cwd, code)
        with self.assertRaises(ValueError):
            q.role_report(self.base, self.cwd, role="../")
        with self.assertRaises(ValueError):
            q.role_report(self.base, self.cwd, now=self.now + 8 * 86400)

    def test_large_roster_reports_missing_ids(self):
        w = {g.key(str(i)): dict(at=i, note="测试" * 50) for i in range(130)}
        item = dict(at=self.now, note="root", workers=w)
        g.write(self.folder / "snapshot.json", item)
        ctx = self.resume()
        self.assertIn("/130", ctx)
        self.assertNotIn("130/130", ctx)
        self.assertLessEqual(len(ctx.encode()), 8192)
        self.assertEqual(len(q.role_report(self.base, self.cwd).splitlines()), 131)

    def test_smart_and_excluded(self):
        self.seed()
        g.write(self.cfg, dict(mode="smart"))
        self.assertNotIn("RESULT-", self.resume())
        with self.assertRaises(ValueError):
            q.role_report(self.base, self.cwd)
        g.write(self.cfg, dict(mode="pro"))
        g.write(self.base / "disabled" / self.project.name, {})
        with self.assertRaises(ValueError):
            q.role_report(self.base, self.cwd)
        self.assertEqual(self.fire("c", prompt="继续上次的工作"), {})

    def test_legacy_adjacent_only(self):
        t = self.now
        for i in range(6):
            g.write(
                self.folder / f"role-{g.key(str(i))}.json",
                dict(at=t - 10, note=f"OLD{i}"),
            )
        g.write(self.folder / f"role-{g.key('5')}.json", dict(at=t - 1, note="NEW"))
        prev = dict(at=t - 8, start=t - 11, turns=1, roles=["OLD5", "OLD4"], note="old")
        curr = dict(at=t, start=t - 2, turns=2, roles=["NEW"], note="final")
        g.write(self.folder / "previous.json", prev)
        g.write(self.folder / "snapshot.json", curr)
        meta = dict(
            version="0.6.0", completed=t, started=t - 2, turns=2, new_task=False
        )
        for bad in (dict(new_task=True), dict(turns=1), dict(started=t - 3)):
            g.write(self.folder / "metrics.json", {**meta, **bad})
            self.assertEqual(len(g.roster(curr, self.folder)), 1)
        g.write(self.folder / "metrics.json", meta)
        self.assertEqual(len(g.roster(curr, self.folder)), 6)
        self.fire(prompt="continue")
        self.stop()
        self.assertIn("6/6", self.resume())

    def test_concurrent_precompact(self):
        self.fire(prompt="audit")
        with concurrent.futures.ThreadPoolExecutor(4) as pool:
            list(pool.map(self.worker, range(10)))
        self.stop()
        self.fire(event="PreCompact")
        self.assertEqual(
            len(g.read(self.folder / "before-compact.json")["workers"]), 10
        )
        self.assertIn("10/10", self.resume())

    def test_legacy_file_symlink_and_bad_data(self):
        g.write(
            self.folder / "snapshot.json",
            dict(note="task", at=self.now, start=self.now - 4, turns=2),
        )
        g.write(self.home / "other", dict(at=self.now, note="outside"))
        (self.folder / "role-danger.json").symlink_to(self.home / "other")
        g.write(self.folder / "role-bad.json", dict(at=self.now, note=["bad"]))
        self.assertNotIn("outside", self.resume())
        self.assertIn("0 workers", q.role_report(self.base, self.cwd))

    def test_migration_waits_until_accepted(self):
        old = dict(at=self.now - 4000, note="result", roles=["earlier"])
        g.write(self.folder / "snapshot.json", old)
        g.write(
            self.folder / "metrics.json",
            dict(version="0.6.0", last_input=dict(ts=self.now - 4000, n=50000)),
        )
        blocked = self.fire(prompt="check")
        self.assertEqual(blocked.get("decision"), "block")
        self.assertEqual(g.read(self.folder / "snapshot.json"), old)
        self.assertIn("earlier", self.resume())

    def test_multiple_constraints_and_refreshed_field(self):
        self.fire(prompt="audit")
        self.worker("one")
        self.stop("Constraint: no network\nConstraint: no package\nNext: test")
        self.fire(prompt="move forward")
        self.stop("Next: ship")
        c = self.resume()
        for text in ("no network", "no package", "ship"):
            self.assertIn(text, c)
        self.assertNotIn("Next: test", c)
