# Synthetic ledger: Fictional Floors

Made-up data from `scripts/make_synthetic_ledger.py` (fixed seed, so re-running gives the same files).
Every business, person, payee, ABN and amount is invented. The ABN `12 345 678 901` fails the ABN
checksum on purpose.

- Business: Fictional Floors, sole-trader flooring business with one apprentice, Simpler BAS
- Period: 1 Oct to 31 Dec 2026
- Rulebook: `docs/gst-rules.md`

## ledger.csv (what the agent sees)

`txn_id, date, payee, description, amount, account, has_tax_invoice, supplier_gst_registered`

Amounts include GST. Positive means money in, negative means money out. `has_tax_invoice` on a sale
means a tax invoice was issued. A blank in either flag column means it doesn't apply (wages,
transfers, sales).

## intended_codes.csv (kept separate, draft only)

`txn_id, category, intended_code, gst_claimable, business_use_pct, expected_flags, review_flag, note`

These are the generator's intended codes, **not final labels**. They are to be reviewed and corrected
by hand before anyone scores against them. `gst_claimable` is yes, no, partial, reversal (supplier
refund) or n/a (sales).

`review_flag`:

- `no_tax_invoice_credit_held_back` (8 rows): purchases over $82.50 with no tax invoice. **Their GST
  must be excluded from 1B in any calculation** until a valid tax invoice is held.
- `no_abn_withholding_check` (1 row): subcontractor who quoted no ABN. Check PAYG withholding
  (outside G1/1A/1B).

Export sales are coded `EXEMPTEXPORT` (GST Free Exports).
