# GST rules for the BAS-Ready agent

Draft for review by a registered BAS or tax agent. Portfolio demo on fictional data only; not tax advice.

Scope: a small business on **Simpler BAS** (GST turnover under $10 million), reporting only G1, 1A and 1B.

## The three BAS labels

| Label | What goes in it |
| --- | --- |
| G1 Total sales | All sales: taxable, GST-free and input-taxed. Say whether the figure includes GST. |
| 1A GST on sales | GST collected on taxable sales (1/11 of a GST-inclusive price) |
| 1B GST on purchases | GST credits claimed on business purchases that had GST in the price |

## The categories

| Category | Xero code (demo AU) | GST? | Credit on purchases? | BAS effect | Flooring business examples |
| --- | --- | --- | --- | --- | --- |
| Taxable sale | OUTPUT | 10% | n/a | G1 + 1A | Flooring supply and install, timber sold to a builder, sale of an old trailer |
| Taxable purchase | INPUT | 10% | Yes, if rules below are met | 1B | Timber stock, adhesive, tools, fuel, van repairs, subcontractor (GST-registered) |
| Capital purchase | CAPEXINPUT | 10% | Yes | 1B | New sanding machine, work van |
| GST-free sale | EXEMPTOUTPUT | None | n/a | G1 only | Rare for flooring: an export sale |
| GST-free purchase | EXEMPTEXPENSES | None | No | Nothing | Basic food, some medical, overseas software with no GST |
| Input-taxed sale | INPUTTAXED | None | No (for related purchases) | G1 only | Residential rent from a unit the business owns, interest earned |
| Input-taxed purchase | INPUTTAXED | None | No | Nothing | Bank fees, loan interest |
| BAS excluded | BASEXCLUDED | Not reported | No | Nothing | Wages, super, loan principal, transfers between own accounts, owner drawings, private spending |

## Rules for claiming GST on a purchase (1B)

Claim only if all are true:

1. Used solely or partly for the business, and not for making input-taxed sales.
2. The price included GST (the supplier is GST-registered).
3. The business paid, or must pay, for it.
4. Over $82.50 including GST: a valid tax invoice is held. At or under $82.50: a receipt or docket is enough.

Partly private use: claim only the business share.

## Flags the agent must raise

- Purchase over $82.50 with no tax invoice
- Supplier not GST-registered but GST claimed
- Possible private or mixed use (personal-sounding merchant, weekend spend, family names)
- Possible duplicate (same amount, payee and date within a few days)
- Code doesn't match the payee (e.g. bank fee coded INPUT, wages coded INPUT)
- Refunds and credit notes (they reduce G1/1A or 1B, not add to them)

## Tricky cases for the test set

1. Drill bought for work, also used at home (partly private)
2. $120 fuel receipt with no tax invoice
3. Subcontractor with no ABN or not GST-registered
4. Customer refund for a damaged floor (credit note)
5. Customer deposit received before the job
6. Bank fees and merchant fees (input-taxed vs taxable merchant fees)
7. Loan repayment split into principal and interest
8. Transfer from business to personal account (owner drawings)
9. Overseas software subscription with or without GST charged
10. Trade-in of an old van against a new one (a sale and a purchase)

## Sources (ATO)

- Simpler BAS: https://ato.gov.au/simplerBAS
- Simpler BAS GST bookkeeping guide: https://www.ato.gov.au/businesses-and-organisations/preparing-lodging-and-paying/business-activity-statements-bas/goods-and-services-tax-gst/simpler-bas-gst-bookkeeping-guide
- When you can claim a GST credit: https://www.ato.gov.au/businesses-and-organisations/gst-excise-and-indirect-taxes/gst/claiming-gst-credits/when-you-can-claim-a-gst-credit
- When you cannot claim a GST credit: https://www.ato.gov.au/businesses-and-organisations/gst-excise-and-indirect-taxes/gst/claiming-gst-credits/when-you-cannot-claim-a-gst-credit
