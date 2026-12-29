"""Unit tests for quotadip.py CLI and diagnostics (W2-1..W2-4).

All tests use isolated temporary directories and synthetic data only.
"""

from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timedelta
import hashlib
import io
import json
import os
from pathlib import Path
import stat
import sys
import tempfile
import unittest
from unittest import mock

DEV_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(DEV_ROOT))
sys.path.insert(0, str(DEV_ROOT / "autopilot"))

import guard
import quotadip


def _write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf8")


def _tree_digest(root):
    root = Path(root)
    if not root.exists():
        return {}
    digest = {}
    for p in sorted(root.rglob("*")):
        rel = str(p.relative_to(root))
        if p.is_symlink():
            digest[rel] = ("symlink", os.readlink(p))
        elif p.is_dir():
            digest[rel] = ("dir", "")
        elif p.is_file():
            h = hashlib.sha256(p.read_bytes()).hexdigest()
            digest[rel] = ("file", h)
    return digest


def _make_executable(path, content):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


def _make_rollout(path, include_token_count=True, secret_marker="PRIVATE_LOG_TEXT"):
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = [
        json.dumps(
            {
                "timestamp": "2025-01-15T10:00:00Z",
                "type": "event_msg",
                "payload": {"type": "agent_message", "text": secret_marker},
            }
        )
    ]
    if include_token_count:
        lines.append(
            json.dumps(
                {
                    "timestamp": "2025-01-15T10:01:00Z",
                    "type": "event_msg",
                    "payload": {
                        "type": "token_count",
                        "info": {
                            "last_token_usage": {
                                "input_tokens": 30000,
                                "cached_input_tokens": 18000,
                            }
                        },
                        "rate_limits": {
                            "limit_id": "codex",
                            "primary": {
                                "used_percent": 25,
                                "resets_at": 1736943200,
                                "window_minutes": 300,
                            },
                        },
                    },
                }
            )
        )
    path.write_text("\n".join(lines) + "\n", encoding="utf8")


def _make_fake_root(tmp, version="0.2.0"):
    fake_root = Path(tmp) / "checkout"
    _write_json(
        fake_root / "plugins" / "quotadip" / ".codex-plugin" / "plugin.json",
        {"name": "quotadip", "version": version},
    )
    return fake_root


def _make_healthy_home(tmp, version="0.2.0"):
    home = Path(tmp) / "codex_home"
    home.mkdir(parents=True, exist_ok=True)
    _write_json(home/"quotadip/settings.json", {"mode":"pro"})
    config = """[hooks.state]
"quotadip@quotadip:UserPromptSubmit" = "trusted"
"quotadip@quotadip:PreCompact" = "trusted"
"quotadip@quotadip:PostToolUse" = "trusted"
"quotadip@quotadip:SubagentStop" = "trusted"
"quotadip@quotadip:Stop" = "trusted"
"""
    (home / "config.toml").write_text(config, encoding="utf8")
    _write_json(
        home
        / "plugins"
        / "cache"
        / "quotadip"
        / "quotadip"
        / version
        / ".codex-plugin"
        / "plugin.json",
        {"name": "quotadip", "version": version},
    )
    _make_rollout(
        home / "sessions" / "2025" / "01" / "rollout-001.jsonl",
        include_token_count=True,
    )
    return home


class StatusTests(unittest.TestCase):
    def test_prefers_older_session_with_sample_over_newer_mtime_without_sample(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp) / "quotadip"
            now_dt = datetime(2025, 1, 15, 12, 0, 0)
            now_ts = now_dt.timestamp()
            same_day_reset = datetime(2025, 1, 15, 16, 45, 0).timestamp()
            next_day_reset = (now_dt + timedelta(days=2)).replace(
                hour=9, minute=15, second=0
            ).timestamp()

            proj = base / "projects" / guard.key("/work/alpha")
            older = proj / "aaaa1111"
            newer = proj / "bbbb2222"

            older_metrics = older / "metrics.json"
            newer_metrics = newer / "metrics.json"
            _write_json(
                older_metrics,
                {
                    "checked": now_ts - 600,
                    "latest": {
                        "ts": now_ts - 610,
                        "n": 40000,
                        "c": 30000,
                        "primary": [72.5, same_day_reset, 300],
                        "secondary": [88, next_day_reset, 10080],
                    },
                    "notice": {"at": now_ts - 600, "text": "长间隔后恢复预警"},
                },
            )
            _write_json(
                older / "snapshot.json",
                {
                    "at": now_ts - 500,
                    "note": "SECRET_SNAPSHOT_NOTE_MUST_NOT_APPEAR",
                },
            )
            _write_json(
                newer_metrics,
                {
                    "checked": now_ts - 10,
                    "latest": None,
                },
            )
            os.utime(older_metrics, (now_ts - 600, now_ts - 600))
            os.utime(newer_metrics, (now_ts - 5, now_ts - 5))

            out = quotadip.format_status(base, now=now_ts, cfg={"mode": "smart"})
            self.assertIn("Projects: 1 · Observed sessions: 2", out)
            self.assertIn("input=40000", out)
            self.assertIn("cached=30000", out)
            self.assertIn("5 小时", out)
            self.assertIn("72.5%", out)
            self.assertIn("16:45", out)
            self.assertIn("7 天", out)
            self.assertIn("88%", out)
            self.assertIn(
                datetime.fromtimestamp(next_day_reset).strftime("%m-%d %H:%M"), out
            )
            self.assertIn("长间隔后恢复预警", out)
            self.assertIn(
                datetime.fromtimestamp(now_ts - 500).isoformat(timespec="seconds"), out
            )
            self.assertNotIn("Last sample: none", out)
            self.assertNotIn("null", out.lower())
            self.assertNotIn("SECRET_SNAPSHOT_NOTE_MUST_NOT_APPEAR", out)

    def test_custom_window_label_and_no_sample_fallback_and_multi_project(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp) / "quotadip"
            now_ts = datetime(2025, 1, 15, 12, 0, 0).timestamp()
            reset_ts = datetime(2025, 1, 15, 12, 30, 0).timestamp()

            proj1 = base / "projects" / guard.key("/work/p1")
            _write_json(
                proj1 / "s1" / "metrics.json",
                {
                    "checked": now_ts - 30,
                    "latest": {
                        "ts": now_ts - 30,
                        "n": 1000,
                        "c": 500,
                        "primary": [15, reset_ts, 45],
                    },
                },
            )
            proj2 = base / "projects" / guard.key("/work/p2")
            _write_json(proj2 / "s2" / "metrics.json", {"checked": now_ts - 20})

            out = quotadip.format_status(base, now=now_ts, cfg={"mode": "pro"})
            self.assertIn("Projects: 2 · Observed sessions: 2", out)
            self.assertIn("45 分钟", out)
            self.assertIn("15%", out)
            self.assertIn("12:30", out)
            self.assertIn("Last sample: none", out)


class PreviewTests(unittest.TestCase):
    def test_preview_zero_one_multiple_and_different_cwd_and_readonly(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp) / "quotadip"
            now_ts = 1736933200.0
            cwd_empty = Path(tmp) / "proj_empty"
            cwd_one = Path(tmp) / "proj_one"
            cwd_many = Path(tmp) / "proj_many"
            for d in (cwd_empty, cwd_one, cwd_many):
                d.mkdir()

            # 1 candidate (v0.3 format with turns=2, max_input=25000)
            note_one = "Line one   with   spaces\nLine two " + ("A" * 80)
            _write_json(
                base / "projects" / guard.key(str(cwd_one.resolve())) / "cand1" / "snapshot.json",
                {
                    "at": now_ts - 100,
                    "turns": 2,
                    "max_input": 25000,
                    "note": note_one,
                },
            )

            # 4 candidates (legacy format omitting both turns and max_input)
            many_proj = base / "projects" / guard.key(str(cwd_many.resolve()))
            for i in range(4):
                _write_json(
                    many_proj / f"multi{i}" / "snapshot.json",
                    {
                        "at": now_ts - (100 + i * 10),
                        "note": f"Candidate\n  number {i} " + ("x" * 60),
                    },
                )

            before = _tree_digest(base)

            # 0 candidates
            out_zero = quotadip.preview_project(
                base, cwd=str(cwd_empty), now=now_ts, cfg={"mode": "smart"}
            )
            self.assertIn("Candidates: 0", out_zero)

            # 1 candidate
            out_one = quotadip.preview_project(
                base, cwd=str(cwd_one), now=now_ts, cfg={"mode": "smart"}
            )
            self.assertIn("Candidates: 1", out_one)
            self.assertIn("cand1", out_one)
            self.assertIn(f"len={len(note_one)}", out_one)
            self.assertIn(" ".join(note_one.split())[:60], out_one)

            # >1 candidates (4 -> shows at most 3)
            out_many = quotadip.preview_project(
                base, cwd=str(cwd_many), now=now_ts, cfg={"mode": "smart"}
            )
            self.assertIn("Candidates: 4", out_many)
            self.assertIn("multi0", out_many)
            self.assertIn("multi1", out_many)
            self.assertIn("multi2", out_many)
            self.assertNotIn("multi3", out_many)
            self.assertIn("Candidate number 0", out_many)

            # Strictly read-only: tree and SHA-256 hashes unchanged
            after = _tree_digest(base)
            self.assertEqual(before, after)

            # Non-existent base must not be created
            missing_base = Path(tmp) / "does_not_exist"
            out_missing = quotadip.preview_project(
                missing_base, cwd=str(cwd_empty), now=now_ts, cfg={"mode": "smart"}
            )
            self.assertIn("Candidates: 0", out_missing)
            self.assertFalse(missing_base.exists())


class PurgeTests(unittest.TestCase):
    def test_rejects_non_positive_older_than(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp) / "quotadip"
            for bad in (0, -1, -30, False):
                with self.assertRaises(ValueError):
                    quotadip.purge_sessions(base, older_than=bad)

    def test_dry_run_and_scoped_and_unscoped_delete(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp) / "quotadip"
            now_ts = 1736933200.0
            old_ts = now_ts - 15 * 86400
            new_ts = now_ts - 1 * 86400

            cwd_a = Path(tmp) / "proj_a"
            cwd_b = Path(tmp) / "proj_b"
            cwd_a.mkdir()
            cwd_b.mkdir()

            proj_a = base / "projects" / guard.key(str(cwd_a.resolve()))
            proj_b = base / "projects" / guard.key(str(cwd_b.resolve()))
            _write_json(proj_a / "old_a" / "snapshot.json", {"at": old_ts, "note": "a" * 200})
            _write_json(proj_b / "old_b" / "snapshot.json", {"at": old_ts, "note": "b" * 100})
            _write_json(proj_b / "new_b" / "snapshot.json", {"at": new_ts, "note": "c" * 100})
            empty_proj = base / "projects" / "untouched_empty"
            empty_proj.mkdir(parents=True)

            # Dry-run unscoped deletes nothing
            dry = quotadip.purge_sessions(base, older_than=7, yes=False, now=now_ts)
            self.assertTrue(dry["dry_run"])
            self.assertEqual(len(dry["eligible"]), 2)
            self.assertGreater(dry["total_bytes"], 300)
            self.assertIn("bytes", dry["output"])
            self.assertTrue((proj_a / "old_a").exists())
            self.assertTrue((proj_b / "old_b").exists())

            # Scoped delete (--cwd proj_a) removes old_a and empty proj_a, leaves proj_b intact
            res_a = quotadip.purge_sessions(
                base, older_than=7, cwd=str(cwd_a), yes=True, now=now_ts
            )
            self.assertEqual(len(res_a["deleted_sessions"]), 1)
            self.assertFalse((proj_a / "old_a").exists())
            self.assertFalse(proj_a.exists())
            self.assertTrue((proj_b / "old_b").exists())
            self.assertTrue((proj_b / "new_b").exists())
            self.assertTrue(empty_proj.exists())

            # Unscoped delete removes old_b, keeps new_b and proj_b
            res_all = quotadip.purge_sessions(base, older_than=7, yes=True, now=now_ts)
            self.assertEqual(len(res_all["deleted_sessions"]), 1)
            self.assertFalse((proj_b / "old_b").exists())
            self.assertTrue((proj_b / "new_b").exists())
            self.assertTrue(proj_b.exists())
            # Unrelated empty project dir is not removed
            self.assertTrue(empty_proj.exists())

    def test_symlink_and_out_of_bounds_refusal(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp) / "quotadip"
            outside_target = Path(tmp) / "outside_secret_dir"
            outside_target.mkdir()
            outside_file = outside_target / "keep.txt"
            outside_file.write_text("DO_NOT_DELETE", encoding="utf8")

            now_ts = 1736933200.0
            old_ts = now_ts - 20 * 86400
            projects_dir = base / "projects"
            real_proj = projects_dir / guard.key("/work/real")
            real_proj.mkdir(parents=True)

            # Symlinked session dir pointing outside projects_root
            sym_sess = real_proj / "sym_outside"
            sym_sess.symlink_to(outside_target)

            # Symlinked project dir pointing outside projects_root
            sym_proj = projects_dir / "sym_proj"
            sym_proj.symlink_to(outside_target)

            # Out-of-bounds helper check for non-symlink external path
            ok, reason = quotadip._validate_purge_target(
                outside_target, projects_dir.resolve()
            )
            self.assertFalse(ok)
            self.assertIn("out-of-bounds", reason)

            res = quotadip.purge_sessions(base, older_than=7, yes=True, now=now_ts)
            self.assertEqual(len(res["deleted_sessions"]), 0)
            self.assertGreaterEqual(len(res["refused"]), 2)
            self.assertTrue(outside_target.exists())
            self.assertEqual(outside_file.read_text(encoding="utf8"), "DO_NOT_DELETE")
            self.assertTrue(sym_sess.is_symlink())
            self.assertTrue(sym_proj.is_symlink())

            # Symlinked session dir pointing INSIDE projects_root is also refused
            inner_target = real_proj / "real_old"
            _write_json(inner_target / "snapshot.json", {"at": old_ts, "note": "x"})
            sym_inner = real_proj / "sym_inner"
            sym_inner.symlink_to(inner_target)
            res2 = quotadip.purge_sessions(base, older_than=1, yes=False, now=now_ts)
            self.assertTrue(any("sym_inner" in r for r in res2["refused"]))
            self.assertEqual(len(res2["eligible"]), 1)

            # Symlinked projects root itself is refused
            sym_base = Path(tmp) / "sym_base"
            (sym_base).mkdir()
            (sym_base / "projects").symlink_to(outside_target)
            res3 = quotadip.purge_sessions(sym_base, older_than=1, yes=True, now=now_ts)
            self.assertEqual(len(res3["refused"]), 1)
            self.assertTrue(outside_file.exists())

    def test_mtime_fallback_when_json_has_no_timestamps(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp) / "quotadip"
            now_ts = 1736933200.0
            old_ts = now_ts - 10 * 86400
            sdir = base / "projects" / "p1" / "s_old"
            sdir.mkdir(parents=True)
            f = sdir / "notes.txt"
            f.write_text("hello", encoding="utf8")
            os.utime(f, (old_ts, old_ts))
            os.utime(sdir, (old_ts, old_ts))

            res = quotadip.purge_sessions(base, older_than=7, yes=False, now=now_ts)
            self.assertEqual(len(res["eligible"]), 1)
            self.assertEqual(res["total_bytes"], 5)


class DoctorTests(unittest.TestCase):
    def setUp(self):
        server=mock.patch.object(quotadip,"hook_records",return_value=[])
        self.records=server.start()
        self.addCleanup(server.stop)

    def test_all_checks_pass_and_no_log_content_printed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = _make_fake_root(tmp, "0.2.0")
            home = _make_healthy_home(tmp, "0.2.0")
            self.records.return_value=[dict(pluginId="quotadip-autopilot@quotadip",eventName=x,enabled=True,trustStatus="trusted",sourcePath="/plugins/0.2.0/hooks/hooks.json") for x in quotadip.EVENTS]
            _write_json(home/"quotadip/projects/test/a/metrics.json",dict(checked=1736933200,version=guard.VERSION))
            before = _tree_digest(home)

            res = quotadip.run_doctor(home=home, root=root, gui_path=quotadip.GUI_PATH)
            self.assertTrue(res["ok"], res["output"])
            self.assertEqual(res["exit_code"], 0)
            self.assertEqual(len(res["checks"]), 5)
            self.assertTrue(all(ok for ok, _, _ in res["checks"]))
            self.assertNotIn("PRIVATE_LOG_TEXT", res["output"])
            self.assertEqual(before, _tree_digest(home))

    def test_check1_gui_python_failures(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = _make_fake_root(tmp)
            home = _make_healthy_home(tmp)

            # Missing python3 in empty dir
            empty_bin = Path(tmp) / "empty_bin"
            empty_bin.mkdir()
            res_missing = quotadip.run_doctor(home=home, root=root, gui_path=str(empty_bin))
            self.assertFalse(res_missing["ok"])
            self.assertEqual(res_missing["exit_code"], 1)
            self.assertFalse(res_missing["checks"][0][0])

            # macOS Command Line Developer Tools stub
            stub_bin = Path(tmp) / "stub_bin"
            _make_executable(
                stub_bin / "python3",
                "#!/bin/sh\necho 'xcode-select: note: No developer tools were found' >&2\nexit 1\n",
            )
            res_stub = quotadip.run_doctor(home=home, root=root, gui_path=str(stub_bin))
            self.assertFalse(res_stub["checks"][0][0])
            self.assertIn("Command Line Developer Tools", res_stub["checks"][0][2])

            # Python < 3.9
            old_bin = Path(tmp) / "old_bin"
            _make_executable(
                old_bin / "python3",
                "#!/bin/sh\necho '3.8.18'\nexit 2\n",
            )
            res_old = quotadip.run_doctor(home=home, root=root, gui_path=str(old_bin))
            self.assertFalse(res_old["checks"][0][0])
            self.assertIn("3.8.18", res_old["checks"][0][2])

    def test_check2_config_toml_formats_and_failures(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = _make_fake_root(tmp)
            home = _make_healthy_home(tmp)

            # Format 2: [hooks.state.*quotadip*] subtable headers
            (home / "config.toml").write_text(
                "\n".join(
                    f'[hooks.state."quotadip@quotadip:{ev}"]\nstatus = "trusted"\n'
                    for ev in ("UserPromptSubmit", "PreCompact", "PostToolUse", "SubagentStop", "Stop")
                ),
                encoding="utf8",
            )
            self.assertTrue(quotadip._check_config_hooks(home)[0])

            # Format 3: [hooks.state.*] subtables containing quotadip in body
            (home / "config.toml").write_text(
                "\n".join(
                    f'[hooks.state.entry_{i}]\nplugin = "quotadip@quotadip"\nstatus = "trusted"\n'
                    for i in range(5)
                ),
                encoding="utf8",
            )
            self.assertTrue(quotadip._check_config_hooks(home)[0])

            # Format 4: dotted hooks.state.*quotadip* keys
            (home / "config.toml").write_text(
                "\n".join(
                    f'hooks.state."quotadip@quotadip:ev{i}".trusted = true'
                    for i in range(5)
                ),
                encoding="utf8",
            )
            self.assertTrue(quotadip._check_config_hooks(home)[0])

            # Format 5: single-line inline tables (top-level and under [hooks])
            inline_entries = ", ".join(
                f'"quotadip@quotadip:ev{i}" = "trusted"' for i in range(5)
            )
            (home / "config.toml").write_text(
                f'hooks.state = {{ {inline_entries}, "other:Stop" = "trusted" }}\n',
                encoding="utf8",
            )
            ok_inline, _, detail_inline = quotadip._check_config_hooks(home)
            self.assertTrue(ok_inline)
            self.assertIn("5 条", detail_inline)

            nested_entries = ", ".join(
                f'e{i} = {{ plugin = "quotadip@quotadip", status = "trusted" }}'
                for i in range(5)
            )
            (home / "config.toml").write_text(
                f"[hooks]\nstate = {{ {nested_entries} }}\n",
                encoding="utf8",
            )
            ok_nested, _, detail_nested = quotadip._check_config_hooks(home)
            self.assertTrue(ok_nested)
            self.assertIn("5 条", detail_nested)

            (home / "config.toml").write_text(
                'hooks.state = { "quotadip:a" = "trusted", "quotadip:b" = "trusted", "quotadip:c" = "trusted" }\n',
                encoding="utf8",
            )
            ok_short, _, detail_short = quotadip._check_config_hooks(home)
            self.assertFalse(ok_short)
            self.assertIn("3/5", detail_short)

            # Fail: fewer than 5 (comments and [marketplace] must not count)
            (home / "config.toml").write_text(
                """[marketplace]
quotadip = "x"
[hooks.state]
"quotadip@quotadip:Stop" = "trusted"
"quotadip@quotadip:PreCompact" = "trusted"
# "quotadip@quotadip:PostToolUse" = "trusted"
# "quotadip@quotadip:SubagentStop" = "trusted"
# "quotadip@quotadip:UserPromptSubmit" = "trusted"
""",
                encoding="utf8",
            )
            ok, _, detail = quotadip._check_config_hooks(home)
            self.assertFalse(ok)
            self.assertIn("2/5", detail)

            # Fail: missing config.toml
            (home / "config.toml").unlink()
            res = quotadip.run_doctor(home=home, root=root, gui_path=quotadip.GUI_PATH)
            self.assertFalse(res["ok"])
            self.assertEqual(res["exit_code"], 1)
            self.assertFalse(res["checks"][1][0])

    def test_check3_plugin_cache_missing_and_mismatch(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = _make_fake_root(tmp, "0.3.0")
            home = _make_healthy_home(tmp, "0.2.0")

            # Mismatched version
            ok, _, detail = quotadip._check_plugin_cache(home, root)
            self.assertFalse(ok)
            self.assertIn("需重新安装", detail)

            # Missing cache dir
            home_no_cache = Path(tmp) / "home_no_cache"
            home_no_cache.mkdir()
            ok2, _, detail2 = quotadip._check_plugin_cache(home_no_cache, root)
            self.assertFalse(ok2)
            self.assertIn("需重新安装", detail2)

    def test_check4_rollout_failures_and_symlink_skip(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "codex_home"
            sessions = home / "sessions"
            sessions.mkdir(parents=True)

            # No rollout files
            self.assertFalse(quotadip._check_latest_rollout(home)[0])

            # Rollout without token_count
            bad_rollout = sessions / "rollout-bad.jsonl"
            _make_rollout(bad_rollout, include_token_count=False)
            self.assertFalse(quotadip._check_latest_rollout(home)[0])

            # Valid real rollout + newer symlinked rollout -> symlink skipped, real one passes
            outside = Path(tmp) / "outside_rollout.jsonl"
            _make_rollout(outside, include_token_count=False)
            good_rollout = sessions / "rollout-good.jsonl"
            _make_rollout(good_rollout, include_token_count=True)
            sym_rollout = sessions / "rollout-sym.jsonl"
            sym_rollout.symlink_to(outside)
            now_ts = 1736933200.0
            os.utime(bad_rollout, (now_ts - 20, now_ts - 20))
            os.utime(good_rollout, (now_ts - 10, now_ts - 10))
            os.utime(outside, (now_ts, now_ts))

            ok, _, detail = quotadip._check_latest_rollout(home)
            self.assertTrue(ok)
            self.assertIn("rollout-good.jsonl", detail)
            self.assertNotIn("PRIVATE_LOG_TEXT", detail)


class MainCliTests(unittest.TestCase):
    def test_main_uses_codex_home_dynamically_for_doctor_and_purge(self):
        with tempfile.TemporaryDirectory() as tmp:
            manifest = quotadip.ROOT / "plugins" / "quotadip" / ".codex-plugin" / "plugin.json"
            repo_version = json.loads(manifest.read_text(encoding="utf8"))["version"]
            home = _make_healthy_home(tmp, repo_version)
            with mock.patch.dict(os.environ, {"CODEX_HOME": str(home)}):
                buf = io.StringIO()
                with redirect_stdout(buf):
                    rc = quotadip.main(["preview", "--cwd", tmp])
                self.assertEqual(rc, 0)
                self.assertIn("Candidates: 0", buf.getvalue())

                with redirect_stderr(io.StringIO()):
                    with self.assertRaises(SystemExit) as cm:
                        quotadip.main(["purge", "--older-than", "0"])
                self.assertNotEqual(cm.exception.code, 0)

                buf2 = io.StringIO()
                with redirect_stdout(buf2),mock.patch.object(quotadip,"hook_records",return_value=[]):
                    rc2 = quotadip.main(["doctor"])
                self.assertEqual(rc2, 1)
                self.assertIn("未验证",buf2.getvalue())
                self.assertIn("[PASS]", buf2.getvalue())

    def test_install_is_idempotent_and_preserves_mode_and_projects(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "codex_home"
            base = home / "quotadip"
            _write_json(base / "settings.json", {"mode": "pro", "warn": 15})
            snap_path = base / "projects" / "p1" / "s1" / "snapshot.json"
            _write_json(snap_path, {"at": 1736933200.0, "note": "keep_me"})
            before_projects = _tree_digest(base / "projects")

            with mock.patch.dict(os.environ, {"CODEX_HOME": str(home)}), mock.patch.object(quotadip, "cached", return_value={"quotadip": home,"quotadip-autopilot":home}), mock.patch.object(quotadip, "install_checked") as install, redirect_stdout(io.StringIO()):
                self.assertEqual(quotadip.main(["install"]),0)
                install.assert_called_once_with(home,base,"pro")
            saved_cfg = json.loads((base / "settings.json").read_text(encoding="utf8"))
            self.assertEqual(saved_cfg["mode"], "pro")
            self.assertEqual(saved_cfg["warn"], 15)
            self.assertEqual(before_projects, _tree_digest(base / "projects"))


if __name__ == "__main__":
    unittest.main()
