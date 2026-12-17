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
