"""BAS totals (G1, 1A, 1B) computed in code from coded rows. A model never computes these.

Rules (PREREGISTRATION.md section 3.2):
  * rows flagged out_of_period are left out
  * rows flagged possible_duplicate are left out (the flag marks the later copy, so each
    transaction is counted once)
  * G1 (GST-inclusive) = sum of A over OUTPUT, EXEMPTOUTPUT, EXEMPTEXPORT, plus INPUTTAXED with A > 0
  * 1A = sum of A/11 over OUTPUT
  * 1B = sum of (-A)/11 * p/100 over INPUT and CAPEXINPUT, p = business_use_pct (blank = 100);
    rows flagged no_tax_invoice are held back (left out of 1B)
  * EXEMPTEXPENSES, BASEXCLUDED, INPUTTAXED with A <= 0 add nothing
A is the GST-inclusive amount, positive = money in. Abstained rows have no code and are left out
here; they are listed for human review (the evaluation fills them with label values).
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from decimal import ROUND_HALF_UP, Decimal

from app.agent.schema import CREDIT_CODES, SALES_CODES

CENT = Decimal("0.01")


@dataclass
class BasResult:
    G1: Decimal = Decimal(0)
    A1: Decimal = Decimal(0)   # label 1A
    B1: Decimal = Decimal(0)   # label 1B
    rows_used: int = 0
    out_of_period: list[str] = field(default_factory=list)
    duplicates: list[str] = field(default_factory=list)
    gst_held_back: list[str] = field(default_factory=list)   # no_tax_invoice, GST not in 1B
    held_back_gst: Decimal = Decimal(0)
    needs_review: list[str] = field(default_factory=list)    # abstained or no code

    def as_dict(self) -> dict:
        d = asdict(self)
        for k in ("G1", "A1", "B1", "held_back_gst"):
            d[k] = str(getattr(self, k).quantize(CENT, ROUND_HALF_UP))
        d["1A"], d["1B"] = d.pop("A1"), d.pop("B1")
        return d


def _dec(v) -> Decimal:
    return Decimal(str(v)) if v not in (None, "") else Decimal(0)


def compute_bas(rows: list[dict]) -> BasResult:
    """rows: dicts with txn_id, amount, code (None if abstained), business_use_pct, flags (list),
    abstain (bool, optional). Only rows of one entity and one quarter should be passed."""
    out = BasResult()
    for r in rows:
        tid, flags = r["txn_id"], set(r.get("flags") or [])
        if "out_of_period" in flags:
            out.out_of_period.append(tid)
            continue
        if "possible_duplicate" in flags:
            out.duplicates.append(tid)
            continue
        code = r.get("code")
        if r.get("abstain") or not code:
            out.needs_review.append(tid)
            continue
        a = _dec(r["amount"])
        out.rows_used += 1
        if code in SALES_CODES or (code == "INPUTTAXED" and a > 0):
            out.G1 += a
        if code == "OUTPUT":
            out.A1 += a / 11
        if code in CREDIT_CODES:
            pct = _dec(r.get("business_use_pct")) if r.get("business_use_pct") not in (None, "") \
                else Decimal(100)
            gst = -a / 11 * pct / 100
            if "no_tax_invoice" in flags:
                out.gst_held_back.append(tid)
                out.held_back_gst += gst
            else:
                out.B1 += gst
    return out
