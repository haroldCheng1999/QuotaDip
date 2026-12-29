import json
import sys
import tempfile
import unittest
from pathlib import Path
from uuid import uuid4

sys.path.insert(
    0,
    str(
        Path(__file__).resolve().parents[1] / "plugins/quotadip/skills/qd-audit/scripts"
    ),
)
import audit


class TestAudit(unittest.TestCase):
    def test_weighted(self):
        report = audit.analyze(
            {
                "root": [(0, 1, 0), (70, 10, 0), (80, 50, 49)],
                "child": [(0, 10, 0), (75, 90, 90)],
            },
            60,
            100,
            60,
        )
        self.assertEqual(report["after_gap"]["hit_pct"], 90)
        self.assertEqual(report["subsequent"]["hit_pct"], 98)

    def test_no_baseline(self):
        report = audit.analyze({"one": [(60, 100, 1), (100, 10, 3)]}, 60, 100, 60)
        self.assertIsNone(report["after_gap"]["hit_pct"])
        self.assertEqual(report["agents"][0]["records"], 1)

    def test_scope_and_duplicates(self):
        target = str(uuid4())
        with tempfile.TemporaryDirectory() as tmp:
            for i, parent in enumerate([None, target, None]):
                meta = dict(
                    type="session_meta",
                    payload=dict(
                        id=str(uuid4()) if i else target, parent_thread_id=parent
                    ),
                )
                usage = dict(input_tokens=100, cached_input_tokens=80)
                info = dict(
                    last_token_usage=usage, total_token_usage=dict(total_tokens=110)
                )
                event = dict(
                    timestamp="2025-01-01T00:00:00Z",
                    type="event_msg",
                    payload=dict(type="token_count", info=info),
                )
                path = Path(tmp) / f"rollout-{i}.jsonl"
                path.write_text(
                    "\n".join(map(json.dumps, [meta, event, event])) + '\n{"bad"'
                )
            report = audit.audit(Path(tmp), target, 0, 2e9, 60)
            self.assertEqual([a["records"] for a in report["agents"]], [1, 1])
            self.assertNotIn(target, json.dumps(report))


if __name__ == "__main__":
    unittest.main()
