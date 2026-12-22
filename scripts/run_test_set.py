"""Preregistered test-set runs for one model (PREREGISTRATION.md section 6, Amendments 2-3).

    .venv/bin/python scripts/run_test_set.py --model claude-opus-5-5            # 3 valid runs
    .venv/bin/python scripts/run_test_set.py --model <best> --forced            # H4 forced arm

Each attempt runs the frozen scripts/run_agent.py once as a subprocess, on both entities in one
invocation (one run = both quarters, one 4-hour limit). Everything is kept per attempt under
logs/test_runs/<model>/<arm>/attempt<N>/: stdout, stderr, the run records (every submission the
model made, every problem, tokens, rate-limit waits) and attempt.json with the verdict.

A run fails (section 6) if the harness crashes, a hash check fails, more than 15 of the 302 rows
are missing after retries, or the run passes 4 hours. A failed run is replaced, at most 2
replacements per model and arm; failed attempts are kept and reported.
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RUNS = ROOT / "logs" / "runs"
OUT = ROOT / "logs" / "test_runs"
ENTITIES = ["Fictional Floors", "Demo Company (AU)"]
RUNS_NEEDED = 3
MAX_REPLACEMENTS = 2
MAX_MISSING = 15
TOTAL_ROWS = 302
# Billing / quota errors: an attempt failing on one of these is recorded as failed (section 6),
# and no further attempt is started, so replacements are not used up on an account problem.
ACCOUNT_ERRORS = ["credit balance is too low", "insufficient credit", "insufficient_quota",
                  "quota exceeded", "payment required", "http 402"]


def slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")


def attempt(model: str, forced: bool, n: int, deviation: str | None = None) -> dict:
    d = OUT / slug(model) / ("forced" if forced else "main") / f"attempt{n}"
    d.mkdir(parents=True, exist_ok=False)
    before = set(RUNS.glob("*.json")) if RUNS.exists() else set()
    cmd = [sys.executable, str(ROOT / "scripts" / "run_agent.py"), "--test-set",
           "--model", model] + [x for e in ENTITIES for x in ("--entity", e)]
    if forced:
        cmd.append("--forced")
    started = datetime.now(timezone.utc)
    t0 = time.monotonic()
    p = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
    secs = time.monotonic() - t0
    (d / "stdout.txt").write_text(p.stdout)
    (d / "stderr.txt").write_text(p.stderr)
    new = sorted(set(RUNS.glob("*.json")) - before) if RUNS.exists() else []
    records = []
    for f in new:
        shutil.move(str(f), d / f.name)
        records.append(json.loads((d / f.name).read_text()))

    reasons = []
    if p.returncode != 0:
        reasons.append(f"run_agent exit code {p.returncode}")
    if "integrity check failed" in p.stderr or "differs from" in p.stderr:
        reasons.append("hash check failed")
    got = {r["entity"] for r in records}
    if got != set(ENTITIES):
        reasons.append(f"run records for {sorted(got)}, expected {ENTITIES}")
    rows = sum(r["rows"] for r in records)
    missing = sum(len(r["missing"]) for r in records) + (TOTAL_ROWS - rows if got == set(ENTITIES)
                                                          else 0)
    if got == set(ENTITIES) and rows != TOTAL_ROWS:
        reasons.append(f"{rows} rows in run records, expected {TOTAL_ROWS}")
    if got == set(ENTITIES) and missing > MAX_MISSING:
        reasons.append(f"{missing} rows missing (> {MAX_MISSING})")
    for r in records:
        if r.get("failed"):
            reasons.append(f"{r['entity']}: {r['failed']}")
    account = [m for m in ACCOUNT_ERRORS if m in p.stderr.lower()]
    if account:
        reasons.append("account error (no retry can fix it): " + ", ".join(account))
    if secs > 4 * 3600:
        reasons.append(f"wall clock {secs:.0f}s > 4 hours")
    verdict = {"model": model, "arm": "forced" if forced else "main", "attempt": n,
               "started_utc": started.isoformat(timespec="seconds"),
               "wall_seconds": round(secs, 1), "exit_code": p.returncode,
               "records": [f.name for f in new], "missing_rows": missing if records else None,
               "status": "failed" if reasons else "valid", "failure_reasons": reasons,
               "account_error": bool(account), "deviation": deviation}
    (d / "attempt.json").write_text(json.dumps(verdict, indent=2))
    return verdict


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", required=True)
    ap.add_argument("--forced", action="store_true")
    ap.add_argument("--deviation", help="run exactly one extra attempt under a logged deviation "
                    "(logs/deviations.md), e.g. D1; it is marked in attempt.json")
    a = ap.parse_args()
    arm = OUT / slug(a.model) / ("forced" if a.forced else "main")
    done = [json.loads((d / "attempt.json").read_text())
            for d in sorted(arm.glob("attempt*"))] if arm.exists() else []
    valid = sum(v["status"] == "valid" for v in done)
    n = len(done)
    if a.deviation:
        if any(v.get("deviation") == a.deviation for v in done):
            raise SystemExit(f"deviation {a.deviation} attempt already made")
        v = attempt(a.model, a.forced, n + 1, deviation=a.deviation)
        print(f"{a.model} {'forced' if a.forced else 'main'} attempt {n + 1} ({a.deviation}): "
              f"{v['status']} ({v['wall_seconds']}s)"
              + (" - " + "; ".join(v["failure_reasons"]) if v["failure_reasons"] else ""),
              flush=True)
        return 0 if v["status"] == "valid" else 1
    while valid < RUNS_NEEDED and n - valid <= MAX_REPLACEMENTS:
        n += 1
        v = attempt(a.model, a.forced, n)
        print(f"{a.model} {'forced' if a.forced else 'main'} attempt {n}: {v['status']} "
              f"({v['wall_seconds']}s)"
              + (" - " + "; ".join(v["failure_reasons"]) if v["failure_reasons"] else ""),
              flush=True)
        valid += v["status"] == "valid"
        if v.get("account_error"):
            print("account error: stopping without starting another attempt", flush=True)
            break
    if n - valid > MAX_REPLACEMENTS:
        print("replacement limit reached", flush=True)
    print(f"{a.model}: {valid} valid run(s)", flush=True)
    return 0 if valid == RUNS_NEEDED else 1


if __name__ == "__main__":
    raise SystemExit(main())
