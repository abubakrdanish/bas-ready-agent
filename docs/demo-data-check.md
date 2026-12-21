# Demo data check

Run 2026-12-21 via Xero's official MCP server (@xeroapi/xero-mcp-server@0.0.18), PKCE bearer token with read-only scopes, list tools only, plus read-only GET by InvoiceID for invoices the MCP tool returns without line items. Nothing was written to Xero.

**Organisation:** Demo Company (AU) (country: AU)

## Counts

| Record | Count | Breakdown |
|---|---|---|
| Bank transactions | 88 | Reconciled: 72, Unreconciled: 16 |
| Sales invoices (ACCREC) | 49 | PAID: 30, AUTHORISED: 12, DRAFT: 4, VOIDED: 2, SUBMITTED: 1 |
| Bills (ACCPAY) | 43 | PAID: 29, AUTHORISED: 11, DRAFT: 1, SUBMITTED: 1, DELETED: 1 |
| All invoices + bills | 92 | ACCREC: 49, ACCPAY: 43 |

## Tax / GST codes used on line items

| Tax type | Name | Rate | Bank tx lines | Sales invoice lines | Bill lines | Total |
|---|---|---|---|---|---|---|
| INPUT | GST on Expenses | 10% | 51 | 1 | 47 | 99 |
| OUTPUT | GST on Income | 10% | 0 | 53 | 0 | 53 |
| BASEXCLUDED | BAS Excluded | 0% | 44 | 0 | 0 | 44 |
| EXEMPTEXPENSES | GST Free Expenses | 0% | 8 | 0 | 2 | 10 |

Tax rates defined in the org: 11. Defined but not seen on any line: EXEMPTCAPITAL, EXEMPTEXPORT, EXEMPTOUTPUT, CAPEXINPUT, GSTONCAPIMPORTS, GSTONIMPORTS, INPUTTAXED.

## Caveats

- Archived invoices are excluded (the MCP tool passes includeArchived=false).
- The MCP tool returns invoice line items only when looked up by invoice number; 18 invoice(s)/bill(s) without one were fetched by InvoiceID via the Xero API (GET only). All 92 of 92 invoices/bills are in the tally.
- Voided and deleted invoices/bills are counted and their lines included in the tally.
- Bank-transaction tax codes come from the line items the tool returns per transaction.

## Credit notes and manual journals

From snapshot 2026-12-21 (Xero Accounting API, GET only, taken 2026-12-21T12:54:47+00:00).

| Record | Count | Breakdown | Tax types on lines |
|---|---|---|---|
| Sales credit notes (ACCRECCREDIT) | 6 | PAID: 5, AUTHORISED: 1 | OUTPUT: 6 |
| Supplier credit notes (ACCPAYCREDIT) | 2 | PAID: 2 | INPUT: 1, EXEMPTEXPENSES: 1 |

- Not in snapshot: manual_journals.json (HTTP 401: token lacks accounting.manualjournals.read; run `python -m app.xero_auth login` again and re-run).
