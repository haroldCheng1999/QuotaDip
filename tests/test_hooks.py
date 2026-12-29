import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "autopilot"))
import guard


class Hooks(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.base = self.home / "quotadip"
        self.now = 1736934199
        self.cwd = self.home / "project"

    def fire(self, event="UserPromptSubmit", sid="a", **args):
        self.now += 1
        d = dict(session_id=sid, hook_event_name=event, cwd=str(self.cwd))
        return guard.handle({**d, **args}, self.base, self.home, self.now)

    def save(self, sid="a", text="result_19", turns=2):
        for i in range(turns):
            self.fire(sid=sid, prompt="task" if i == 0 else "follow up")
        self.fire("Stop", sid, last_assistant_message=text)

    def resume(self, sid="b", **kw):
        return (
            self.fire(sid=sid, prompt="继续上次的工作", **kw)
            .get("hookSpecificOutput", {})
            .get("additionalContext", "")
        )

    def test_automatic(self):
        self.save()
        self.assertIn("result_19", self.resume())
        self.fire("Stop", "b", last_assistant_message="result_20")
        self.assertIn("result_20", self.resume("c"))

    def test_isolation(self):
        self.save()
        self.assertFalse(self.resume("a"))
        self.assertFalse(self.resume(cwd=str(self.home / "other")))
        self.assertNotIn(
            "hookSpecificOutput", self.fire(sid="c", prompt="different task")
        )

    def test_ambiguous(self):
        self.save()
        self.save("c")
        resp = self.fire(sid="b", prompt="继续上次的工作")
        ctx = resp.get("hookSpecificOutput", {}).get("additionalContext", "")
        sys_msg = resp.get("systemMessage", "")
        self.assertIn("Multiple", ctx)
        self.assertNotIn("result_19", ctx)
        self.assertIn("1.", sys_msg)
        self.assertIn("2.", sys_msg)
        self.assertIn("选 1", sys_msg)
        self.assertIn("选 2", sys_msg)

    def test_ambiguous_pick_by_index(self):
        self.save("a", "alpha_task_note")
        self.now += 60
        self.save("c", "beta_task_note")
        first = self.fire(sid="b", prompt="继续上次的工作")
        sys_msg = first["systemMessage"]
        self.assertIn("1.", sys_msg)
        self.assertNotIn("beta_task_note", sys_msg)
        self.assertIn("2.", sys_msg)
        self.assertNotIn("alpha_task_note", sys_msg)
        self.assertNotIn("alpha_task_note", first["hookSpecificOutput"]["additionalContext"])

        # Pick #2 with "选 2"
        picked = self.fire(sid="b", prompt="选 2")
        ctx = picked.get("hookSpecificOutput", {}).get("additionalContext", "")
        self.assertIn("alpha_task_note", ctx)
        self.assertNotIn("beta_task_note", ctx)

        # Normal Stop snapshot should be saved after picking
        self.fire("Stop", "b", last_assistant_message="picked_followup")
        snap = guard.read(
            self.base / "projects" / guard.key(str(self.cwd.resolve())) / guard.key("b") / "snapshot.json"
        )
        self.assertEqual(snap.get("note"), "picked_followup")
        self.assertEqual(snap.get("from_id"), guard.key("a"))

    def test_ambiguous_pick_resume_phrase_variant(self):
        self.save("a", "alpha_note")
        self.now += 60
        self.save("c", "beta_note")
        self.fire(sid="b", prompt="继续上次的工作")
        picked = self.fire(sid="b", prompt="继续上次的工作 2，然后跑一遍测试")
        ctx = picked.get("hookSpecificOutput", {}).get("additionalContext", "")
        self.assertIn("alpha_note", ctx)
        self.assertNotIn("beta_note", ctx)

    def test_ambiguous_out_of_bounds_and_timeout(self):
        self.save("a", "alpha_note")
        self.now += 60
        self.save("c", "beta_note")
        self.fire(sid="b", prompt="继续上次的工作")
        pending_before = guard.read(
            self.base / "projects" / guard.key(str(self.cwd.resolve())) / guard.key("b") / "metrics.json"
        )["pending_choices"]

        bad = self.fire(sid="b", prompt="选 9")
        self.assertNotIn("alpha_note", bad.get("hookSpecificOutput", {}).get("additionalContext", ""))
        self.assertNotIn("beta_note", bad.get("hookSpecificOutput", {}).get("additionalContext", ""))
        self.assertIn("1–2", bad.get("systemMessage", ""))
        pending_after = guard.read(
            self.base / "projects" / guard.key(str(self.cwd.resolve())) / guard.key("b") / "metrics.json"
        )["pending_choices"]
        self.assertEqual(pending_before["at"], pending_after["at"])

        # Advance past 600s timeout
        self.now += 601
        late = self.fire(sid="b", prompt="选 1")
        self.assertIn("超时", late.get("systemMessage", ""))
        self.assertNotIn("beta_note", late.get("hookSpecificOutput", {}).get("additionalContext", ""))
        metrics = guard.read(
            self.base / "projects" / guard.key(str(self.cwd.resolve())) / guard.key("b") / "metrics.json"
        )
        self.assertNotIn("pending_choices", metrics)
        self.assertNotIn("ambiguous", metrics)

    def test_ambiguous_silent_expiry_and_non_selection(self):
        self.save("a", "alpha_note")
        self.now += 60
        self.save("c", "beta_note")
        # Non-selection clears pending without attaching
        self.fire(sid="b", prompt="继续上次的工作")
        other = self.fire(sid="b", prompt="换个话题聊聊")
        self.assertNotIn("hookSpecificOutput", other)
        metrics = guard.read(
            self.base / "projects" / guard.key(str(self.cwd.resolve())) / guard.key("b") / "metrics.json"
        )
        self.assertNotIn("pending_choices", metrics)
        self.assertNotIn("ambiguous", metrics)

        # Silent expiry on non-selection after 600s
        self.fire(sid="d", prompt="继续上次的工作")
        self.now += 601
        later = self.fire(sid="d", prompt="新任务")
        self.assertNotIn("超时", later.get("systemMessage", ""))
        metrics_d = guard.read(
            self.base / "projects" / guard.key(str(self.cwd.resolve())) / guard.key("d") / "metrics.json"
        )
        self.assertNotIn("pending_choices", metrics_d)
        self.assertNotIn("ambiguous", metrics_d)

    def test_task_vs_casual_qa(self):
        # Qualifying 2-turn task + 1-turn casual Q&A -> auto-resumes long task
        self.save("long", "long_task_result", turns=2)
        self.now += 10
        self.save("short", "casual_qa_result", turns=1)
        ctx = self.resume("r1")
        self.assertIn("long_task_result", ctx)
        self.assertNotIn("casual_qa_result", ctx)

        # Short snapshot referencing long task must NOT hide long task as ancestor
        short_snap_path = (
            self.base / "projects" / guard.key(str(self.cwd.resolve())) / guard.key("short") / "snapshot.json"
        )
        short_snap = guard.read(short_snap_path)
        short_snap.pop("from_id", None)
        # Ensure explicit from_id doesn't trigger rule (b); test rule (c) filtering before ancestors
        project = self.base / "projects" / guard.key(str(self.cwd.resolve()))
        cands = guard.find_candidates(project, None, self.now, {})
        self.assertEqual([c["id"] for c in cands], [guard.key("long")])

        # Two qualifying tasks -> ambiguous
        self.now += 10
        self.save("long2", "second_long_result", turns=2)
        resp = self.fire(sid="r2", prompt="继续上次的工作")
        self.assertIn("Multiple", resp["hookSpecificOutput"]["additionalContext"])

    def test_min_input_threshold_calibration(self):
        self.assertEqual(guard.DEFAULT["min_input"], 50000)

        def write_log(name, input_tokens):
            log = self.home / "sessions" / name
            log.parent.mkdir(parents=True, exist_ok=True)
            event = {
                "type": "event_msg",
                "timestamp": guard.datetime.fromtimestamp(self.now).isoformat(),
                "payload": {
                    "type": "token_count",
                    "info": {
                        "last_token_usage": {
                            "input_tokens": input_tokens,
                            "cached_input_tokens": input_tokens,
                        }
                    },
                    "rate_limits": {},
                },
            }
            log.write_text(json.dumps(event) + "\n", encoding="utf8")
            return str(log)

        # Single-turn casual Q&A with max_input=45000 must NOT qualify
        log_45k = write_log("qa_45k.jsonl", 45000)
        self.fire(sid="qa45", prompt="casual question", transcript_path=log_45k)
        self.fire("Stop", sid="qa45", last_assistant_message="casual_45k_reply")
        project = self.base / "projects" / guard.key(str(self.cwd.resolve()))
        self.assertEqual(guard.find_candidates(project, None, self.now, {}), [])
        self.assertFalse(self.resume("r_none"))

        # Single-turn task with max_input=50000 MUST qualify
        self.now += 10
        log_50k = write_log("task_50k.jsonl", 50000)
        self.fire(sid="t50", prompt="big single turn", transcript_path=log_50k)
        self.fire("Stop", sid="t50", last_assistant_message="big_50k_reply")
        self.assertEqual(
            [c["id"] for c in guard.find_candidates(project, None, self.now, {})],
            [guard.key("t50")],
        )
        self.assertIn("big_50k_reply", self.resume("r_50k"))

        # Two-turn task with max_input=0 also qualifies
        self.now += 10
        self.save("t2", "two_turn_reply", turns=2)
        ids = {c["id"] for c in guard.find_candidates(project, None, self.now, {})}
        self.assertIn(guard.key("t2"), ids)

    def test_legacy_snapshot_compat(self):
        # Legacy v0.2 snapshot without turns or max_input still qualifies
        project = self.base / "projects" / guard.key(str(self.cwd.resolve()))
        guard.write(
            project / guard.key("legacy") / "snapshot.json",
            {"at": self.now - 100, "from_id": None, "start": self.now - 120, "note": "legacy_note"},
        )
        self.assertIn("legacy_note", self.resume("r_legacy"))

    def test_relax_resume_trigger(self):
        self.save("a", "resume_target")
        # Prefix + extra instructions triggers on first message
        r1 = self.fire(sid="b1", prompt="继续上次的工作，然后跑一遍测试")
        self.assertIn("resume_target", r1.get("hookSpecificOutput", {}).get("additionalContext", ""))
        r2 = self.fire(sid="b2", prompt="Resume last task and run tests")
        self.assertIn("resume_target", r2.get("hookSpecificOutput", {}).get("additionalContext", ""))
        # Phrase in middle does NOT trigger
        r3 = self.fire(sid="b3", prompt="帮我继续上次的工作")
        self.assertNotIn("hookSpecificOutput", r3)
        # Non-first message does NOT trigger
        self.fire(sid="b4", prompt="first message")
        r4 = self.fire(sid="b4", prompt="继续上次的工作")
        self.assertNotIn("hookSpecificOutput", r4)

    def test_basic(self):
        guard.write(self.base / "settings.json", {"mode": "basic"})
        self.save()
        self.assertFalse((self.base / "projects").exists())

    def test_stale(self):
        self.save()
        self.now += 86400 * 8
        self.assertFalse(self.resume())

    def test_roles(self):
        guard.write(self.base / "settings.json", {"mode": "pro"})
        self.fire()
        self.fire(prompt="follow up")
        self.fire(
            "SubagentStop", agent_id="role1", last_assistant_message="agentResult"
        )
        self.fire("Stop", last_assistant_message="root")
        self.assertIn("agentResult", self.resume())

    def test_role_history_and_order_across_turns(self):
        guard.write(self.base / "settings.json", {"mode": "pro"})
        # Turn 1: 12 old subagents
        self.fire(sid="a", prompt="turn 1")
        for i in range(12):
            self.fire(
                "SubagentStop",
                sid="a",
                agent_id=f"old_{i:02d}",
                last_assistant_message=f"oldAgent_{i:02d}",
            )
        self.fire("Stop", sid="a", last_assistant_message="turn1_root")
        # Turn 2: 1 new subagent
        self.fire(sid="a", prompt="turn 2")
        self.fire(
            "SubagentStop",
            sid="a",
            agent_id="zzz_new_agent",
            last_assistant_message="freshAgentResult",
        )
        self.fire("Stop", sid="a", last_assistant_message="turn2_root")

        ctx = self.resume("b")
        self.assertIn("turn2_root", ctx)
        self.assertIn("freshAgentResult", ctx)
        self.assertIn("oldAgent_00", ctx)
        self.assertIn("oldAgent_11", ctx)

        # Deterministic descending `at` order when >4 subagents in the same turn
        self.fire(sid="a", prompt="turn 3")
        for i in range(6):
            self.fire(
                "SubagentStop",
                sid="a",
                agent_id=f"t3_{i:02d}",
                last_assistant_message=f"orderAgent_{i:02d}",
            )
        self.fire("Stop", sid="a", last_assistant_message="turn3_root")
        project = self.base / "projects" / guard.key(str(self.cwd.resolve()))
        cand = guard.find_candidates(project, None, self.now, {"mode": "pro"})[0]
        notes = guard.build_notes(cand, "pro", {"mode": "pro"})
        self.assertEqual(len(notes), 20)
        self.assertEqual(
            notes[:5],
            [
                "turn3_root",
                "orderAgent_05",
                "orderAgent_04",
                "orderAgent_03",
                "orderAgent_02",
            ],
        )

    def test_filter(self):
        # False positives preserved untouched
        self.assertEqual(
            guard.excerpt("the bearer of good news"), "the bearer of good news"
        )
        self.assertEqual(guard.excerpt("max_token: 5"), "max_token: 5")
        self.assertEqual(guard.excerpt("时间：10 点"), "时间：10 点")

        # Full-width colon and spaces around separator redacted, surrounding text preserved
        self.assertEqual(
            guard.excerpt("前置 密码：hunter2 后置"), "前置 密码：[REDACTED] 后置"
        )
        self.assertEqual(
            guard.excerpt("前置 密钥 ： abc 后置"), "前置 密钥 ： [REDACTED] 后置"
        )
        self.assertEqual(
            guard.excerpt("前置 token：xyz 后置"), "前置 token：[REDACTED] 后置"
        )

        # Partial redaction preserves surrounding text
        fake_sk = "sk-" + "a1B2" * 6
        self.assertEqual(
            guard.excerpt(f"before {fake_sk} after"), "before [REDACTED] after"
        )
        fake_bearer = "Bearer " + "x9Y8" * 6
        self.assertEqual(
            guard.excerpt(f"Header: {fake_bearer} ok"), "Header: Bearer [REDACTED] ok"
        )
        self.assertEqual(
            guard.excerpt("Check password=example now"),
            "Check password=[REDACTED] now",
        )
        self.assertEqual(
            guard.excerpt("Visit https://example.com/api?page=2&token=abc123&ok=1 please"),
            "Visit https://example.com/api?page=2&token=[REDACTED]&ok=1 please",
        )

        # PEM private key block redacted
        pem = "-----BEGIN RSA PRIVATE KEY-----\nMIIEfake\n-----END RSA PRIVATE KEY-----"
        self.assertEqual(guard.excerpt(f"prefix {pem} suffix"), "prefix [REDACTED] suffix")
        self.assertEqual(guard.excerpt(pem), "")

        # Truncated PEM block redacted to end
        self.assertEqual(guard.excerpt("start -----BEGIN PRIVATE KEY-----\nMIIEcut"), "start [REDACTED]")

        # Full redaction sets filtered_empty and notifies on next prompt (same session)
        self.save(sid="sec", text=fake_sk)
        snap = guard.read(
            self.base / "projects" / guard.key(str(self.cwd.resolve())) / guard.key("sec") / "snapshot.json"
        )
        self.assertTrue(snap.get("filtered_empty"))
        self.assertEqual(snap.get("note"), "")
        next_resp = self.fire(sid="sec", prompt="next question")
        self.assertIn("脱敏", next_resp.get("systemMessage", ""))

        # Cross-session resume when only recent filtered_empty snapshot exists
        cross_resp = self.fire(sid="other_sec", prompt="继续上次的工作")
        self.assertIn("脱敏", cross_resp.get("systemMessage", ""))
        self.assertNotIn("hookSpecificOutput", cross_resp)

        self.assertLess(len(guard.excerpt("a" * 20000)), 1610)

    def test_alert(self):
        self.assertEqual(guard.format_window(300), "5 小时")
        self.assertEqual(guard.format_window(10080), "7 天")
        self.assertEqual(guard.format_window(45), "45 分钟")
        self.assertEqual(guard.format_window(None), "当前")

        same_day = guard.datetime.fromtimestamp(self.now).replace(hour=22, minute=10)
        self.assertEqual(guard.format_reset(same_day.timestamp(), same_day.replace(hour=10).timestamp()), "22:10")
        next_day = same_day.timestamp() + 86400
        self.assertEqual(
            guard.format_reset(next_day, same_day.replace(hour=10).timestamp()),
            guard.datetime.fromtimestamp(next_day).strftime("%m-%d %H:%M"),
        )

        log = self.home / "sessions" / "test.jsonl"
        log.parent.mkdir()
        reset_ts = self.now + 3600
        data = {
            "type": "event_msg",
            "timestamp": guard.datetime.fromtimestamp(self.now).isoformat(),
            "payload": {
                "type": "token_count",
                "info": {
                    "last_token_usage": {
                        "input_tokens": 100000,
                        "cached_input_tokens": 5000,
                    }
                },
                "rate_limits": {
                    "primary": {
                        "used_percent": 87,
                        "resets_at": reset_ts,
                        "window_minutes": 300,
                    }
                },
            },
        }
        log.write_text(json.dumps(data) + "\n{")
        msg = self.fire("PostToolUse", transcript_path=str(log))["systemMessage"]
        self.assertTrue(msg.startswith("QuotaDip｜"))
        self.assertIn("5 小时额度仅剩 13%", msg)
        self.assertIn("qd-handoff", msg)
        self.assertIn("低缓存命中 5.0%", msg)
        self.assertIn("low cache hit", msg)
        self.assertFalse(self.fire("Stop", transcript_path=str(log)))
        self.now += 4000
        msg = self.fire(transcript_path=str(log))["systemMessage"]
        self.assertNotIn("13%", msg)
        self.assertIn("长间隔后恢复", msg)
        self.assertIn("large idle context", msg)

    def test_compaction(self):
        self.save()
        self.fire("PreCompact")
        self.assertEqual(len(list(self.base.rglob("before-compact.json"))), 1)
