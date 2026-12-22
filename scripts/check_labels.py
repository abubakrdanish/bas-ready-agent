"""Check hand labels in data/labels/to_label.csv. Local files only.

    .venv/bin/python scripts/check_labels.py [labels.csv] [--strict]

final_code must be a TaxType in the org's tax-rate list (tax_rates.json in the newest demo
snapshot). Codes the org has ARCHIVED are accepted with a warning, since Xero won't let you pick
them on new transactions. Also checks business_use_pct is 0 to 100 when given, label_source (if
the column exists) is one of LABEL_SOURCES, and reports blanks.

Exit code 1 if any final_code is unknown, a business_use_pct is invalid or a label_source is
unknown; with --strict, also if any final_code is blank.
"""
from __future__ import annotations

import csv
import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SNAP_ROOT = ROOT / "data" / "demo_snapshot"
DEFAULT = ROOT / "data" / "labels" / "to_label.csv"
LABEL_SOURCES = {"generator_rule", "xero_demo", "ai_review"}


def tax_rates() -> tuple[dict[str, str], str]:
    folders = sorted(p for p in SNAP_ROOT.glob("*") if (p / "tax_rates.json").exists())
    if not folders:
        raise SystemExit("no tax_rates.json found; run scripts/snapshot_demo.py first")
    recs = json.loads((folders[-1] / "tax_rates.json").read_text())["records"]
    return {r["TaxType"]: r.get("Status", "") for r in recs}, folders[-1].name


def main(argv: list[str]) -> int:
    strict = "--strict" in argv
    args = [a for a in argv if not a.startswith("--")]
    path = Path(args[0]) if args else DEFAULT
    rates, snap = tax_rates()
    with path.open() as f:
        rows = list(csv.DictReader(f))

    blank, unknown, archived, bad_pct = [], [], [], []
    has_src = "label_source" in (rows[0] if rows else {})
    bad_src = [r for r in rows if has_src and (r.get("label_source") or "").strip()
               not in LABEL_SOURCES]
    for r in rows:
        code = (r.get("final_code") or "").strip()
        if not code:
            blank.append(r)
        elif code not in rates:
            unknown.append(r)
        elif rates[code] != "ACTIVE":
            archived.append(r)
        pct = (r.get("business_use_pct") or "").strip()
        if pct:
            try:
                ok = 0 <= float(pct) <= 100
            except ValueError:
                ok = False
            if not ok:
                bad_pct.append(r)

    labelled = len(rows) - len(blank)
    print(f"{path.relative_to(ROOT) if path.is_relative_to(ROOT) else path}: {len(rows)} rows, "
          f"{labelled} labelled, {len(blank)} blank final_code "
          f"(tax rates from snapshot {snap}: {len(rates)} codes)")
    by_src = Counter(r["source"] for r in blank)
    if blank:
        print("  blank by source: " + ", ".join(f"{k}: {v}" for k, v in by_src.most_common()))
    if has_src:
        print("  label_source: " + ", ".join(
            f"{k}: {v}" for k, v in Counter(r["label_source"] for r in rows).most_common()))
    for col in ("business_use_pct", "flags", "reason"):
        print(f"  {col}: {sum(1 for r in rows if (r.get(col) or '').strip())} filled")
    if labelled:
        print("  final codes: " + ", ".join(
            f"{k}: {v}" for k, v in Counter(r["final_code"].strip() for r in rows
                                            if (r.get("final_code") or "").strip()).most_common()))
    for r in unknown:
        print(f"  ERROR {r['txn_id']}: final_code {r['final_code']!r} is not in the tax-rate list")
    for r in bad_pct:
        print(f"  ERROR {r['txn_id']}: business_use_pct {r['business_use_pct']!r} is not 0-100")
    for r in bad_src:
        print(f"  ERROR {r['txn_id']}: label_source {r.get('label_source')!r} not in "
              f"{sorted(LABEL_SOURCES)}")
    for code, n in Counter(r["final_code"].strip() for r in archived).most_common():
        print(f"  WARN {code} is ARCHIVED in the org ({n} rows)")

    failed = bool(unknown or bad_pct or bad_src or (strict and blank))
    print("FAIL" if failed else "OK")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
