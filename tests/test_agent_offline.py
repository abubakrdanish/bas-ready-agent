"""Offline tests: no model or network calls. The ScriptedProvider stands in for a model."""
from __future__ import annotations

import csv
import json
from datetime import date
from decimal import Decimal

import pytest

from app.agent.bas import compute_bas
from app.agent.providers import Response, ScriptedProvider, ToolCall
from app.agent.quarter import load_input_csv, load_test_set
from app.agent.runner import render_system_prompt, run_quarter
from app.agent.schema import FLAGS, ROOT, code_names
from app.agent.tools import tool_definitions, validate_submission

EXAMPLES = ROOT / "data" / "examples" / "example_quarter.csv"
ENTITY = "Example Tiling Co"
Q = (date(2026, 10, 1), date(2026, 12, 31))


def quarter():
    return load_input_csv(EXAMPLES, ENTITY, *Q)


def expected() -> dict[str, dict]:
    with (ROOT / "data" / "examples" / "expected.csv").open() as f:
        return {r["txn_id"]: r for r in csv.DictReader(f)}


def answer(row, exp, **over):
    return {"txn_id": row["txn_id"], "amount": row["amount"], "code": exp["expected_code"],
            "abstain": False, "confidence": 0.9, "business_use_pct": None,
            "flags": [f for f in exp["expected_flags"].split(";") if f], "reason": exp["note"],
            **over}


def batch_rows(messages):
    text = messages[0]["text"]
    return json.loads(text[text.index("["):text.rindex("]") + 1])


# ------------------------------------------------------------------ BAS rules
def test_bas_rules_on_hand_checked_example():
    exp = expected()
    rows = [answer(r, exp[r["txn_id"]]) for r in quarter().rows]
    b = compute_bas(rows).as_dict()
    # EX01 sale 2860 -> G1 2860, 1A 260. EX02 1B 37.50, EX09 1B 290. EX03 duplicate and EX08
    # out of period are left out. EX06 no tax invoice: 134/11 = 12.18 held back from 1B.
    assert (b["G1"], b["1A"], b["1B"]) == ("2860.00", "260.00", "327.50")
    assert b["held_back_gst"] == "12.18" and b["gst_held_back"] == ["EX06"]
    assert b["duplicates"] == ["EX03"] and b["out_of_period"] == ["EX08"]


def test_bas_business_use_refunds_inputtaxed_sales_and_abstain():
    rows = [
        {"txn_id": "a", "amount": "-110.00", "code": "INPUT", "business_use_pct": 60, "flags": []},
        {"txn_id": "b", "amount": "55.00", "code": "INPUT", "flags": []},       # supplier refund
        {"txn_id": "c", "amount": "-220.00", "code": "OUTPUT", "flags": []},    # credit note
        {"txn_id": "d", "amount": "5.10", "code": "INPUTTAXED", "flags": []},   # interest earned
        {"txn_id": "e", "amount": "-15.00", "code": "INPUTTAXED", "flags": []}, # bank fee
        {"txn_id": "f", "amount": "-99.00", "code": None, "abstain": True, "flags": []},
        {"txn_id": "g", "amount": "1000.00", "code": "EXEMPTEXPORT", "flags": []},
    ]
    b = compute_bas(rows)
    assert b.B1 == Decimal("6") - Decimal("5")            # 10 * 60% - 5 refund
    assert b.G1 == Decimal("-220") + Decimal("5.10") + Decimal("1000")
    assert b.A1 == Decimal("-20")
    assert b.needs_review == ["f"]


# ------------------------------------------------------------------ inputs and frozen files
def test_model_input_has_no_label_columns(tmp_path):
    leaky = tmp_path / "leaky.csv"
    leaky.write_text(EXAMPLES.read_text().replace("xero_code\n", "xero_code,final_code\n", 1))
    with pytest.raises(ValueError, match="must not see"):
        load_input_csv(leaky, ENTITY, *Q)


def test_test_set_refused_without_flag():
    with pytest.raises(PermissionError):
        load_test_set("Fictional Floors", *Q)
    with pytest.raises(PermissionError):
        load_input_csv(ROOT / "data" / "labels" / "to_label.csv", "Fictional Floors", *Q)


def test_tools_match_tax_codes_and_flags():
    for forced in (False, True):
        item = tool_definitions(not forced)[1]["input_schema"]["properties"]["results"]["items"]
        assert [c for c in item["properties"]["code"]["enum"] if c] == code_names()
        assert item["properties"]["flags"]["items"]["enum"] == FLAGS
        assert ("abstain" in item["properties"]) is (not forced)


def test_prompt_renders_fully():
    for abstain in (True, False):
        p = render_system_prompt(quarter(), abstain)
        assert "<<" not in p and ENTITY in p and "INPUTTAXED" in p and "Simpler BAS" in p
        assert ("abstain" in p) is abstain


# ------------------------------------------------------------------ validation
def test_validation_catches_made_up_items():
    rows = list(quarter().rows)[:2]
    exp = expected()
    sub = {"results": [answer(rows[0], exp["EX01"], amount="2860.01"),
                       answer(rows[1], exp["EX02"], code="GST10"),
                       answer(rows[1], exp["EX02"], txn_id="EX99", flags=["vibes"])]}
    ok, problems = validate_submission(sub, rows, allow_abstain=True)
    assert ok == {}
    assert {p["type"] for p in problems} == {"amount_mismatch", "bad_code", "made_up_txn"}


# ------------------------------------------------------------------ the agent loop
def scripted_correct(fail_first=False):
    exp, state = expected(), {"calls": 0}

    def script(system, messages, tools):
        state["calls"] += 1
        rows = batch_rows(messages)
        if messages[-1]["role"] == "user" and len(messages) == 1:
            return Response([ToolCall("d1", "find_possible_duplicates", {"txn_id": "EX03"})],
                            "", [], 100, 10, "scripted-offline")
        results = [answer(r, exp[r["txn_id"]]) for r in rows]
        if fail_first and state["calls"] == 2:
            results[0]["amount"] = "1.00"   # first submission wrong, fixed on retry
        return Response([ToolCall(f"s{state['calls']}", "submit_results", {"results": results})],
                        "", [], 100, 50, "scripted-offline")
    return script


def test_run_quarter_end_to_end_offline():
    run = run_quarter(quarter(), ScriptedProvider(scripted_correct()))
    assert run["rows"] == 10 and not run["missing"] and run["tool_failures"] == 0
    assert run["bas"]["1B"] == "327.50" and run["bas"]["duplicates"] == ["EX03"]
    assert run["batches"][0]["dup_lookups"] == 1 and run["made_up_items"] == {}


def test_retry_after_bad_submission_is_counted():
    run = run_quarter(quarter(), ScriptedProvider(scripted_correct(fail_first=True)))
    assert not run["missing"] and run["tool_failures"] == 1
    assert run["made_up_items"] == {"amount_mismatch": 1}   # kept even though the retry fixed it


def test_rows_go_missing_after_retries_exhausted():
    def script(system, messages, tools):
        return Response([ToolCall("x", "submit_results", {"results": []})], "", [], 1, 1, "s")
    run = run_quarter(quarter(), ScriptedProvider(script))
    assert len(run["missing"]) == 10 and run["tool_failures"] == 3
    assert len(run["bas"]["needs_review"]) == 10
