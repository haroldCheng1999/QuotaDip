"""Synthetic tests. Never use the real Codex home."""

import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root))
import quotadip as q
from guard import handle, key, read, write, VERSION


class Recovery(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.cwd = self.home / "project"
        self.base = self.home / "quotadip"
        self.project = self.base / "projects" / key(str(self.cwd.resolve()))
        self.t = 1800000000
        self.conf = self.base / "settings.json"
        write(self.conf, {"mode": "pro"})

    def fire(self, sid, event="UserPromptSubmit", **kw):
        self.t += 1
        return handle(
            dict(session_id=sid, hook_event_name=event, cwd=str(self.cwd), **kw),
            self.base,
            self.home,
            self.t,
        )

    def submit(self, sid, text="继续上次的工作"):
        r = self.fire(sid, prompt=text)
        self.msg = r.get("systemMessage", "")
        return r.get("hookSpecificOutput", {}).get("additionalContext", "")

    def stop(self, sid, note):
        self.fire(sid, "Stop", last_assistant_message=note)

    def seed(self, sid, text):
        self.submit(sid, "do task")
        self.stop(sid, "preliminary")
        self.submit(sid, "verify")
        self.stop(sid, text)

    def snapshot(self, sid):
        return read(self.project / key(sid) / "snapshot.json")

    def roles(self):
        self.submit("A", "analyse")
        self.fire(
            "A",
            "SubagentStop",
            agent_id="agent",
            last_assistant_message="CHILD-ONLY-579",
        )

    def test_parent_new_revision(self):
        self.seed("A", "first")
        self.assertIn("first", self.submit("B"))
        self.stop("B", "child")
        self.assertIn("child", self.submit("C"))
        self.submit("A", "keep developing")
        self.stop("A", "updated parent")
        self.assertIn("Multiple", self.submit("D"))
        self.assertIn("updated parent", self.submit("D", "选 1"))

    def test_legacy_fork(self):
        write(self.project / "A/snapshot.json", dict(at=self.t, note="newer"))
        write(
            self.project / "B/snapshot.json",
            dict(at=self.t - 12, note="older", from_id="A"),
        )
        self.assertIn("Multiple", self.submit("C"))

    def test_changed_menu(self):
        self.seed("A", "first")
        self.seed("B", "second")
        self.submit("C")
        self.submit("B", "verify")
        self.stop("B", "unexpected revision")
        self.assertNotIn("unexpected revision", self.submit("C", "选 1"))
        self.assertIn("更新", self.msg)
        self.assertIn("unexpected revision", self.submit("C", "选 1"))

    def test_menu_timeout_reopens(self):
        self.seed("A", "first")
        self.seed("B", "second")
        self.submit("C")
        self.t += 601
        self.submit("C", "选 1")
        self.assertIn("超时", self.msg)
        self.stop("C", "select again")
        self.assertFalse(self.snapshot("C"))
        self.assertIn("Multiple", self.submit("C"))
        self.assertIn("first", self.submit("C", "选 2"))

    def test_json_storage_and_injection(self):
        note = 'result {"password":"demo-value","status":"ready"}'
        self.seed("A", note)
        self.assertNotIn("demo-value", str(self.snapshot("A")))
        self.assertIn("ready", self.submit("B"))
        write(self.project / "legacy/snapshot.json", dict(at=self.t, note=note))
        self.assertNotIn(
            "demo-value", q.preview_project(self.base, self.cwd, self.t + 2)
        )
        self.assertIn("Multiple", self.submit("C"))
        self.assertNotIn("demo-value", self.msg)
        result = self.submit("C", "选 1")
        self.assertIn("ready", result)
        self.assertNotIn("demo-value", result)

    def test_structured(self):
        for txt in [
            '{"sub":[{"password":"FAKE","secret":{"nested":"FAKE"}}]}',
            'plain\n```json\n{"api_key":"FAKE"}\n```',
            '{"password":"FAKE',
            '{"password":"FAKE\\"FAKE"}',
            '{"password":"FAKE","密钥":"FAKE"}',
        ]:
            self.assertNotIn("FAKE", q.guard.excerpt(txt))

    def test_config_fail_closed(self):
        self.seed("A", "private")
        write(self.conf, {"mode": "basic"})
        self.assertFalse(self.submit("B"))
        for bad in ["{", "{}", '{"mode":"unknown"}', '{"mode":"pro","warn":true}']:
            self.conf.write_text(bad)
            self.assertFalse(self.submit("B"))
            self.stop("B", "private")
            self.assertFalse(self.snapshot("B"))
        write(self.conf, {"mode": "pro"})
        self.assertIn("private", self.submit("C"))

    def test_project_excluded(self):
        self.seed("A", "private")
        write(self.base / "disabled" / key(str(self.cwd.resolve())), {})
        self.assertFalse(self.submit("C"))
        self.stop("C", "private")
        self.assertFalse(self.snapshot("C"))
        self.assertNotIn("private", q.preview_project(self.base, self.cwd, self.t + 1))

    def test_short_swarm_and_ack(self):
        self.roles()
        self.stop("A", "root result")
        self.assertIn("CHILD-ONLY-579", self.submit("B"))
        self.submit("A", "好的，今天先到这里。")
        self.stop("A", "好的，我们下次继续。")
        result = self.submit("C")
        self.assertIn("root result", result)
        self.assertIn("CHILD-ONLY-579", result)

    def test_carry_roles_and_reset(self):
        self.roles()
        self.stop("A", "root result")
        self.submit("A", "check next step")
        self.stop("A", "passed")
        self.assertIn("CHILD-ONLY-579", self.submit("B"))
        self.submit("A", "新任务：另一个主题")
        self.stop("A", "another topic")
        self.assertNotIn("CHILD-ONLY-579", self.submit("C"))

    def test_first_turn_interrupted(self):
        self.roles()
        ctx = self.submit("B")
        self.assertIn("Incomplete", ctx)
        self.assertIn("CHILD-ONLY-579", ctx)

    def test_previous_plus_new_agent_interrupted(self):
        self.seed("A", "last valid reply")
        self.roles()
        ctx = self.submit("B")
        for word in ["Incomplete", "last valid reply", "CHILD-ONLY-579"]:
            self.assertIn(word, ctx)

    def test_only_legacy_role(self):
        folder = self.project / key("old")
        write(
            folder / "snapshot.json",
            dict(note="parent", start=self.t - 5, at=self.t, turns=1, max_input=20000),
        )
        write(folder / "role-a.json", dict(note="existing role", at=self.t - 2))
        self.assertIn("existing role", self.submit("B"))

    def test_symlink_snapshot(self):
        self.seed("A", "private")
        f = self.project / key("A") / "snapshot.json"
        target = self.home / "outside.json"
        f.rename(target)
        f.symlink_to(target)
        self.assertFalse(self.submit("C"))

    def test_runtime_check(self):
        items = [
            dict(
                pluginId="quotadip-autopilot@quotadip",
                eventName=event,
                enabled=True,
                trustStatus="trusted",
                sourcePath=f"/cache/{VERSION}/hooks/hooks.json",
            )
            for event in q.EVENTS
        ]
        with patch.object(q, "hook_records", return_value=items):
            self.assertTrue(q.check_runtime(self.home, root)[0])
            for change in [
                {"enabled": False},
                {"trustStatus": "untrusted"},
                {"sourcePath": "/0.3.0/hooks/hooks.json"},
            ]:
                with patch.dict(items[0], change):
                    self.assertFalse(q.check_runtime(self.home, root)[0])
        self.assertFalse(q.check_activity(self.home)[0])
        self.submit("A", "hello")
        self.assertTrue(q.check_activity(self.home)[0])

    def test_opt_in_retention(self):
        self.seed("A", "private")
        self.t += 86401
        self.submit("B", "hello")
        self.assertTrue(self.snapshot("A"))
        write(self.base / "retention" / self.project.name, dict(days=1))
        self.submit("B", "hello")
        self.assertFalse(self.snapshot("A"))
        self.assertTrue((self.project / key("A") / "metrics.json").is_file())

    def test_deleted_install_config(self):
        write(self.base / "configured", dict(version=VERSION))
        self.conf.unlink()
        self.submit("A", "work")
        self.stop("A", "do not save")
        self.assertFalse(self.snapshot("A"))

    def test_inherit_agent_results_no_metrics_text(self):
        self.roles()
        self.stop("A", "finished summary")
        self.submit("B")
        self.assertNotIn(
            "CHILD-ONLY", str(read(self.project / key("B") / "metrics.json"))
        )
        self.stop("B", "continue progress")
        self.assertIn("CHILD-ONLY", self.submit("C"))

    def test_new_task_and_previous(self):
        self.seed("A", "original")
        self.submit("B")
        self.stop("B", "updated")
        self.submit("B", "新任务：变换主题")
        self.stop("B", "independent")
        self.assertEqual(
            read(self.project / key("B") / "previous.json")["note"], "updated"
        )
        self.assertIn("Multiple", self.submit("C"))


if __name__ == "__main__":
    unittest.main()
