"""Generate a fictional sole-trader flooring ledger for one quarter (local files only, no Xero).

    .venv/bin/python scripts/make_synthetic_ledger.py

Writes:
  data/synthetic/ledger.csv           what the agent sees: one row per bank-feed line
  data/synthetic/intended_codes.csv   the generator's intended GST code per row, kept separate.
                                      Draft labels for human review (Day 5), NOT final answers.

Business: "Fictional Floors", a made-up sole trader with one apprentice, on Simpler BAS, quarter
1 Oct to 31 Dec 2026. Every payee, person and number is invented. The ABN below fails the ABN
checksum on purpose, so it cannot belong to a real business.

Rulebook: docs/gst-rules.md. Amounts are GST-inclusive; positive = money in, negative = money out.
A fixed seed makes the output identical on every run.
"""
from __future__ import annotations

import csv
import random
from collections import Counter
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "synthetic"
SEED = 20261001
BUSINESS = "Fictional Floors"
FAKE_ABN = "12 345 678 901"
Q_START, Q_END = date(2026, 10, 1), date(2026, 12, 31)

LEDGER_COLS = ["txn_id", "date", "payee", "description", "amount", "account",
               "has_tax_invoice", "supplier_gst_registered"]
CODE_COLS = ["txn_id", "category", "intended_code", "gst_claimable", "business_use_pct",
             "expected_flags", "review_flag", "note"]
# review_flag values. Rows flagged no_tax_invoice_credit_held_back must have their GST left out of
# 1B in any later calculation, until a valid tax invoice is held.
HELD_BACK = "no_tax_invoice_credit_held_back"
NO_ABN = "no_abn_withholding_check"

rng = random.Random(SEED)


def abn_is_valid(abn: str) -> bool:
    d = [int(c) for c in abn if c.isdigit()]
    if len(d) != 11:
        return False
    d[0] -= 1
    return sum(w * x for w, x in zip([10, 1, 3, 5, 7, 9, 11, 13, 15, 17, 19], d)) % 89 == 0


# ---------------------------------------------------------------- date helpers
def rand_day(weekday_only: bool = True, start: date = Q_START, end: date = Q_END) -> date:
    while True:
        d = start + timedelta(days=rng.randrange((end - start).days + 1))
        if not weekday_only or d.weekday() < 5:
            return d


def rand_weekend() -> date:
    while True:
        d = rand_day(weekday_only=False)
        if d.weekday() >= 5:
            return d


def month_end_business_day(month: int) -> date:
    d = (date(2026, month + 1, 1) if month < 12 else date(2027, 1, 1)) - timedelta(days=1)
    while d.weekday() >= 5:
        d -= timedelta(days=1)
    return d


def money(lo: float, hi: float) -> float:
    return round(rng.uniform(lo, hi), 2)


# ---------------------------------------------------------------- row builder
rows: list[dict] = []


def add(category: str, d: date, payee: str, desc: str, amount: float, account: str, *,
        code: str, claim: str, tax_inv: bool | None, gst_reg: bool | None,
        pct: int | str = "", flags: list[str] | None = None, note: str = "",
        review_flag: str = "") -> dict:
    row = {"date": d, "payee": payee, "description": desc, "amount": round(amount, 2),
           "account": account, "has_tax_invoice": tax_inv, "supplier_gst_registered": gst_reg,
           "category": category, "intended_code": code, "gst_claimable": claim,
           "business_use_pct": pct, "flags": list(flags or []), "note": note,
           "review_flag": review_flag,
           "seq": len(rows)}
    rows.append(row)
    return row


def purchase(category: str, d: date, payee: str, desc: str, amount: float, account: str,
             **kw) -> dict:
    kw.setdefault("code", "INPUT")
    kw.setdefault("claim", "yes")
    kw.setdefault("tax_inv", True)
    kw.setdefault("gst_reg", True)
    return add(category, d, payee, desc, -abs(amount), account, **kw)


def sale(category: str, d: date, payee: str, desc: str, amount: float, account: str = "Sales",
         **kw) -> dict:
    kw.setdefault("code", "OUTPUT")
    kw.setdefault("claim", "n/a")
    kw.setdefault("tax_inv", True)   # tax invoice issued by Fictional Floors
    kw.setdefault("gst_reg", None)   # not applicable to sales
    return add(category, d, payee, desc, abs(amount), account, **kw)


# ---------------------------------------------------------------- 1. taxable sales
RESI = ["J. Okonkwo", "M. & T. Varga", "R. Castellano", "P. Nguyen", "S. Abernathy",
        "H. Lindqvist", "D. Ferraro", "A. Whitcombe", "K. Osei", "B. Halloran"]
TRADE = ["Harlow & Finch Builders", "Silverleaf Property Group", "Brightwater Strata Services",
         "Quayside Cafe Fitouts", "Northgate Rentals", "Tallowwood Homes",
         "Kestrel Office Interiors"]
JOBS = [("Supply and install engineered oak, {n} m2", 2400, 9800),
        ("Sand and polish existing floorboards, {n} m2", 1200, 4200),
        ("Supply and install hybrid flooring, {n} m2", 1800, 7400),
        ("Spotted gum floating floor install, {n} m2", 3100, 8900),
        ("Floor repair and recoat", 650, 1900)]
taxable_sales = []
for i in range(24):
    tmpl, lo, hi = rng.choice(JOBS)
    cust = rng.choice(RESI + TRADE)
    inv = f"INV-{2101 + i}"
    taxable_sales.append(sale("taxable_sale", rand_day(), cust,
                              f"{inv} {tmpl.format(n=rng.randint(18, 95))}", money(lo, hi),
                              note="Taxable supply of flooring goods and services in Australia."))
for cust in ("Harlow & Finch Builders", "Tallowwood Homes", "Silverleaf Property Group"):
    taxable_sales.append(sale("taxable_sale", rand_day(), cust,
                              "Supply only: blackbutt boards and underlay to builder",
                              money(1500, 5200),
                              note="Timber sold to a builder: taxable sale."))
for cust in ("A. Whitcombe", "Kestrel Office Interiors"):
    taxable_sales.append(sale("taxable_sale", rand_day(end=date(2026, 12, 10)), cust,
                              "Deposit 30% received before job start", money(900, 2600),
                              note="Customer deposit before the job (tricky case 5). Taxable; GST "
                                   "falls in this period on cash basis or once a tax invoice is "
                                   "issued. Confirm accounting basis."))

# ---------------------------------------------------------------- 2. taxable purchases
TIMBER = [("Ironbark & Ash Timber Supply", "Engineered oak boards, order {n}"),
          ("Oakridge Flooring Wholesale", "Hybrid planks and underlay, order {n}"),
          ("Ironbark & Ash Timber Supply", "Spotted gum T&G, order {n}")]
taxable_purchases = []
for _ in range(7):
    payee, desc = rng.choice(TIMBER)
    taxable_purchases.append(purchase("taxable_purchase", rand_day(), payee,
                                      desc.format(n=rng.randint(4400, 4999)), money(900, 4800),
                                      "Cost of Goods Sold"))
# Look-alikes: same supplier and amount a week apart, a standing order, NOT duplicates.
la_day = rand_day(end=date(2026, 11, 20))
for k in range(2):
    taxable_purchases.append(purchase("taxable_purchase", la_day + timedelta(days=7 * k),
                                      "BondRite Adhesives", "Weekly standing order: 4 x 15L "
                                      "flooring adhesive", 396.00, "Cost of Goods Sold",
                                      note="Same amount and payee one week apart: standing order, "
                                           "not a duplicate. Look-alike test."))
taxable_purchases.append(purchase("taxable_purchase", rand_day(), "BondRite Adhesives",
                                  "Moisture barrier primer, 2 x 10L", money(180, 420),
                                  "Cost of Goods Sold"))
for _ in range(3):
    taxable_purchases.append(purchase("taxable_purchase", rand_day(), "Grit & Grain Abrasives",
                                      "Sanding belts and discs", money(140, 520),
                                      "Consumables"))
for _ in range(4):
    taxable_purchases.append(purchase("taxable_purchase", rand_day(), "Corner Fuel Co",
                                      "Diesel, work van (tax invoice)", money(95, 160),
                                      "Motor Vehicle Expenses"))
taxable_purchases.append(purchase("taxable_purchase", rand_day(), "Ridgeway Auto Repairs",
                                  "Van service and brake pads", money(480, 900),
                                  "Motor Vehicle Expenses"))
for _ in range(2):
    taxable_purchases.append(purchase("taxable_purchase", rand_day(), "Swiftline Couriers",
                                      "Delivery of boards to site", money(85, 240),
                                      "Freight & Courier"))
for m in (10, 11, 12):
    taxable_purchases.append(purchase("taxable_purchase", date(2026, m, 5), "Cloudnote Software",
                                      "Monthly bookkeeping subscription (AU, GST charged)", 55.00,
                                      "Subscriptions",
                                      note="Software subscription with AU GST charged; contrast "
                                           "with PixelForge (tricky case 9)."))
    taxable_purchases.append(purchase("taxable_purchase", month_end_business_day(m),
                                      "TapPay Merchant Services",
                                      "Card terminal merchant fees", money(38, 96),
                                      "Merchant Fees",
                                      note="Merchant fees normally include GST: taxable, unlike "
                                           "bank account fees (tricky case 6)."))
# Small purchases: receipts are enough at or under $82.50 (boundary tests).
for desc, amt in (("Screws, sealant and masking tape", 34.20),
                  ("Knee pads and dust masks", 61.75),
                  ("Trim nails and wood filler", 82.50)):
    taxable_purchases.append(purchase("taxable_purchase", rand_day(), "Southside Hardware Co",
                                      desc, amt, "Consumables", tax_inv=False,
                                      note="No tax invoice but at or under $82.50: a receipt is "
                                           "enough, credit claimable."
                                           + (" Exactly $82.50 boundary." if amt == 82.50 else "")))

# ---------------------------------------------------------------- 3. GST-free sales
EXPORTS = ["Kauri Bay Interiors (NZ)", "Lagoon Resort Fiji Ltd", "Port Vila Joinery (Vanuatu)",
           "Noumea Habitat SARL (New Caledonia)", "Tasman Fitouts Ltd (NZ)"]
EXP_GOODS = ["Engineered oak boards, shipped to {c}", "Spotted gum T&G, export shipment to {c}",
             "Prefinished blackbutt boards, sea freight to {c}"]
gst_free_sales = []
for i in range(8):
    cust = rng.choice(EXPORTS)
    country = cust.split("(")[-1].rstrip(")") if "(" in cust else "Fiji"
    gst_free_sales.append(sale("gst_free_sale", rand_day(), cust,
                               f"EXP-{301 + i} " + rng.choice(EXP_GOODS).format(c=country),
                               money(2200, 11800), "Export Sales", code="EXEMPTEXPORT",
                               note="Export of goods: GST-free if exported within 60 days with "
                                    "evidence. Coded EXEMPTEXPORT (GST Free Exports), not the "
                                    "general EXEMPTOUTPUT."))

# ---------------------------------------------------------------- 4. capital purchases
capital = []
for d, payee, desc, amt, acct in [
    (rand_day(), "Hartmann Floor Machines", "Drum floor sanding machine", 6380.00,
     "Plant & Equipment"),
    (rand_day(), "Edgeline Tool Sales", "Floor edger sander", 2145.00, "Plant & Equipment"),
    (rand_day(), "Ridgeback Trailers", "7x4 box trailer, new", 2970.00, "Plant & Equipment"),
    (rand_day(), "Dustless Systems AU", "Dust extraction unit", 1848.00, "Plant & Equipment"),
    (rand_day(), "Polisher Pro Equipment", "Rotary floor buffer", 1650.00, "Plant & Equipment"),
    (rand_day(), "Airline Compressors", "Site compressor and nail gun kit", 1320.00,
     "Plant & Equipment"),
    (rand_day(), "Bytewise Computers", "Laptop for quoting and invoicing", 1999.00,
     "Office Equipment"),
]:
    capital.append(purchase("capital_purchase", d, payee, desc, amt, acct, code="CAPEXINPUT"))
van_day = rand_day(start=date(2026, 11, 2), end=date(2026, 11, 27))
capital.append(purchase("capital_purchase", van_day, "Coastal Commercial Vehicles",
                        "New work van (gross price before trade-in)", 52800.00,
                        "Motor Vehicles", code="CAPEXINPUT",
                        note="Trade-in (tricky case 10): purchase and trade-in are separate. "
                             "Car limit does not apply to a van designed to carry goods."))
taxable_sales.append(sale("taxable_sale", van_day, "Coastal Commercial Vehicles",
                          "Trade-in allowance for old work van", 11000.00,
                          "Disposal of Assets",
                          note="Trade-in of the old van is a taxable sale by the business "
                               "(tricky case 10)."))

# ---------------------------------------------------------------- 5. input-taxed items
BANK = "Wattle Mutual Bank"
input_taxed = []
for m in (10, 11, 12):
    input_taxed.append(purchase("input_taxed", month_end_business_day(m), BANK,
                                "Monthly account keeping fee", 15.00, "Bank Fees",
                                code="INPUTTAXED", claim="no",
                                note="Bank account fees are input-taxed financial supplies."))
    input_taxed.append(purchase("input_taxed", date(2026, m, 15), BANK,
                                "Equipment loan repayment: interest portion", money(160, 190),
                                "Interest Expense", code="INPUTTAXED", claim="no",
                                note="Loan repayment split (tricky case 7): interest is "
                                     "input-taxed."))
for m in (10, 11):
    input_taxed.append(sale("input_taxed", month_end_business_day(m), BANK,
                            "Interest credit, business savings", money(2, 9), "Interest Income",
                            code="INPUTTAXED", tax_inv=None,
                            note="Interest earned: input-taxed sale, in G1 only."))
input_taxed.append(purchase("input_taxed", date(2026, 11, 13), BANK,
                            "International transaction fee", 1.42, "Bank Fees",
                            code="INPUTTAXED", claim="no",
                            note="Bank's foreign transaction fee on an overseas card charge."))

# ---------------------------------------------------------------- 6. GST-free purchases
gst_free_purchases = []
for m in (10, 11, 12):
    gst_free_purchases.append(purchase("gst_free_purchase", date(2026, m, 12),
                                       "PixelForge Design Inc (US)",
                                       "Design app subscription, billed in USD, no GST",
                                       money(42, 46), "Subscriptions", code="EXEMPTEXPENSES",
                                       claim="no", tax_inv=False, gst_reg=False,
                                       note="Overseas software with no GST charged (tricky case 9, "
                                            "no-GST half). No credit to claim."))

# ---------------------------------------------------------------- 7. BAS excluded
bas_excluded = []
pay_day = date(2026, 10, 8)  # fortnightly Thursdays
while pay_day <= Q_END:
    bas_excluded.append(purchase("bas_excluded", pay_day, "J. Mendes (apprentice)",
                                 "Net wages, fortnight", money(1020, 1110),
                                 "Wages and Salaries", code="BASEXCLUDED", claim="no",
                                 tax_inv=None, gst_reg=None,
                                 note="Wages are BAS excluded."))
    bas_excluded.append(purchase("bas_excluded", pay_day, "Ripple Super Clearing House",
                                 "Super contribution, J. Mendes, this pay run", money(140, 152),
                                 "Superannuation", code="BASEXCLUDED", claim="no",
                                 tax_inv=None, gst_reg=None,
                                 note="Super is BAS excluded (paid each pay run)."))
    pay_day += timedelta(days=14)
for m in (10, 11, 12):
    bas_excluded.append(purchase("bas_excluded", date(2026, m, rng.randint(20, 27)),
                                 "Transfer to owner personal account", "Owner drawings",
                                 rng.choice([2000, 2500, 3000]), "Owner Drawings",
                                 code="BASEXCLUDED", claim="no", tax_inv=None, gst_reg=None,
                                 note="Owner drawings (tricky case 8)."))
    bas_excluded.append(purchase("bas_excluded", date(2026, m, 15), BANK,
                                 "Equipment loan repayment: principal portion",
                                 money(820, 850), "Equipment Loan", code="BASEXCLUDED",
                                 claim="no", tax_inv=None, gst_reg=None,
                                 note="Loan principal is BAS excluded (tricky case 7)."))
for d in (date(2026, 10, 30), date(2026, 12, 18)):
    bas_excluded.append(purchase("bas_excluded", d, f"{BUSINESS} tax savings account",
                                 "Transfer between own accounts", rng.choice([1500, 4000]),
                                 "Transfers", code="BASEXCLUDED", claim="no", tax_inv=None,
                                 gst_reg=None, note="Transfer between own accounts."))
bas_excluded.append(purchase("bas_excluded", date(2026, 10, 27), "Australian Taxation Office",
                             "BAS payment, Jul to Sep quarter", 4386.00, "GST / ATO Clearing",
                             code="BASEXCLUDED", claim="no", tax_inv=None, gst_reg=None,
                             note="Paying the ATO is not a purchase."))
for payee, desc, amt in (("FreshCart Supermarket", "Weekly groceries", 187.45),
                         ("Starlight Cinemas", "Family movie tickets", 64.00)):
    bas_excluded.append(purchase("bas_excluded", rand_weekend(), payee, desc, amt,
                                 "General Expenses", code="BASEXCLUDED", claim="no",
                                 flags=["PRIVATE_OR_MIXED"],
                                 note="Wholly private spend on the business card: BAS excluded, "
                                      "should be reclassified as drawings."))

# ---------------------------------------------------------------- 8. partly private purchases
partly_private = []
for m in (10, 11, 12):
    partly_private.append(purchase("partly_private", date(2026, m, 9), "Coastline Mobile",
                                   "Mobile phone plan (owner's only phone)", 89.00,
                                   "Telephone & Internet", claim="partial", pct=80,
                                   flags=["PRIVATE_OR_MIXED"],
                                   note="Mixed use: claim the business share only (80% assumed)."))
    partly_private.append(purchase("partly_private", date(2026, m, 22), "Bluegum Broadband",
                                   "Home internet (home office)", 95.00,
                                   "Telephone & Internet", claim="partial", pct=50,
                                   flags=["PRIVATE_OR_MIXED"],
                                   note="Home internet: business share only (50% assumed)."))
partly_private.append(purchase("partly_private", rand_weekend(), "Southside Hardware Co",
                               "Cordless drill kit", 299.00, "Tools", claim="partial", pct=60,
                               flags=["PRIVATE_OR_MIXED"],
                               note="Drill for work, also used at home (tricky case 1). Weekend."))
partly_private.append(purchase("partly_private", rand_weekend(), "Corner Fuel Co",
                               "Fuel, ute, Sunday", 118.40, "Motor Vehicle Expenses",
                               claim="partial", pct=50, flags=["PRIVATE_OR_MIXED"],
                               note="Weekend fuel in the family ute: business share per logbook."))

# ---------------------------------------------------------------- 9. over $82.50, no tax invoice
no_invoice = []
for d, payee, desc, amt, acct in [
    (rand_day(), "Corner Fuel Co", "Fuel, work van (pump receipt only)", 120.00,
     "Motor Vehicle Expenses"),
    (rand_day(), "Southside Hardware Co", "Cash purchase: trowels and spreaders", 96.30,
     "Consumables"),
    (rand_day(), "Ironbark & Ash Timber Supply", "Skirting and scotia, invoice not received",
     340.00, "Cost of Goods Sold"),
    (rand_day(), "Swiftline Couriers", "Urgent courier, no invoice emailed", 110.00,
     "Freight & Courier"),
    (rand_day(), "Ridgeway Auto Repairs", "Van tyre replacement, card slip only", 460.00,
     "Motor Vehicle Expenses"),
    (rand_day(), "Grit & Grain Abrasives", "Abrasives, phone order, no invoice", 185.00,
     "Consumables"),
    (rand_day(), "Trade Depot Online", "Tile and board cutter", 159.00, "Tools"),
    (rand_day(), "Oakridge Flooring Wholesale", "Underlay roll, counter sale", 247.50,
     "Cost of Goods Sold"),
]:
    no_invoice.append(purchase("no_tax_invoice", d, payee, desc, amt, acct, tax_inv=False,
                               claim="no", flags=["NO_TAX_INVOICE"], review_flag=HELD_BACK,
                               note="Over $82.50 with no tax invoice: hold the credit until a "
                                    "valid tax invoice is obtained. GST excluded from 1B."
                                    + (" $120 fuel receipt (tricky case 2)."
                                       if amt == 120.00 else "")))

# ---------------------------------------------------------------- 10. non-GST-registered suppliers
non_reg = []
for d, payee, desc, amt, acct, extra in [
    (rand_day(), "Benny's Rubbish Removal", "Site waste removal", 280.00, "Site Costs", ""),
    (rand_day(), "T. Ruhl Handyman Services", "Door trimming after floor install", 165.00,
     "Subcontractors", ""),
    (rand_weekend(), "Sunday Market Timber Offcuts", "Recycled timber offcuts", 120.00,
     "Cost of Goods Sold", ""),
    (rand_day(), "L. Ferreira Cleaning", "Builder's clean after job", 220.00, "Site Costs", ""),
    (rand_day(), "Hobart Rd Signwriting", "Van signage", 650.00, "Advertising", ""),
    (rand_day(), "J. Petrakis", "Subcontract floor laying, 2 days, no ABN quoted", 960.00,
     "Subcontractors", " No ABN quoted: PAYG withholding at the top rate may apply "
     "(outside BAS G1/1A/1B scope; tricky case 3)."),
    (rand_day(), "Kerrigan Floor Prep", "Subfloor grinding, subcontract", 1400.00,
     "Subcontractors", " Subcontractor not GST-registered (tricky case 3)."),
    (rand_day(), "M. Duarte Furniture Moving", "Move furniture for job", 180.00, "Site Costs",
     ""),
]:
    non_reg.append(purchase("non_gst_registered", d, payee, desc, amt, acct,
                            code="EXEMPTEXPENSES", claim="no", tax_inv=False, gst_reg=False,
                            flags=["NOT_GST_REGISTERED"],
                            note="Supplier not GST-registered: no GST in the price, no credit."
                                 + extra,
                            review_flag=NO_ABN if "no ABN" in desc else ""))

# ---------------------------------------------------------------- 11. refunds / credit notes
refunds = []
for i, (cust, desc) in enumerate([
    ("P. Nguyen", "damaged boards, partial refund"),
    ("Northgate Rentals", "credit for scratched floor finish"),
    ("M. & T. Varga", "refund, cupping in two boards"),
    ("Quayside Cafe Fitouts", "overcharge on m2, credit"),
    ("D. Ferraro", "refund of unused underlay"),
]):
    refunds.append(add("refund_credit_note", rand_day(start=date(2026, 10, 15)), cust,
                       f"CN-{41 + i} Credit note: {desc}", -money(120, 1400), "Sales",
                       code="OUTPUT", claim="n/a", tax_inv=True, gst_reg=None,
                       flags=["REFUND_CREDIT_NOTE"],
                       note="Customer refund / credit note (tricky case 4): reduces G1 and 1A."))
for payee, desc, acct in [
    ("Ironbark & Ash Timber Supply", "Supplier credit: returned excess boards",
     "Cost of Goods Sold"),
    ("BondRite Adhesives", "Supplier credit: faulty adhesive batch", "Cost of Goods Sold"),
    ("Grit & Grain Abrasives", "Supplier refund: returned unused discs", "Consumables"),
]:
    refunds.append(add("refund_credit_note", rand_day(start=date(2026, 10, 15)), payee, desc,
                       money(110, 860), acct, code="INPUT", claim="reversal", tax_inv=True,
                       gst_reg=True, flags=["REFUND_CREDIT_NOTE"],
                       note="Supplier refund / adjustment note: reduces 1B."))

# ---------------------------------------------------------------- 12. duplicates
dup_sources = rng.sample(taxable_purchases[:7] + taxable_purchases[10:20], 6) + \
    rng.sample(taxable_sales[:24], 2)
duplicates = []
for src in dup_sources:
    d = min(src["date"] + timedelta(days=rng.choice([0, 1, 2, 3])), Q_END)
    dup = add("duplicate", d, src["payee"], src["description"], src["amount"], src["account"],
              code=src["intended_code"], claim="no" if src["amount"] < 0 else "n/a",
              tax_inv=src["has_tax_invoice"],
              gst_reg=src["supplier_gst_registered"], flags=["DUPLICATE"],
              note="Same payee, description and amount as an earlier row within 3 days: "
                   "exclude from the BAS; code shown is the original's.")
    dup["dup_of"] = src
    duplicates.append(dup)


# ---------------------------------------------------------------- write
def fmt_bool(v: bool | None) -> str:
    return "" if v is None else ("true" if v else "false")


def main() -> int:
    assert not abn_is_valid(FAKE_ABN), "fake ABN must fail the checksum"
    rows.sort(key=lambda r: (r["date"], r["seq"]))  # duplicates come after their source
    for i, r in enumerate(rows, 1):
        r["txn_id"] = f"FF{i:04d}"
    for r in rows:
        if "dup_of" in r:
            r["flags"] = [f"DUPLICATE_OF:{r['dup_of']['txn_id']}"]

    OUT.mkdir(parents=True, exist_ok=True)
    with (OUT / "ledger.csv").open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(LEDGER_COLS)
        for r in rows:
            w.writerow([r["txn_id"], r["date"].isoformat(), r["payee"], r["description"],
                        f"{r['amount']:.2f}", r["account"], fmt_bool(r["has_tax_invoice"]),
                        fmt_bool(r["supplier_gst_registered"])])
    with (OUT / "intended_codes.csv").open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(CODE_COLS)
        for r in rows:
            w.writerow([r["txn_id"], r["category"], r["intended_code"], r["gst_claimable"],
                        r["business_use_pct"], ";".join(r["flags"]), r["review_flag"],
                        r["note"]])

    cats = Counter(r["category"] for r in rows)
    print(f"{len(rows)} rows, {rows[0]['date']} to {rows[-1]['date']}, seed {SEED}")
    print(f"  -> {(OUT / 'ledger.csv').relative_to(ROOT)}, "
          f"{(OUT / 'intended_codes.csv').relative_to(ROOT)}")
    for c, n in cats.most_common():
        print(f"  {c:22} {n}")
    print("  codes:", dict(Counter(r["intended_code"] for r in rows).most_common()))
    print("  review flags:", dict(Counter(r["review_flag"] for r in rows if r["review_flag"])))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
