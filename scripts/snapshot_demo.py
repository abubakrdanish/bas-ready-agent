"""Snapshot the Demo Company (AU) data to local JSON (read-only, GET requests only).

    .venv/bin/python scripts/snapshot_demo.py

Writes data/demo_snapshot/<YYYY-MM-DD>/{bank_transactions,invoices,bills,credit_notes,
manual_journals,tax_rates}.json plus manifest.json. Records are Xero's full API objects: line items
(journal lines for manual journals) with TaxType and amounts, dates, contacts, totals and status.
Archived invoices are included. Manual journals need the accounting.manualjournals.read scope; if
the token lacks it the file is skipped and the manifest says so (re-run the login to add it). Later work reads from the
snapshot, not live Xero, so the demo company's 28-day reset can't change the test set.
"""
from __future__ import annotations

import json
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import httpx  # noqa: E402

from app.xero_api import XeroReadOnly  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
SNAP_ROOT = ROOT / "data" / "demo_snapshot"


def lines_of(r: dict) -> list[dict]:
    """Line items, or journal lines for manual journals."""
    return r.get("LineItems") or r.get("JournalLines") or []


def write(folder: Path, name: str, records: list[dict], meta: dict) -> dict:
    lines = sum(len(lines_of(r)) for r in records)
    missing_tax = sum(1 for r in records for li in lines_of(r) if not li.get("TaxType"))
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
    credit_notes = api.paged("CreditNotes", "CreditNotes")
    skipped = []
    try:
        journals = api.paged("ManualJournals", "ManualJournals")
    except httpx.HTTPStatusError as e:
        if e.response.status_code not in (401, 403):
            raise
        journals = None
        skipped.append({"file": "manual_journals.json", "reason":
                        f"HTTP {e.response.status_code}: token lacks accounting.manualjournals.read; "
                        "run `python -m app.xero_auth login` again and re-run"})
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
        write(folder, "credit_notes", credit_notes, meta),
        *([write(folder, "manual_journals", journals, meta)] if journals is not None else []),
        write(folder, "tax_rates", tax_rates, meta),
    ]
    if journals is None:
        (folder / "manual_journals.json").unlink(missing_ok=True)  # never leave a stale copy
    tax_use = Counter(li.get("TaxType") for r in bank + invoices_all + credit_notes + (journals or [])
                      for li in lines_of(r) if li.get("TaxType"))
    manifest = {**meta, "source": "Xero Accounting API, GET only, PKCE read-only scopes",
                "api_calls": api.calls, "files": files, "skipped": skipped,
                "tax_type_line_counts": dict(tax_use)}
    (folder / "manifest.json").write_text(json.dumps(manifest, indent=2))
    print(f"snapshot {snapshot_date} -> {folder.relative_to(ROOT)} ({api.calls} API calls)")
    for f in files:
        print(f"  {f['file']:24} {f['records']:4} records  {f['line_items']:4} line items  "
              f"{f['line_items_without_tax_type']} without tax type")
    for s in skipped:
        print(f"  SKIPPED {s['file']}: {s['reason']}")
    print(f"  tax types on lines: {dict(tax_use.most_common())}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
