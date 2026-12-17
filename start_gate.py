"""Decide whether a network cutover can start within its approved window."""

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import sys


EXIT_CODES = {"start": 0, "wait": 1, "blocked": 3}


def timestamp(value):
    if not isinstance(value, str):
        raise ValueError("timestamps must contain a UTC offset")
    result = datetime.fromisoformat(value[:-1] + "+00:00" if value.endswith("Z") else value)
    if result.utcoffset() is None:
        raise ValueError("timestamps must contain a UTC offset")
    utc = result.astimezone(timezone.utc)
    if utc.microsecond:
        raise ValueError("timestamps must use whole seconds")
    return utc


def unique_keys(pairs):
    values = {}
    for key, value in pairs:
        if key in values:
            raise ValueError(f"duplicate JSON key: {key}")
        values[key] = value
    return values


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique_keys)


def read_timeline(plan):
    tasks = plan["timeline"]
    if not isinstance(tasks, list) or not tasks:
        raise ValueError("planner report must include a nonempty timeline")
    rows = []
    names = set()
    for task in tasks:
        name, start, finish = task["id"], timestamp(task["start"]), timestamp(task["finish"])
        if not isinstance(name, str) or not name.strip() or name in names:
            raise ValueError("planner task IDs must be unique nonblank strings")
        if finish <= start:
            raise ValueError(f"{name}: task finish must follow its start")
        names.add(name)
        rows.append((name, start, finish))
    return rows


def approval_status(report):
    changed, blockers = report["changed_files"], report["readiness_blockers"]
    if not isinstance(changed, list) or not isinstance(blockers, list):
        raise ValueError("approval report must contain changed-file and blocker lists")
    status = "blocked" if blockers else "needs_reapproval" if changed else "approved"
    if report["status"] != status:
        raise ValueError("approval status conflicts with its changed files or readiness blockers")
    return status


def assess(plan, approval, requested_at):
    requested = timestamp(requested_at)
    deadline = timestamp(plan["rollback_deadline"])
    planned_finish = timestamp(plan["planned_finish"])
    rows = read_timeline(plan)
    window_start = min(start for _, start, _ in rows)
    nominal_slack = int((deadline - planned_finish).total_seconds())
    if (max(finish for _, _, finish in rows) != planned_finish
            or type(plan["rollback_slack_seconds"]) is not int
            or plan["rollback_slack_seconds"] != nominal_slack
            or plan["status"] != ("fits" if nominal_slack >= 0 else "insufficient_rollback_time")):
        raise ValueError("planner status, timeline, and rollback slack disagree")

    approved = approval_status(approval)
    projected_start = max(window_start, requested)
    delay = projected_start - window_start
    projected_finish = planned_finish + delay
    slack = int((deadline - projected_finish).total_seconds())
    blockers = []
    if approved != "approved":
        blockers.append({"code": "approval_" + approved,
                         "reason": "The approval check did not authorize this retry."})
    if slack < 0:
        blockers.append({"code": "rollback_shortfall", "shortfall_seconds": -slack,
                         "reason": f"The projected finish is {-slack} seconds past the rollback cutoff."})
    if blockers:
        status = "blocked"
        reason = "Resolve the blockers before starting."
    elif requested < window_start:
        status = "wait"
        reason = "The change window has not opened."
    else:
        status = "start"
        reason = "The approved plan fits by the rollback cutoff."

    return {
        "status": status,
        "reason": reason,
        "requested_start": requested.isoformat(),
        "window_start": window_start.isoformat(),
        "projected_start": projected_start.isoformat(),
        "projected_finish": projected_finish.isoformat(),
        "rollback_deadline": deadline.isoformat(),
        "rollback_slack_seconds": slack,
        "blockers": blockers,
        "projected_timeline": [
            {"id": name, "start": (start + delay).isoformat(), "finish": (finish + delay).isoformat()}
            for name, start, finish in rows
        ],
    }


def markdown(report):
    lines = [
        "# Network cutover start gate", "", f"**{report['status'].upper()}**", "",
        report["reason"], "",
        f"- Requested start: {report['requested_start']}",
        f"- Window opens: {report['window_start']}",
        f"- Projected start: {report['projected_start']}",
        f"- Projected finish: {report['projected_finish']}",
        f"- Rollback cutoff: {report['rollback_deadline']}",
        f"- Rollback slack in seconds: {report['rollback_slack_seconds']}",
    ]
    if report["blockers"]:
        lines.extend(["", "## Blockers", ""])
        lines.extend(f"- {item['reason']}" for item in report["blockers"])
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--planner", type=Path, required=True)
    parser.add_argument("--approval", type=Path, required=True)
    parser.add_argument("--start-at", required=True)
    parser.add_argument("--format", choices=("json", "markdown"), default="markdown")
    args = parser.parse_args(argv)
    try:
        report = assess(read_json(args.planner), read_json(args.approval), args.start_at)
    except (OSError, ValueError, KeyError, TypeError, OverflowError, RecursionError) as exc:
        print(f"Invalid start gate input: {exc}", file=sys.stderr)
        return 2
    print(markdown(report) if args.format == "markdown" else json.dumps(report, indent=2))
    return EXIT_CODES[report["status"]]


if __name__ == "__main__":
    sys.exit(main())
