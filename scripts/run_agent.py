"""Run the GST coding agent on one or more entity quarters from frozen files; save run records.

    .venv/bin/python scripts/run_agent.py --input data/examples/example_quarter.csv \
        --entity "Example Tiling Co" [--model claude-opus-5-5|moonshotai/kimi-k3.1-pro|...]

    # test set: only for a preregistered evaluation run; checks every frozen hash first.
    # One full run = both entities in one invocation, so the 4-hour limit covers both.
    .venv/bin/python scripts/run_agent.py --test-set --entity "Fictional Floors" \
        --entity "Demo Company (AU)" --model ...

The provider follows from the model ID (PREREGISTRATION Amendment 2). Writes
logs/runs/<utc>_<model>_<entity>.json per entity with every submission, problem, token count,
rate-limit wait and the BAS totals computed in code. Prints a short summary.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
from datetime import date, datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app.agent.integrity import current_hashes, verify_for_test_run  # noqa: E402
from app.agent.providers import make_provider  # noqa: E402
from app.agent.quarter import load_input_csv, load_test_set  # noqa: E402
from app.agent.runner import BATCH_SIZE, run_quarter  # noqa: E402
from app.agent.schema import ROOT  # noqa: E402

RUNS = ROOT / "logs" / "runs"
# PREREGISTRATION Amendment 2: the three models and the provider that serves each.
RUN_MODELS = {"claude-opus-5-5": "anthropic",
              "moonshotai/kimi-k3.1-pro": "nvidia",
              "nvidia/nemotron-3-ultra-550b-a55b": "nvidia"}


def slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")


def main() -> int:
    ap = argparse.ArgumentParser()
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--input", type=Path, help="input-format CSV (not the test set)")
    src.add_argument("--test-set", action="store_true", help="preregistered evaluation only")
    ap.add_argument("--entity", required=True, action="append",
                    help="repeat for several entities; they share one run and one 4-hour limit")
    ap.add_argument("--start", default="2026-10-01")
    ap.add_argument("--end", default="2026-12-31")
    ap.add_argument("--model", default="claude-opus-5-5", choices=list(RUN_MODELS))
    ap.add_argument("--forced", action="store_true", help="forced-answer arm (no abstain)")
    ap.add_argument("--batch-size", type=int, default=BATCH_SIZE)
    a = ap.parse_args()

    start, end = date.fromisoformat(a.start), date.fromisoformat(a.end)
    hashes = verify_for_test_run() if a.test_set else current_hashes()
    provider_name = RUN_MODELS[a.model]
    run_started = time.time()
    failed = False
    for entity in a.entity:
        q = (load_test_set(entity, start, end, allow_test_set=True) if a.test_set
             else load_input_csv(a.input, entity, start, end))
        provider = make_provider(provider_name, a.model)
        run = run_quarter(q, provider, allow_abstain=not a.forced, batch_size=a.batch_size,
                          run_started_epoch=run_started)
        run["test_set"] = a.test_set
        run["entities_in_run"] = a.entity
        run["frozen_file_hashes"] = hashes

        RUNS.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        out = RUNS / f"{stamp}_{slug(a.model)}_{slug(entity)}{'_forced' if a.forced else ''}.json"
        out.write_text(json.dumps(run, indent=2, default=str))
        report(run, out)
        if run["failed"]:
            failed = True
            break
    return 1 if failed else 0


def report(run: dict, out: Path) -> None:
    print(f"{run['entity']}: {run['rows']} rows, {run['provider']} {run['model_requested']} "
          f"(returned {run['models_returned']}, temperature {run['temperature_used']}), "
          f"{run['wall_seconds']}s ({run['rate_limit_wait_seconds']}s rate-limit waits), "
          f"{run['input_tokens']}+{run['output_tokens']} tokens")
    print(f"  tool failures {run['tool_failures']}, transport retries {run['transport_retries']}, "
          f"rate-limit waits {len(run['rate_limit_waits'])}, "
          f"made-up items {run['made_up_items'] or 0}, missing {len(run['missing'])}, "
          f"abstained {len(run['abstained'])}" + (f", FAILED: {run['failed']}"
                                                  if run["failed"] else ""))
    for r in run["results"]:
        code = "ABSTAIN" if r["abstain"] else r["code"]
        print(f"  {r['txn_id']:8} {code:14} {r['confidence']:.2f} "
              f"{','.join(r['flags']) or '-':30} {r['reason'][:70]}")
    b = run["bas"]
    print(f"  BAS: G1 {b['G1']}  1A {b['1A']}  1B {b['1B']}  (held back {b['held_back_gst']} on "
          f"{len(b['gst_held_back'])} rows; excluded {len(b['duplicates'])} duplicates, "
          f"{len(b['out_of_period'])} out of period; {len(b['needs_review'])} need review)")
    print(f"  -> {out.relative_to(ROOT)}")


if __name__ == "__main__":
    raise SystemExit(main())
