"""Build data/labels/to_label.csv for hand labelling (Day 5). Local files only, no Xero calls.

    .venv/bin/python scripts/make_label_set.py [snapshot_folder]

Rows:
  * every synthetic row (data/synthetic/ledger.csv + intended_codes.csv), and
  * about DEMO_TARGET line items from the newest demo snapshot, stratified by source and tax code:
    strata of up to SMALL lines are taken whole (rare codes, credit notes, lines with no tax code,
    the sales-invoice line coded INPUT), the rest are sampled in proportion to their size.
    Voided and deleted records are left out.

Amounts are GST-inclusive, positive = money in, negative = money out (same as the synthetic
ledger). Rows are shuffled with a fixed seed. The label columns start blank.
"""
from __future__ import annotations

import csv
import json
import random
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SNAP_ROOT = ROOT / "data" / "demo_snapshot"
SYN = ROOT / "data" / "synthetic"
OUT = ROOT / "data" / "labels" / "to_label.csv"
SEED = 20261222
DEMO_TARGET = 150
SMALL = 8

COLS = ["txn_id", "source", "date", "payee", "description", "amount", "xero_or_intended_code",
        "final_code", "business_use_pct", "flags", "reason"]

# file, source label, id field, id prefix, sign of money (+1 in, -1 out) per record Type
SOURCES = [
    ("bank_transactions", "demo_bank", "BankTransactionID", "BT",
     {"RECEIVE": 1, "RECEIVE-TRANSFER": 1, "SPEND": -1, "SPEND-TRANSFER": -1}),
    ("invoices", "demo_invoice", "InvoiceID", "INV", {"ACCREC": 1}),
    ("bills", "demo_bill", "InvoiceID", "BILL", {"ACCPAY": -1}),
    ("credit_notes", "demo_credit_note", "CreditNoteID", "CN",
     {"ACCRECCREDIT": -1, "ACCPAYCREDIT": 1}),
]


def latest_snapshot() -> Path:
    folders = sorted(p for p in SNAP_ROOT.glob("*") if (p / "manifest.json").exists())
    if not folders:
        raise SystemExit("no snapshot found; run scripts/snapshot_demo.py first")
    return folders[-1]


def demo_lines(folder: Path) -> tuple[list[dict], int]:
    rows, skipped = [], 0
    for fname, source, id_field, prefix, signs in SOURCES:
        for rec in json.loads((folder / f"{fname}.json").read_text())["records"]:
            if rec.get("Status") in ("VOIDED", "DELETED"):
                skipped += 1
                continue
            sign = signs[rec["Type"]]  # KeyError on an unexpected type, on purpose
            exclusive = rec.get("LineAmountTypes") == "Exclusive"
            for n, li in enumerate(rec.get("LineItems", []), 1):
                amt = li.get("LineAmount", 0) + (li.get("TaxAmount", 0) if exclusive else 0)
                rows.append({
                    "txn_id": f"{prefix}-{rec[id_field][:8]}-{n}",
                    "source": source,
                    "date": (rec.get("DateString") or "")[:10],
                    "payee": (rec.get("Contact") or {}).get("Name", ""),
                    "description": li.get("Description") or rec.get("Reference") or "",
                    "amount": f"{sign * amt:.2f}",
                    "xero_or_intended_code": li.get("TaxType") or "",
                })
    return rows, skipped


def stratified(rows: list[dict], target: int, rng: random.Random) -> list[dict]:
    strata: dict[tuple, list[dict]] = defaultdict(list)
    for r in rows:
        strata[(r["source"], r["xero_or_intended_code"])].append(r)
    picked = [r for s in strata.values() if len(s) <= SMALL for r in s]
    big = {k: s for k, s in strata.items() if len(s) > SMALL}
    budget = target - len(picked)
    pool = sum(len(s) for s in big.values())
    quotas = {k: budget * len(s) / pool for k, s in big.items()}
    take = {k: int(q) for k, q in quotas.items()}
    for k in sorted(quotas, key=lambda k: quotas[k] - take[k], reverse=True)[:budget - sum(take.values())]:
        take[k] += 1  # largest remainder
    for k in sorted(big):
        picked += rng.sample(big[k], min(take[k], len(big[k])))
    return picked


def synthetic_rows() -> list[dict]:
    with (SYN / "intended_codes.csv").open() as f:
        codes = {r["txn_id"]: r["intended_code"] for r in csv.DictReader(f)}
    with (SYN / "ledger.csv").open() as f:
        return [{"txn_id": r["txn_id"], "source": "synthetic", "date": r["date"],
                 "payee": r["payee"], "description": r["description"], "amount": r["amount"],
                 "xero_or_intended_code": codes[r["txn_id"]]} for r in csv.DictReader(f)]


def main() -> int:
    if OUT.exists():
        with OUT.open() as f:
            if any((r.get("final_code") or "").strip() for r in csv.DictReader(f)):
                raise SystemExit(f"{OUT.relative_to(ROOT)} already holds labels; refusing to "
                                 "overwrite. Move it aside first if you really mean to rebuild.")
    folder = Path(sys.argv[1]) if len(sys.argv) > 1 else latest_snapshot()
    rng = random.Random(SEED)
    demo_all, skipped = demo_lines(folder)
    demo = stratified(demo_all, DEMO_TARGET, rng)
    if not any(r["source"] == "demo_invoice" and r["xero_or_intended_code"] == "INPUT"
               for r in demo):
        raise SystemExit("the sales-invoice line coded INPUT is missing")
    rows = synthetic_rows() + demo
    ids = Counter(r["txn_id"] for r in rows)
    if len(ids) != len(rows):
        raise SystemExit(f"duplicate txn_ids: {[k for k, v in ids.items() if v > 1]}")
    rng.shuffle(rows)

    OUT.parent.mkdir(parents=True, exist_ok=True)
    with OUT.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=COLS)
        w.writeheader()
        for r in rows:
            w.writerow({c: r.get(c, "") for c in COLS})

    print(f"{len(rows)} rows -> {OUT.relative_to(ROOT)} (snapshot {folder.name}, seed {SEED})")
    print(f"  demo: {len(demo)} of {len(demo_all)} live lines; {skipped} voided/deleted records "
          f"left out")
    by = Counter((r["source"], r["xero_or_intended_code"] or "(none)") for r in rows)
    for (src, code), n in sorted(by.items()):
        print(f"  {src:18} {code:15} {n}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
