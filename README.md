# Network Cutover Start Gate

[![Tests](https://github.com/iamsamrz/network-cutover-start-gate/actions/workflows/tests.yml/badge.svg?branch=main)](https://github.com/iamsamrz/network-cutover-start-gate/actions/workflows/tests.yml)
[![Latest release](https://img.shields.io/github/v/release/iamsamrz/network-cutover-start-gate)](https://github.com/iamsamrz/network-cutover-start-gate/releases/latest)
[![MIT license](https://img.shields.io/badge/license-MIT-blue)](LICENSE)
[![Python](https://img.shields.io/badge/python-3.9%2B-blue)](#quick-start)
[![Coverage](https://img.shields.io/endpoint?url=https%3A%2F%2Fraw.githubusercontent.com%2Fiamsamrz%2Fnetwork-cutover-start-gate%2Fcoverage-badge%2Fcoverage-badge.json)](https://github.com/iamsamrz/network-cutover-start-gate/actions/workflows/tests.yml)

Check whether an approved cutover retry can still finish by its rollback cutoff at the time the operator wants to start. The offline CLI exports Markdown for the operator and JSON for automation.

## Quick start

Use Python 3.9 or later from the repository root. The CLI uses the standard library.

```sh
python3 start_gate.py --planner examples/planner-report.json \
  --approval examples/approval-approved.json --start-at 2026-12-19T23:02:00-05:00 \
  --format markdown
```

The fictional two-site retry opens at 11:00 p.m. local time (UTC−05:00), takes 45 minutes, and has an 11:45 p.m. rollback cutoff.

| Requested start | Projected finish | Result | Exit |
| --- | --- | --- | --- |
| 10:58 p.m. | 11:45 p.m. | WAIT until the window opens | 1 |
| 11:00 p.m. | 11:45 p.m. | START with zero rollback slack | 0 |
| 11:02 p.m. | 11:47 p.m. | BLOCKED with a 120-second shortfall | 3 |

Set `--format json` to include the individual task projections. The gate shifts all scheduled tasks by the same delay, preserving the timing offsets and overlaps already computed by the planner. Output timestamps use UTC.

## Inputs and decision rules

Provide the JSON planner report from [Change Window Planner](https://github.com/iamsamrz/network-change-window-planner) and the current JSON verdict from [Retry Approval Guard](https://github.com/iamsamrz/network-cutover-retry-approval-guard) for the same retry bundle. Use a whole-second `--start-at` timestamp with a UTC offset. The planned start is the first scheduled task’s start.

A blocked or reapproval verdict blocks starting. The gate also blocks any projected finish after the rollback cutoff. When neither blocker applies, it waits before the window opens and allows starting at or after opening. Invalid or inconsistent input exits 2 with a message on stderr.

CI regenerates the sample approval reports from pinned v1.0.0 tools and replays all three start times. See the [changelog](CHANGELOG.md) and [contribution guide](CONTRIBUTING.md).
