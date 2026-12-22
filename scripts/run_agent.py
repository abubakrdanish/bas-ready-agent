"""Run the GST coding agent on one business's quarter from frozen files and save the run record.

    .venv/bin/python scripts/run_agent.py --input data/examples/example_quarter.csv \
        --entity "Example Tiling Co" [--provider anthropic|openai|google] [--forced]

    # test set: only for a preregistered evaluation run; checks every frozen hash first
    .venv/bin/python scripts/run_agent.py --test-set --entity "Fictional Floors" ...

Writes logs/runs/<utc>_<provider>_<entity>.json with every submission, problem, token count and
the BAS totals computed in code. Prints a short summary.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import date, datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app.agent.integrity import current_hashes, verify_for_test_run  # noqa: E402
from app.agent.providers import make_provider  # noqa: E402

DEFAULT_MODELS = {"anthropic": "claude-opus-5-5", "openai": "gpt-6.3-astra",
                  "google": "gemini-4-carbon"}  # PREREGISTRATION section 2
from app.agent.quarter import load_input_csv, load_test_set  # noqa: E402
from app.agent.runner import BATCH_SIZE, run_quarter  # noqa: E402
from app.agent.schema import ROOT  # noqa: E402

RUNS = ROOT / "logs" / "runs"


def main() -> int:
    ap = argparse.ArgumentParser()
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--input", type=Path, help="input-format CSV (not the test set)")
    src.add_argument("--test-set", action="store_true", help="preregistered evaluation only")
    ap.add_argument("--entity", required=True)
    ap.add_argument("--start", default="2026-10-01")
    ap.add_argument("--end", default="2026-12-31")
    ap.add_argument("--provider", default="anthropic", choices=sorted(DEFAULT_MODELS))
    ap.add_argument("--model", help="default: the preregistered ID for the provider")
    ap.add_argument("--forced", action="store_true", help="forced-answer arm (no abstain)")
    ap.add_argument("--batch-size", type=int, default=BATCH_SIZE)
    a = ap.parse_args()

    start, end = date.fromisoformat(a.start), date.fromisoformat(a.end)
    if a.test_set:
        hashes = verify_for_test_run()
        q = load_test_set(a.entity, start, end, allow_test_set=True)
    else:
        hashes = current_hashes()
        q = load_input_csv(a.input, a.entity, start, end)

    provider = make_provider(a.provider, a.model or DEFAULT_MODELS[a.provider])
    run = run_quarter(q, provider, allow_abstain=not a.forced, batch_size=a.batch_size)
    run["test_set"] = a.test_set
    run["frozen_file_hashes"] = hashes

    RUNS.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    slug = re.sub(r"[^a-z0-9]+", "-", a.entity.lower()).strip("-")
    out = RUNS / f"{stamp}_{a.provider}_{slug}{'_forced' if a.forced else ''}.json"
    out.write_text(json.dumps(run, indent=2, default=str))

    print(f"{run['rows']} rows, {run['provider']} {run['model_requested']} "
          f"(returned {run['models_returned']}, temperature {run['temperature_used']}), "
          f"{run['wall_seconds']}s, {run['input_tokens']}+{run['output_tokens']} tokens")
    print(f"  tool failures {run['tool_failures']}, transport retries {run['transport_retries']}, "
          f"made-up items {run['made_up_items'] or 0}, missing {len(run['missing'])}, "
          f"abstained {len(run['abstained'])}")
    for r in run["results"]:
        code = "ABSTAIN" if r["abstain"] else r["code"]
        print(f"  {r['txn_id']:8} {code:14} {r['confidence']:.2f} "
              f"{','.join(r['flags']) or '-':30} {r['reason'][:70]}")
    b = run["bas"]
    print(f"  BAS: G1 {b['G1']}  1A {b['1A']}  1B {b['1B']}  (held back {b['held_back_gst']} on "
          f"{len(b['gst_held_back'])} rows; excluded {len(b['duplicates'])} duplicates, "
          f"{len(b['out_of_period'])} out of period; {len(b['needs_review'])} need review)")
    print(f"  -> {out.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
