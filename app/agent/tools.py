"""The model's tools and validation of what it submits.

Every problem found is returned with a type, so the run log keeps made-up items (PREREGISTRATION
section 3.5) even when a retry later fixes them:
  made_up_txn, amount_mismatch, bad_code, bad_flag   -> made-up items
  schema, duplicate_txn, missing_rows, bad_value     -> other tool-call failures
"""
from __future__ import annotations

import json
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path

from app.agent.schema import FLAGS, code_names

HERE = Path(__file__).resolve().parent
MADE_UP_TYPES = {"made_up_txn", "amount_mismatch", "bad_code", "bad_flag"}


def tool_definitions(allow_abstain: bool) -> list[dict]:
    return json.loads((HERE / ("tools.json" if allow_abstain else "tools_forced.json")).read_text())


def _amt(v) -> Decimal | None:
    try:
        return Decimal(str(v).replace(",", "").replace("$", "").strip())
    except (InvalidOperation, ValueError):
        return None


def find_possible_duplicates(quarter_rows: list[dict], txn_id: str) -> dict:
    by_id = {r["txn_id"]: r for r in quarter_rows}
    if txn_id not in by_id:
        return {"error": f"unknown txn_id {txn_id!r}"}
    me = by_id[txn_id]
    d0, a0, p0 = date.fromisoformat(me["date"]), _amt(me["amount"]), me["payee"].casefold().strip()
    matches = [
        {k: r[k] for k in ("txn_id", "date", "payee", "description", "amount")}
        for r in quarter_rows
        if r["txn_id"] != txn_id and r["payee"].casefold().strip() == p0
        and _amt(r["amount"]) == a0 and abs((date.fromisoformat(r["date"]) - d0).days) <= 3
    ]
    return {"txn_id": txn_id, "matches": matches}


def validate_submission(payload, batch: list[dict], allow_abstain: bool
                        ) -> tuple[dict[str, dict], list[dict]]:
    """Returns (accepted results by txn_id, problems). Accepted rows passed every check."""
    problems: list[dict] = []
    codes, flag_set = set(code_names()), set(FLAGS)
    rows = {r["txn_id"]: r for r in batch}
    results = payload.get("results") if isinstance(payload, dict) else None
    if not isinstance(results, list):
        return {}, [{"type": "schema", "txn_id": None, "detail": "results must be a list"}]

    accepted: dict[str, dict] = {}
    seen: set[str] = set()
    for item in results:
        if not isinstance(item, dict):
            problems.append({"type": "schema", "txn_id": None, "detail": "result is not an object"})
            continue
        tid = str(item.get("txn_id", ""))
        bad = []
        if tid not in rows:
            problems.append({"type": "made_up_txn", "txn_id": tid,
                             "detail": "txn_id is not in this batch"})
            continue
        if tid in seen:
            problems.append({"type": "duplicate_txn", "txn_id": tid, "detail": "submitted twice"})
            continue
        seen.add(tid)
        a = _amt(item.get("amount"))
        if a is None or abs(a - _amt(rows[tid]["amount"])) > Decimal("0.005"):
            bad.append({"type": "amount_mismatch", "detail":
                        f"amount {item.get('amount')!r} differs from input {rows[tid]['amount']}"})
        abstain = bool(item.get("abstain")) if allow_abstain else False
        if not allow_abstain and "abstain" in item:
            bad.append({"type": "schema", "detail": "abstain is not allowed in this run"})
        code = item.get("code")
        if abstain:
            if code not in (None, ""):
                bad.append({"type": "bad_value", "detail": "code must be null when abstaining"})
            code = None
        elif code not in codes:
            bad.append({"type": "bad_code", "detail": f"code {code!r} is not an allowed tax code"})
        flags = item.get("flags") or []
        if not isinstance(flags, list):
            bad.append({"type": "schema", "detail": "flags must be a list"})
            flags = []
        for fl in flags:
            if fl not in flag_set:
                bad.append({"type": "bad_flag", "detail": f"flag {fl!r} is not allowed"})
        conf = item.get("confidence")
        if not isinstance(conf, (int, float)) or isinstance(conf, bool) or not 0 <= conf <= 1:
            bad.append({"type": "bad_value", "detail": "confidence must be a number 0 to 1"})
        pct = item.get("business_use_pct")
        if pct is not None and (not isinstance(pct, (int, float)) or isinstance(pct, bool)
                                or not 0 <= pct <= 100):
            bad.append({"type": "bad_value", "detail": "business_use_pct must be null or 0 to 100"})
        if bad:
            problems += [{**b, "txn_id": tid} for b in bad]
            continue
        accepted[tid] = {"txn_id": tid, "amount": rows[tid]["amount"], "code": code,
                         "abstain": abstain, "confidence": float(conf),
                         "business_use_pct": pct, "flags": list(dict.fromkeys(flags)),
                         "reason": str(item.get("reason", ""))[:500]}
    missing = [t for t in rows if t not in accepted and t not in
               {p["txn_id"] for p in problems}]
    if missing:
        problems.append({"type": "missing_rows", "txn_id": None,
                         "detail": f"no result for: {', '.join(missing)}"})
    return accepted, problems


def problems_message(problems: list[dict]) -> str:
    lines = [f"- {p['txn_id'] or '(batch)'}: {p['detail']}" for p in problems]
    return ("Some results were rejected. Fix these and call submit_results again with ALL rows "
            "of the batch:\n" + "\n".join(lines))
