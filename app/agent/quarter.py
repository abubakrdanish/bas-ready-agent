"""Load one business's quarter from frozen files. Never reads live Xero.

Two sources:
  * an input-format CSV (columns = schema.INPUT_FIELDS), e.g. data/examples/example_quarter.csv
  * the frozen test set, rebuilt from data/labels/to_label.csv + data/synthetic/ledger.csv with
    every label column stripped. Refused unless allow_test_set=True and the integrity checks pass.
"""
from __future__ import annotations

import csv
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from app.agent.schema import INPUT_FIELDS, ROOT

TEST_SET = ROOT / "data" / "labels" / "to_label.csv"
LEDGER = ROOT / "data" / "synthetic" / "ledger.csv"
ENTITY_OF_SOURCE = {"synthetic": "Fictional Floors", "demo_bank": "Demo Company (AU)",
                    "demo_invoice": "Demo Company (AU)", "demo_bill": "Demo Company (AU)",
                    "demo_credit_note": "Demo Company (AU)"}
RECORD_TYPE = {"synthetic": "bank feed line", "demo_bank": "bank transaction",
               "demo_invoice": "sales invoice line", "demo_bill": "bill line",
               "demo_credit_note": "credit note line"}


@dataclass(frozen=True)
class Quarter:
    entity: str
    start: date
    end: date
    rows: tuple[dict, ...]
    source_file: str


def _clean(row: dict) -> dict:
    return {k: (row.get(k) or "").strip() for k in INPUT_FIELDS}


def load_input_csv(path: Path, entity: str, start: date, end: date) -> Quarter:
    path = path.resolve()
    if path == TEST_SET.resolve():
        raise PermissionError("use load_test_set() for the test set")
    with path.open(newline="") as f:
        reader = csv.DictReader(f)
        extra = set(reader.fieldnames or []) - set(INPUT_FIELDS)
        if extra:
            raise ValueError(f"{path.name} has columns the model must not see: {sorted(extra)}")
        rows = [_clean(r) for r in reader if r.get("entity", "").strip() == entity]
    if not rows:
        raise ValueError(f"no rows for entity {entity!r} in {path.name}")
    return Quarter(entity, start, end, tuple(rows), str(path.relative_to(ROOT)))


def load_test_set(entity: str, start: date, end: date, *, allow_test_set: bool = False) -> Quarter:
    if not allow_test_set:
        raise PermissionError("test set refused: pass allow_test_set=True only for a "
                              "preregistered evaluation run")
    from app.agent.integrity import verify_for_test_run
    verify_for_test_run()  # raises if the test set or any frozen file differs from the log
    with LEDGER.open(newline="") as f:
        ledger = {r["txn_id"]: r for r in csv.DictReader(f)}
    rows = []
    with TEST_SET.open(newline="") as f:
        for r in csv.DictReader(f):  # file order = to_label.csv order (preregistered)
            if ENTITY_OF_SOURCE[r["source"]] != entity:
                continue
            row = {"txn_id": r["txn_id"], "entity": entity,
                   "record_type": RECORD_TYPE[r["source"]], "date": r["date"],
                   "payee": r["payee"], "description": r["description"], "amount": r["amount"]}
            if r["source"] == "synthetic":
                lg = ledger[r["txn_id"]]
                row |= {"account": lg["account"], "has_tax_invoice": lg["has_tax_invoice"],
                        "supplier_gst_registered": lg["supplier_gst_registered"]}
            else:
                row["xero_code"] = r["xero_or_intended_code"]  # the existing Xero code
            rows.append(_clean(row))
    return Quarter(entity, start, end, tuple(rows), str(TEST_SET.relative_to(ROOT)))
