"""Read-only inventory of the connected Xero org via Xero's official MCP server.

Safety:
  * Only tools in READ_ONLY_TOOLS are ever called; anything else raises.
  * The PKCE login only requests read-only scopes, so Xero itself refuses writes
    even if a write tool were called by mistake.
  * The access token is passed to the server as XERO_CLIENT_BEARER_TOKEN by
    scripts/run_xero_mcp.py and is never printed.

Usage:  .venv/bin/python scripts/demo_data_check.py   -> writes docs/demo-data-check.md

Credit notes and manual journals come from the latest local snapshot (scripts/snapshot_demo.py,
GET only), so run the snapshot first.
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import sys
from collections import Counter
from datetime import date
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app.xero_api import XeroReadOnly  # noqa: E402
from app.xero_auth import connections  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "docs" / "demo-data-check.md"
SNAP_ROOT = ROOT / "data" / "demo_snapshot"
MCP_PACKAGE = "@xeroapi/xero-mcp-server@0.0.18"

READ_ONLY_TOOLS = {
    "list-organisation-details",
    "list-bank-transactions",
    "list-invoices",
    "list-tax-rates",
}



def _text(result) -> list[str]:
    return [c.text for c in result.content if getattr(c, "type", "") == "text"]


async def call(session: ClientSession, name: str, args: dict) -> list[str]:
    if name not in READ_ONLY_TOOLS:
        raise RuntimeError(f"refusing non-allowlisted tool: {name}")
    blocks = _text(await session.call_tool(name, args))
    if blocks and blocks[0].startswith("Error"):
        raise RuntimeError(blocks[0][:300])
    return blocks


async def paged(session: ClientSession, name: str, extra: dict | None = None) -> list[str]:
    """Return one text block per record, walking pages of 10 until a short page."""
    records, page = [], 1
    while True:
        blocks = await call(session, name, {"page": page, **(extra or {})})
        recs = blocks[1:]  # block 0 is "Found N ..."
        records += recs
        if len(recs) < 10:
            return records
        page += 1


def field(block: str, label: str) -> str | None:
    m = re.search(rf"^{re.escape(label)}: (.*)$", block, re.M)
    # list-organisation-details prints a literal ' || "No ... available."' suffix.
    return m.group(1).split(" || ")[0].strip() if m else None


async def inventory() -> dict:
    # The launcher refreshes the PKCE token and passes it as XERO_CLIENT_BEARER_TOKEN.
    params = StdioServerParameters(command=sys.executable,
                                   args=[str(ROOT / "scripts" / "run_xero_mcp.py")],
                                   env=dict(os.environ))
    async with stdio_client(params) as (r, w):
        async with ClientSession(r, w) as s:
            await s.initialize()
            org = await call(s, "list-organisation-details", {})
            bank = await paged(s, "list-bank-transactions")
            invoices = await paged(s, "list-invoices")
            rates = (await call(s, "list-tax-rates", {}))[1:]

            # Line items (with Tax Type) only come back when invoice numbers are given.
            numbers = [n for b in invoices if (n := field(b, "Invoice")) and n != "undefined"]
            detailed = []
            for i in range(0, len(numbers), 10):
                detailed += (await call(s, "list-invoices",
                                        {"page": 1, "invoiceNumbers": numbers[i:i + 10]}))[1:]
            return {"org": org, "bank": bank, "invoices": invoices,
                    "detailed": detailed, "rates": rates}


def tax_types(blocks: list[str]) -> Counter:
    return Counter(t for b in blocks for t in re.findall(r"Tax Type: (\S+)", b)
                   if t not in ("undefined", "null"))


def invoice_tax_by_id(d: dict) -> tuple[dict, int]:
    """Tax types per invoice ID. Uses the MCP number lookups, then fetches any invoice the MCP
    tool could not return line items for (no invoice number) by InvoiceID via the API (GET)."""
    wanted = {field(b, "Invoice ID"): field(b, "Type") for b in d["invoices"]}
    by_id: dict[str, tuple[str, Counter]] = {}
    for b in d["detailed"]:
        iid = field(b, "Invoice ID")
        if iid in wanted and iid not in by_id:
            by_id[iid] = (field(b, "Type"), tax_types([b]))
    missing = [i for i in wanted if i not in by_id]
    if missing:
        api = XeroReadOnly()
        for iid in missing:
            inv = api.get(f"Invoices/{iid}")["Invoices"][0]
            by_id[iid] = (inv["Type"], Counter(li["TaxType"] for li in inv.get("LineItems", [])
                                               if li.get("TaxType")))
    return by_id, len(missing)


def pct(v: str | None) -> str:
    try:
        return f"{float((v or '0').rstrip('%')):g}%"
    except ValueError:
        return v or "?"


def snapshot_section() -> list[str]:
    """Credit notes and manual journals, read from the newest local snapshot."""
    folders = sorted(p for p in SNAP_ROOT.glob("*") if (p / "manifest.json").exists())
    head = ["## Credit notes and manual journals", ""]
    if not folders:
        return head + ["No snapshot found; run scripts/snapshot_demo.py first.", ""]
    folder = folders[-1]
    manifest = json.loads((folder / "manifest.json").read_text())
    out = head + [f"From snapshot {folder.name} (Xero Accounting API, GET only, "
                  f"taken {manifest['snapshot_taken_utc']}).", ""]

    def load(name: str) -> list[dict] | None:
        f = folder / f"{name}.json"
        return json.loads(f.read_text())["records"] if f.exists() else None

    def fmt(c: Counter) -> str:
        return ", ".join(f"{k}: {v}" for k, v in c.most_common()) or "none"

    out += ["| Record | Count | Breakdown | Tax types on lines |", "|---|---|---|---|"]
    notes = load("credit_notes")
    if notes is not None:
        for typ, label in (("ACCRECCREDIT", "Sales credit notes (ACCRECCREDIT)"),
                           ("ACCPAYCREDIT", "Supplier credit notes (ACCPAYCREDIT)")):
            rs = [r for r in notes if r.get("Type") == typ]
            tax = Counter(li["TaxType"] for r in rs for li in r.get("LineItems", [])
                          if li.get("TaxType"))
            out.append(f"| {label} | {len(rs)} | {fmt(Counter(r.get('Status') for r in rs))} | "
                       f"{fmt(tax)} |")
    journals = load("manual_journals")
    if journals is not None:
        tax = Counter(li["TaxType"] for r in journals for li in r.get("JournalLines", [])
                      if li.get("TaxType"))
        out.append(f"| Manual journals | {len(journals)} | "
                   f"{fmt(Counter(r.get('Status') for r in journals))} | {fmt(tax)} |")
    out.append("")
    for sk in manifest.get("skipped", []):
        out.append(f"- Not in snapshot: {sk['file']} ({sk['reason']}).")
    if manifest.get("skipped"):
        out.append("")
    return out


def render(d: dict) -> str:
    org = "\n".join(d["org"])
    org_name = field(org, "Name") or "(unknown)"
    country = field(org, "Country Code") or "?"
    inv_types = Counter(field(b, "Type") for b in d["invoices"])
    bank_types = Counter(  # tool prints no Type; report reconciliation state instead
        "Reconciled" if re.search(r"^Reconciled$", b, re.M) else
        "Unreconciled" if re.search(r"^Unreconciled$", b, re.M) else "unknown"
        for b in d["bank"])
    status = lambda blocks: Counter(field(b, "Status") for b in blocks)  # noqa: E731
    sales = [b for b in d["invoices"] if field(b, "Type") == "ACCREC"]
    bills = [b for b in d["invoices"] if field(b, "Type") == "ACCPAY"]
    by_id, fetched = d["inv_tax_by_id"], d["fetched_by_id"]
    bank_tax = tax_types(d["bank"])
    sales_tax = sum((c for t, c in by_id.values() if t == "ACCREC"), Counter())
    bill_tax = sum((c for t, c in by_id.values() if t == "ACCPAY"), Counter())
    rate_names = {field(b, "Tax Type"): (field(b, "Tax Rate"), field(b, "Display Tax Rate"),
                                         field(b, "Status")) for b in d["rates"]}
    used = bank_tax + sales_tax + bill_tax

    def fmt(c: Counter) -> str:
        return ", ".join(f"{k}: {v}" for k, v in c.most_common()) or "none"

    lines = [
        "# Demo data check",
        "",
        f"Run {date.today().isoformat()} via Xero's official MCP server ({MCP_PACKAGE}), "
        "PKCE bearer token with read-only scopes, list tools only, plus read-only GET by InvoiceID "
        "for invoices the MCP tool returns without line items. Nothing was written to Xero.",
        "",
        f"**Organisation:** {org_name} (country: {country})",
        "",
        "## Counts",
        "",
        "| Record | Count | Breakdown |",
        "|---|---|---|",
        f"| Bank transactions | {len(d['bank'])} | {fmt(bank_types)} |",
        f"| Sales invoices (ACCREC) | {len(sales)} | {fmt(status(sales))} |",
        f"| Bills (ACCPAY) | {len(bills)} | {fmt(status(bills))} |",
        f"| All invoices + bills | {len(d['invoices'])} | {fmt(inv_types)} |",
        "",
        "## Tax / GST codes used on line items",
        "",
        "| Tax type | Name | Rate | Bank tx lines | Sales invoice lines | Bill lines | Total |",
        "|---|---|---|---|---|---|---|",
    ]
    for t, _ in used.most_common():
        name, rate, _st = rate_names.get(t, ("(not in tax-rate list)", "?", ""))
        lines.append(f"| {t} | {name} | {pct(rate)} | {bank_tax[t]} | {sales_tax[t]} | "
                     f"{bill_tax[t]} | {used[t]} |")
    unused = [t for t in rate_names if t not in used]
    lines += [
        "",
        f"Tax rates defined in the org: {len(rate_names)}. "
        f"Defined but not seen on any line: {', '.join(unused) or 'none'}.",
        "",
        "## Caveats",
        "",
        "- Archived invoices are excluded (the MCP tool passes includeArchived=false).",
        f"- The MCP tool returns invoice line items only when looked up by invoice number; "
        f"{fetched} invoice(s)/bill(s) without one were fetched by InvoiceID via the Xero API "
        f"(GET only). All {len(by_id)} of {len(d['invoices'])} invoices/bills are in the tally.",
        "- Voided and deleted invoices/bills are counted and their lines included in the tally.",
        "- Bank-transaction tax codes come from the line items the tool returns per transaction.",
        "",
        *snapshot_section(),
    ]
    return "\n".join(lines)


async def main() -> int:
    conns = connections()
    names = [c.get("tenantName") for c in conns]
    print(f"connected orgs: {names}")
    # The MCP server uses the first connection; refuse unless it is the AU demo company.
    if not names or "demo company" not in (names[0] or "").lower():
        print("first connected org is not a Demo Company; aborting", file=sys.stderr)
        return 1
    data = await inventory()
    data["inv_tax_by_id"], data["fetched_by_id"] = invoice_tax_by_id(data)
    OUT.write_text(render(data))
    print(f"wrote {OUT.relative_to(ROOT)}: {len(data['bank'])} bank tx, "
          f"{len(data['invoices'])} invoices+bills, {len(data['rates'])} tax rates")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
