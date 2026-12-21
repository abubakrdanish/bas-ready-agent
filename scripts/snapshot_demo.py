"""Snapshot the Demo Company (AU) data to local JSON (read-only, GET requests only).

    .venv/bin/python scripts/snapshot_demo.py

Writes data/demo_snapshot/<YYYY-MM-DD>/{bank_transactions,invoices,bills,tax_rates}.json plus
manifest.json. Records are Xero's full API objects: line items with TaxType and amounts, dates,
contacts, totals and status. Archived invoices are included. Later work reads from the
snapshot, not live Xero, so the demo company's 28-day reset can't change the test set.
"""
from __future__ import annotations

import json
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app.xero_api import XeroReadOnly  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
SNAP_ROOT = ROOT / "data" / "demo_snapshot"


def write(folder: Path, name: str, records: list[dict], meta: dict) -> dict:
    lines = sum(len(r.get("LineItems", [])) for r in records)
    missing_tax = sum(1 for r in records for li in r.get("LineItems", []) if not li.get("TaxType"))
    payload = {**meta, "record_type": name, "count": len(records), "records": records}
    (folder / f"{name}.json").write_text(json.dumps(payload, indent=2, sort_keys=True))
    return {"file": f"{name}.json", "records": len(records), "line_items": lines,
            "line_items_without_tax_type": missing_tax}


def main() -> int:
    api = XeroReadOnly("Demo Company (AU)")
    now = datetime.now(timezone.utc)
    snapshot_date = now.date().isoformat()
    folder = SNAP_ROOT / snapshot_date
    folder.mkdir(parents=True, exist_ok=True)
    meta = {"snapshot_date": snapshot_date, "snapshot_taken_utc": now.isoformat(timespec="seconds"),
            "tenant_name": api.tenant_name, "tenant_id": api.tenant_id}

    bank = api.paged("BankTransactions", "BankTransactions")
    invoices_all = api.paged("Invoices", "Invoices", {"includeArchived": "true"})
    tax_rates = api.get("TaxRates")["TaxRates"]

    sales = [i for i in invoices_all if i.get("Type") == "ACCREC"]
    bills = [i for i in invoices_all if i.get("Type") == "ACCPAY"]
    other = [i for i in invoices_all if i.get("Type") not in ("ACCREC", "ACCPAY")]
    if other:
        raise SystemExit(f"unexpected invoice types: {Counter(i.get('Type') for i in other)}")

    files = [
        write(folder, "bank_transactions", bank, meta),
        write(folder, "invoices", sales, meta),
        write(folder, "bills", bills, meta),
        write(folder, "tax_rates", tax_rates, meta),
    ]
    tax_use = Counter(li.get("TaxType") for r in bank + invoices_all
                      for li in r.get("LineItems", []) if li.get("TaxType"))
    manifest = {**meta, "source": "Xero Accounting API, GET only, PKCE read-only scopes",
                "api_calls": api.calls, "files": files, "tax_type_line_counts": dict(tax_use)}
    (folder / "manifest.json").write_text(json.dumps(manifest, indent=2))
    print(f"snapshot {snapshot_date} -> {folder.relative_to(ROOT)} ({api.calls} API calls)")
    for f in files:
        print(f"  {f['file']:24} {f['records']:4} records  {f['line_items']:4} line items  "
              f"{f['line_items_without_tax_type']} without tax type")
    print(f"  tax types on lines: {dict(tax_use.most_common())}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
