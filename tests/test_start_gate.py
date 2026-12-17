import contextlib
import copy
from datetime import timedelta
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from start_gate import assess, main, read_json, timestamp

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples"
EXACT = "2026-12-19T23:00:00-05:00"


class StartGateTests(unittest.TestCase):
    def setUp(self):
        self.plan = read_json(EXAMPLES / "planner-report.json")
        self.approval = read_json(EXAMPLES / "approval-approved.json")

    def test_three_decisions_in_both_formats(self):
        for start, code, status, slack, finish in [
            ("22:58:00", 1, "wait", 0, "04:45"),
            ("23:00:00", 0, "start", 0, "04:45"),
            ("23:02:00", 3, "blocked", -120, "04:47"),
        ]:
            with self.subTest(status=status):
                args = ["--planner", str(EXAMPLES / "planner-report.json"),
                        "--approval", str(EXAMPLES / "approval-approved.json"),
                        "--start-at", f"2026-12-19T{start}-05:00"]
                result = subprocess.run([sys.executable, str(ROOT / "start_gate.py"), *args],
                                        capture_output=True, text=True)
                self.assertEqual(result.returncode, code, result.stderr)
                self.assertIn(f"**{status.upper()}**", result.stdout)
                for fmt in ("markdown", "json"):
                    with contextlib.redirect_stdout(io.StringIO()) as out:
                        self.assertEqual(main([*args, "--format", fmt]), code)
                    if fmt == "markdown":
                        self.assertEqual(result.stdout, out.getvalue())
                        self.assertIn(f"Rollback slack in seconds: {slack}", result.stdout)
                    else:
                        report = json.loads(out.getvalue())
                        self.assertEqual(report["status"], status)
                        self.assertEqual(report["rollback_slack_seconds"], slack)
                        self.assertEqual(report["projected_finish"], f"2026-12-20T{finish}:00+00:00")
                        if code == 3:
                            blocker, = report["blockers"]
                            self.assertEqual((blocker["code"], blocker["shortfall_seconds"]),
                                             ("rollback_shortfall", 120))
                        else:
                            self.assertEqual(report["blockers"], [])

    def test_late_start_preserves_parallel_tasks_and_can_use_available_slack(self):
        self.plan.update(rollback_deadline="2026-12-20T04:50:00Z", rollback_slack_seconds=300)
        report = assess(self.plan, self.approval, "2026-12-20T04:02:00Z")
        self.assertEqual(report["status"], "start")
        self.assertEqual(report["rollback_slack_seconds"], 180)
        for before, after in zip(self.plan["timeline"], report["projected_timeline"]):
            self.assertEqual(before["id"], after["id"])
            for field in ("start", "finish"):
                self.assertEqual(timestamp(after[field]) - timestamp(before[field]), timedelta(minutes=2))

    def test_approval_blockers_take_priority_over_wait_or_start(self):
        for name, code in [("needs-reapproval", "approval_needs_reapproval"), ("blocked", "approval_blocked")]:
            approval = read_json(EXAMPLES / f"approval-{name}.json")
            for start in ("2026-12-19T22:58:00-05:00", EXACT):
                with self.subTest(name=name, start=start):
                    report = assess(self.plan, approval, start)
                    self.assertEqual(report["status"], "blocked")
                    self.assertEqual([item["code"] for item in report["blockers"]], [code])

    def test_plan_with_nominal_shortfall_is_blocked_even_before_opening(self):
        self.plan.update(rollback_deadline="2026-12-20T04:35:00Z", rollback_slack_seconds=-600,
                         status="insufficient_rollback_time")
        report = assess(self.plan, self.approval, "2026-12-19T22:58:00-05:00")
        self.assertEqual(report["status"], "blocked")
        self.assertEqual(report["blockers"][0]["shortfall_seconds"], 600)

    def test_invalid_timeline_or_inconsistent_reports(self):
        row = self.plan["timeline"][0]
        for changes in [
            {"timeline": []}, {"timeline": {}}, {"timeline": [row, row]},
            {"timeline": [{**row, "id": 4}]}, {"timeline": [{**row, "id": " "}]},
            {"timeline": [{**row, "finish": row["start"]}]},
            {"planned_finish": "2026-12-20T04:46:00Z"},
            {"rollback_slack_seconds": False}, {"rollback_slack_seconds": 1},
            {"status": "insufficient_rollback_time"},
        ]:
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                assess({**copy.deepcopy(self.plan), **changes}, self.approval, EXACT)
        for changes in [{"changed_files": {}}, {"readiness_blockers": {}}, {"status": "blocked"}]:
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                assess(self.plan, {**self.approval, **changes}, EXACT)
        for requested in (None, "2026-12-19T23:00:00", "2026-12-19T23:00:00.1-05:00"):
            with self.subTest(requested=requested), self.assertRaises(ValueError):
                assess(self.plan, self.approval, requested)

    def test_duplicate_json_emits_no_decision(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "bad.json"
            path.write_text('{"x":1,"x":2}')
            with contextlib.redirect_stderr(io.StringIO()) as error, contextlib.redirect_stdout(io.StringIO()) as out:
                self.assertEqual(main(["--planner", str(path), "--approval", str(path), "--start-at", EXACT]), 2)
            self.assertEqual(out.getvalue(), "")
            self.assertIn("duplicate JSON key", error.getvalue())
