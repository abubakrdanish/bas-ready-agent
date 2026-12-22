"""Shared field lists, flags and tax codes."""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
TAX_CODES_FILE = ROOT / "data" / "tax_codes.json"

# The only row fields a model ever sees. Labels, reasons, label_source and the generator's
# intended codes are never in this list.
INPUT_FIELDS = ["txn_id", "entity", "record_type", "date", "payee", "description", "amount",
                "account", "has_tax_invoice", "supplier_gst_registered", "xero_code"]

FLAGS = ["possible_duplicate", "no_tax_invoice", "private_use", "wrong_code_in_xero",
         "out_of_period", "no_abn_withholding", "uncertain"]

SALES_CODES = {"OUTPUT", "EXEMPTOUTPUT", "EXEMPTEXPORT"}
CREDIT_CODES = {"INPUT", "CAPEXINPUT"}


def tax_codes() -> list[dict]:
    return json.loads(TAX_CODES_FILE.read_text())["codes"]


def code_names() -> list[str]:
    return [c["code"] for c in tax_codes()]
