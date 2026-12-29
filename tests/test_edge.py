"""Boundary, corruption, safety, concurrency, and performance tests for guard.py."""

import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

GUARD_DIR = Path(__file__).resolve().parents[1] / "autopilot"
GUARD_SCRIPT = GUARD_DIR / "guard.py"
sys.path.insert(0, str(GUARD_DIR))
import guard


def _make_token_event(
    ts_iso,
    input_tokens=10000,
    cached_tokens=5000,
    limit_id="codex",
    used_percent=10,
    resets_at=None,
    window_minutes=300,
):
    usage = {}
    if input_tokens is not None:
        usage["input_tokens"] = input_tokens
    if cached_tokens is not None:
        usage["cached_input_tokens"] = cached_tokens
    rate_limits = {}
    if limit_id is not None:
        rate_limits["limit_id"] = limit_id
    if used_percent is not None and resets_at is not None:
        rate_limits["primary"] = {
            "used_percent": used_percent,
            "resets_at": resets_at,
            "window_minutes": window_minutes,
        }
    return {
        "type": "event_msg",
        "timestamp": ts_iso,
        "payload": {
            "type": "token_count",
            "info": {"last_token_usage": usage},
            "rate_limits": rate_limits,
        },
    }


def _has_quota_or_context_alert(res):
    msg = res.get("systemMessage", "")
    # Ignore the one-time "enabled" notice emitted on first UserPromptSubmit.
    alert_markers = (
        "%",
        "idle",
        "长间隔",
        "缓存命中",
        "low cache",
        "额度",
        "remaining",
    )
    return any(marker in msg.lower() for marker in alert_markers)


class EdgeCases(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.home = self.root / "codex_home"
        self.base = self.home / "quotadip"
        self.sessions = self.home / "sessions"
        self.sessions.mkdir(parents=True)
        self.cwd = self.root / "project"
        self.cwd.mkdir()
        self.now = 1736934199.0

    def fire(self, event="UserPromptSubmit", sid="a", cwd=None, **args):
        self.now += 1
        d = {
            "session_id": sid,
            "hook_event_name": event,
            "cwd": str(self.cwd if cwd is None else cwd),
        }
        d.update(args)
        return guard.handle(d, self.base, self.home, self.now)

    def save_task(self, sid="a", text="completed_snapshot_v1", turns=2, cwd=None):
        """Save a task with >= 2 prompt+stop turns (qualifies before and after W1-2)."""
        for i in range(turns):
            self.fire("UserPromptSubmit", sid=sid, cwd=cwd, prompt=f"step {i + 1}")
            self.fire("Stop", sid=sid, cwd=cwd, last_assistant_message=text)

    def resume(self, sid="b", cwd=None, **kw):
        return (
            self.fire("UserPromptSubmit", sid=sid, cwd=cwd, prompt="继续上次的工作", **kw)
            .get("hookSpecificOutput", {})
            .get("additionalContext", "")
        )

    def write_log(self, name, raw_bytes):
        path = self.sessions / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(raw_bytes)
        return path

    # 1. Hard interrupt without Stop
    def test_hard_interrupt_without_stop(self):
        self.save_task(sid="a", text="last_good_result", turns=2)
        # Start turn 3, then simulate hard interrupt (no Stop event).
        self.fire("UserPromptSubmit", sid="a", prompt="interrupted step 3")
        self.fire("PostToolUse", sid="a")

        ctx = self.resume(sid="b")
        self.assertIn("last_good_result", ctx)

    def test_hard_interrupt_on_first_turn_no_snapshot(self):
        self.fire("UserPromptSubmit", sid="a", prompt="start and crash")
        self.fire("PostToolUse", sid="a")
        self.assertFalse(self.resume(sid="b"))

    # 2. Same project path accessed via symlink
    def test_symlink_project_path_resumes(self):
        link = self.root / "project_link"
        link.symlink_to(self.cwd)

        self.save_task(sid="a", text="symlink_real_to_link", turns=2, cwd=self.cwd)
        ctx = self.resume(sid="b", cwd=link)
        self.assertIn("symlink_real_to_link", ctx)

        # Reverse direction: continue via symlink, resume via real path.
        self.fire("Stop", sid="b", cwd=link, last_assistant_message="symlink_link_to_real")
        ctx2 = self.resume(sid="c", cwd=self.cwd)
        self.assertIn("symlink_link_to_real", ctx2)

        # Must share exactly one hashed project directory.
        projects_dir = self.base / "projects"
        self.assertEqual(len(list(projects_dir.iterdir())), 1)

    # 3. Truncated / corrupted JSONL
    def test_corrupted_jsonl_with_valid_earlier_record(self):
        ts_iso = guard.datetime.fromtimestamp(self.now).isoformat()
        valid = _make_token_event(
            ts_iso,
            input_tokens=12345,
            cached_tokens=6000,
            used_percent=25,
            resets_at=self.now + 3600,
        )
        raw = (
            json.dumps(valid).encode("utf-8")
            + b"\n"
            + b"\xff\xfe\x80invalid utf8\n"
            + b'{"type":"event_msg","payload":{"type":"token_count","info":{"last_'
            + b"\nnot json trailing garbage {{{"
        )
        log = self.write_log("mixed_corrupt.jsonl", raw)
        parsed = guard.sample(str(log), self.home)
        self.assertEqual(parsed.get("n"), 12345)
        self.assertEqual(parsed.get("c"), 6000)
        self.assertIn("primary", parsed)

        res = self.fire("PostToolUse", sid="a", transcript_path=str(log))
        self.assertIsInstance(res, dict)

    def test_completely_corrupt_jsonl_returns_empty(self):
        samples = [
            ("utf8_bad.jsonl", b"\xff\xfe\xfd\x80\x81\x82\n"),
            ("partial.jsonl", b'{"type":"event_msg","payload":{"type":"token_count"'),
            ("garbage.jsonl", b"hello world\n[1,2,3]\n\"str\"\n42\n"),
            ("empty.jsonl", b""),
        ]
        for name, raw in samples:
            with self.subTest(name=name):
                log = self.write_log(name, raw)
                self.assertEqual(guard.sample(str(log), self.home), {})
                res = self.fire("PostToolUse", sid=f"s_{name}", transcript_path=str(log))
                self.assertIsInstance(res, dict)

    # 4. Renamed / missing / wrong-type fields in token_count log
    def test_malformed_token_count_fields_no_crash_no_false_alert(self):
        ts_iso = guard.datetime.fromtimestamp(self.now).isoformat()
        cases = {
            "input_tokens_str": {
                "type": "event_msg",
                "timestamp": ts_iso,
                "payload": {
                    "type": "token_count",
                    "info": {"last_token_usage": {"input_tokens": "abc", "cached_input_tokens": 100}},
                    "rate_limits": {},
                },
            },
            "cached_tokens_str": {
                "type": "event_msg",
                "timestamp": ts_iso,
                "payload": {
                    "type": "token_count",
                    "info": {"last_token_usage": {"input_tokens": 100000, "cached_input_tokens": "xyz"}},
                    "rate_limits": {},
                },
            },
            "resets_at_str": {
                "type": "event_msg",
                "timestamp": ts_iso,
                "payload": {
                    "type": "token_count",
                    "info": {"last_token_usage": {"input_tokens": 1000, "cached_input_tokens": 900}},
                    "rate_limits": {
                        "limit_id": "codex",
                        "primary": {"used_percent": 99, "resets_at": "later", "window_minutes": 300},
                    },
                },
            },
            "missing_last_token_usage": {
                "type": "event_msg",
                "timestamp": ts_iso,
                "payload": {
                    "type": "token_count",
                    "info": {},
                    "rate_limits": {},
                },
            },
            "rate_limits_empty_list": {
                "type": "event_msg",
                "timestamp": ts_iso,
                "payload": {
                    "type": "token_count",
                    "info": {"last_token_usage": {"input_tokens": 1000, "cached_input_tokens": 900}},
                    "rate_limits": [],
                },
            },
            "rate_limits_nonempty_list": {
                "type": "event_msg",
                "timestamp": ts_iso,
                "payload": {
                    "type": "token_count",
                    "info": {"last_token_usage": {"input_tokens": 1000, "cached_input_tokens": 900}},
                    "rate_limits": ["unexpected"],
                },
            },
            "missing_timestamp": {
                "type": "event_msg",
                "payload": {
                    "type": "token_count",
                    "info": {"last_token_usage": {"input_tokens": 100000, "cached_input_tokens": 0}},
                    "rate_limits": {
                        "limit_id": "codex",
                        "primary": {"used_percent": 99, "resets_at": self.now + 3600, "window_minutes": 300},
                    },
                },
            },
            "non_codex_limit_id": _make_token_event(
                ts_iso,
                input_tokens=10000,
                cached_tokens=9000,
                limit_id="other-model",
                used_percent=99,
                resets_at=self.now + 3600,
                window_minutes=300,
            ),
            "renamed_usage_fields": {
                "type": "event_msg",
                "timestamp": ts_iso,
                "payload": {
                    "type": "token_count",
                    "info": {"last_usage": {"prompt_tokens": 999999}},
                    "rate_limits": {"limit_id": "codex"},
                },
            },
        }
        for name, event in cases.items():
            with self.subTest(case=name):
                log = self.write_log(f"case_{name}.jsonl", (json.dumps(event) + "\n").encode("utf-8"))
                # PostToolUse triggers sample() and alert() immediately.
                res = self.fire("PostToolUse", sid=f"sid_{name}", transcript_path=str(log))
                self.assertIsInstance(res, dict)
                self.assertFalse(
                    _has_quota_or_context_alert(res),
                    f"Unexpected alert for {name}: {res}",
                )

    # 5. Corrupt settings.json
    def test_corrupt_settings_disables_storage(self):
        cases = [
            ("truncated", '{"mode": "pro"'),
            ("array", "[]"),
            ("string", '"basic"'),
            ("number", "123"),
        ]
        for idx, (label, raw) in enumerate(cases):
            with self.subTest(case=label):
                case_home = self.root / f"settings_{idx}"
                case_base = case_home / "quotadip"
                case_base.mkdir(parents=True)
                (case_base / "settings.json").write_text(raw, encoding="utf-8")
                case_cwd = self.root / f"settings_proj_{idx}"
                case_cwd.mkdir()

                now = 1736934200.0
                for step in range(2):
                    now += 1
                    guard.handle(
                        {
                            "session_id": "s1",
                            "hook_event_name": "UserPromptSubmit",
                            "cwd": str(case_cwd),
                            "prompt": f"work {step}",
                        },
                        case_base,
                        case_home,
                        now,
                    )
                    now += 1
                    guard.handle(
                        {
                            "session_id": "s1",
                            "hook_event_name": "Stop",
                            "cwd": str(case_cwd),
                            "last_assistant_message": f"smart_fallback_{label}",
                        },
                        case_base,
                        case_home,
                        now,
                    )
                now += 1
                res = guard.handle(
                    {
                        "session_id": "s2",
                        "hook_event_name": "UserPromptSubmit",
                        "cwd": str(case_cwd),
                        "prompt": "继续上次的工作",
                    },
                    case_base,
                    case_home,
                    now,
                )
                ctx = res.get("hookSpecificOutput", {}).get("additionalContext", "")
                self.assertFalse(ctx)
                self.assertFalse((case_base/"projects").exists())

    # 6. Home directory and filesystem root write zero files
    def test_home_and_root_dirs_write_nothing(self):
        home_dir = Path.home()
        home_link = self.root / "link_to_home"
        root_link = self.root / "link_to_root"
        home_link.symlink_to(home_dir)
        root_link.symlink_to(Path("/"))

        forbidden_cwds = [
            str(home_dir),
            "/",
            str(home_link),
            str(root_link),
        ]
        events = [
            ("UserPromptSubmit", {"prompt": "继续上次的工作"}),
            ("PostToolUse", {}),
            ("Stop", {"last_assistant_message": "should not be written"}),
            ("SubagentStop", {"agent_id": "sub1", "last_assistant_message": "no"}),
            ("PreCompact", {}),
        ]
        for idx, cwd in enumerate(forbidden_cwds):
            for event_name, extra in events:
                with self.subTest(cwd=cwd, event=event_name):
                    payload = {
                        "session_id": f"forbid_{idx}",
                        "hook_event_name": event_name,
                        "cwd": cwd,
                    }
                    payload.update(extra)
                    res = guard.handle(payload, self.base, self.home, self.now + idx + 1)
                    self.assertEqual(res, {})
        projects = self.base / "projects"
        self.assertFalse(projects.exists())

    # 7. Concurrent hooks writing the same metrics.json
    def test_concurrent_hooks_threads_valid_metrics(self):
        errors = []
        barrier = threading.Barrier(8)

        def worker(i):
            try:
                barrier.wait(timeout=5)
                for j in range(10):
                    guard.handle(
                        {
                            "session_id": "shared_thread_sid",
                            "hook_event_name": "UserPromptSubmit" if j % 2 == 0 else "Stop",
                            "cwd": str(self.cwd),
                            "prompt": f"msg {i}-{j}",
                            "last_assistant_message": f"reply {i}-{j}",
                        },
                        self.base,
                        self.home,
                        self.now + i * 0.01 + j,
                    )
            except Exception as exc:
                errors.append(exc)

        threads = [threading.Thread(target=worker, args=(i,)) for i in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=15)

        self.assertEqual(errors, [])
        folder = self.base / "projects" / guard.key(str(self.cwd.resolve())) / guard.key("shared_thread_sid")
        metrics_path = folder / "metrics.json"
        self.assertTrue(metrics_path.is_file())
        data = json.loads(metrics_path.read_text(encoding="utf-8"))
        self.assertIsInstance(data, dict)
        self.assertIn("checked", data)
        self.assertEqual(data["turns"],40 if "thread" in self._testMethodName else 4)
        # No leftover NamedTemporaryFile temp files after atomic os.replace.
        leftovers = [p.name for p in folder.iterdir() if not p.name.endswith(".json")]
        self.assertEqual(leftovers, [])

    def test_concurrent_hooks_subprocesses_valid_metrics(self):
        guard.write(self.base / "settings.json", {"mode":"smart"})
        env = dict(os.environ)
        env["CODEX_HOME"] = str(self.home)
        procs = []
        for i in range(8):
            payload = json.dumps(
                {
                    "session_id": "shared_proc_sid",
                    "hook_event_name": "UserPromptSubmit" if i % 2 == 0 else "Stop",
                    "cwd": str(self.cwd),
                    "prompt": f"proc {i}",
                    "last_assistant_message": f"proc_reply {i}",
                }
            )
            p = subprocess.Popen(
                [sys.executable, "-B", str(GUARD_SCRIPT)],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                env=env,
                text=True,
            )
            procs.append((p, payload))

        for p, payload in procs:
            out, err = p.communicate(input=payload, timeout=15)
            self.assertEqual(p.returncode, 0, msg=err)
            self.assertIsInstance(json.loads(out), dict)

        folder = self.base / "projects" / guard.key(str(self.cwd.resolve())) / guard.key("shared_proc_sid")
        metrics_path = folder / "metrics.json"
        self.assertTrue(metrics_path.is_file())
        data = json.loads(metrics_path.read_text(encoding="utf-8"))
        self.assertIsInstance(data, dict)
        self.assertIn("checked", data)
        self.assertEqual(data["turns"],40 if "thread" in self._testMethodName else 4)
        leftovers = [p.name for p in folder.iterdir() if not p.name.endswith(".json")]
        self.assertEqual(leftovers, [])

    def test_format_reset_overflow_fallback(self):
        for bad_ts in (1e20, -1e18, float("inf")):
            with self.subTest(bad_ts=bad_ts):
                self.assertEqual(guard.format_reset(bad_ts, self.now), str(bad_ts))
        # alert() must also survive an overflow resets_at value without crashing
        sample = {
            "ts": self.now,
            "n": 1000,
            "c": 800,
            "primary": [5, 1e20, 300],
        }
        notices = guard.alert(sample, self.now, {}, guard.DEFAULT)
        self.assertEqual(len(notices), 1)
        self.assertIn(str(1e20), notices[0][1])

    def test_non_numeric_timestamps_skipped(self):
        project = self.base / "projects" / guard.key(str(self.cwd.resolve()))
        # Valid snapshot with mixed valid/invalid role-*.json files
        valid_dir = project / "valid_sess"
        valid_snap = {
            "at": self.now - 10,
            "start": self.now - 60,
            "turns": 2,
            "max_input": 0,
            "note": "valid_snapshot_note",
        }
        guard.write(valid_dir / "snapshot.json", valid_snap)
        guard.write(valid_dir / "role-badstr.json", {"at": "bad", "note": "skip_str"})
        guard.write(valid_dir / "role-badbool.json", {"at": True, "note": "skip_bool"})
        guard.write(valid_dir / "role-badnone.json", {"at": None, "note": "skip_none"})
        guard.write(
            valid_dir / "role-good.json",
            {"at": self.now - 20, "note": "good_role_note"},
        )

        # Invalid snapshot timestamps
        for idx, bad_at in enumerate(("bad", True, None)):
            bad_dir = project / f"bad_sess_{idx}"
            guard.write(
                bad_dir / "snapshot.json",
                {"at": bad_at, "turns": 2, "note": f"bad_snap_{idx}"},
            )
        # filtered_empty snapshot with non-numeric timestamp
        guard.write(
            project / "bad_filtered" / "snapshot.json",
            {"at": "not_a_number", "filtered_empty": True, "note": ""},
        )

        cands = guard.find_candidates(project, None, self.now, guard.DEFAULT)
        self.assertEqual([c["id"] for c in cands], ["valid_sess"])

        notes = guard.build_notes(cands[0], "pro", guard.DEFAULT)
        self.assertEqual(notes, ["valid_snapshot_note", "good_role_note"])

        self.assertFalse(
            guard.has_recent_filtered_empty(project, None, self.now, guard.DEFAULT)
        )
        # Snapshot with non-numeric `at` passed directly to build_notes returns main note only
        self.assertEqual(
            guard.build_notes(
                {"path": valid_dir / "snapshot.json", "snapshot": {"at": "bad", "note": "main_only"}},
                "pro",
                guard.DEFAULT,
            ),
            ["main_only"],
        )

    # W3-2 Performance test
    def test_performance_large_log_and_200_sessions(self):
        # Create >= 512 KiB rollout JSONL with a valid token_count near the start
        # of the 512 KiB tail window so sample() must scan almost the entire tail.
        ts_iso = guard.datetime.fromtimestamp(self.now).isoformat()
        token_line = (
            json.dumps(
                _make_token_event(
                    ts_iso,
                    input_tokens=60000,
                    cached_tokens=45000,
                    used_percent=30,
                    resets_at=self.now + 7200,
                    window_minutes=300,
                )
            )
            + "\n"
        ).encode("utf-8")
        filler_line = (
            json.dumps({"type": "response_item", "payload": {"text": "x" * 900}}) + "\n"
        ).encode("utf-8")
        prefix = filler_line * 150  # ~140 KiB before the 512 KiB tail
        tail_filler = filler_line * 540  # ~505 KiB after token_count
        raw = prefix + token_line + tail_filler
        self.assertGreaterEqual(len(raw), 512 * 1024)
        log = self.write_log("2025/01/15/rollout-perf.jsonl", raw)

        # Create 200 historical session dirs in the same project forming a single
        # chain ending in 1 leaf snapshot so find_candidates reads all 200 files
        # and UserPromptSubmit resume also invokes build_notes.
        project = self.base / "projects" / guard.key(str(self.cwd.resolve()))
        prev_id = None
        base_at = self.now - 3600
        for i in range(200):
            sid_hash = guard.key(f"hist_{i}")
            sdir = project / sid_hash
            sdir.mkdir(parents=True, exist_ok=True)
            snap = {
                "at": base_at + i,
                "from_id": prev_id,
                "start": base_at + i - 5,
                "turns": 2,
                "max_input": 25000,
                "note": f"historical task summary #{i} " + ("detail " * 20),
            }
            (sdir / "snapshot.json").write_text(json.dumps(snap), encoding="utf-8")
            (sdir / "metrics.json").write_text(
                json.dumps({"checked": base_at + i, "turns": 2, "max_input": 25000}),
                encoding="utf-8",
            )
            prev_id = sid_hash

        # Warm ready.json so first-run notice isn't mixed into the resume measurement.
        (self.base / "ready.json").write_text(json.dumps({"at": base_at}), encoding="utf-8")

        # 1) UserPromptSubmit (resume across 200 historical session dirs)
        t0 = time.perf_counter()
        res_resume = guard.handle(
            {
                "session_id": "perf_resume_sid",
                "hook_event_name": "UserPromptSubmit",
                "cwd": str(self.cwd),
                "prompt": "继续上次的工作",
            },
            self.base,
            self.home,
            self.now + 10,
        )
        ms_resume = (time.perf_counter() - t0) * 1000.0
        self.assertIn("historical task summary #199", json.dumps(res_resume, ensure_ascii=False))

        # 2) PostToolUse (full 512 KiB JSONL tail scan, no cooldown throttle)
        t0 = time.perf_counter()
        guard.handle(
            {
                "session_id": "perf_tool_sid",
                "hook_event_name": "PostToolUse",
                "cwd": str(self.cwd),
                "transcript_path": str(log),
            },
            self.base,
            self.home,
            self.now + 11,
        )
        ms_tool = (time.perf_counter() - t0) * 1000.0

        # 3) Stop (full 512 KiB JSONL tail scan + snapshot/metrics atomic write)
        t0 = time.perf_counter()
        guard.handle(
            {
                "session_id": "perf_tool_sid",
                "hook_event_name": "Stop",
                "cwd": str(self.cwd),
                "transcript_path": str(log),
                "last_assistant_message": "performance test reply " + ("ok " * 50),
            },
            self.base,
            self.home,
            self.now + 12,
        )
        ms_stop = (time.perf_counter() - t0) * 1000.0

        print(
            f"\n[PERF] log={len(raw)} bytes, hist_dirs=200 | "
            f"UserPromptSubmit(resume)={ms_resume:.2f}ms, "
            f"PostToolUse={ms_tool:.2f}ms, "
            f"Stop={ms_stop:.2f}ms",
            flush=True,
        )
        self.assertLess(ms_resume, 200.0)
        self.assertLess(ms_tool, 200.0)
        self.assertLess(ms_stop, 200.0)


if __name__ == "__main__":
    unittest.main()
