"""Offline checks of scripts/score_test_set.py on fabricated run records (no model, no API).

The fake runs are built from the labels themselves, so the expected scores are known exactly.
"""
from __future__ import annotations

import importlib.util
import json

import pytest

from app.agent.schema import ROOT

spec = importlib.util.spec_from_file_location("score", ROOT / "scripts" / "score_test_set.py")
S = importlib.util.module_from_spec(spec)
spec.loader.exec_module(S)
LABELS = S.load_labels()


def perfect(r, **over):
    return {"txn_id": r["txn_id"], "amount": r["amount"], "code": r["final_code"],
            "abstain": False, "confidence": 0.9,
            "business_use_pct": float(r["business_use_pct"]) if r["business_use_pct"] else None,
            "flags": sorted(r["flagset"]), "reason": "x", **over}


def attempt(results_by_entity, missing=()):
    recs = []
    for ent in S.ENTITIES:
        res = [x for x in results_by_entity if S.entity_of(next(
            r["source"] for r in LABELS if r["txn_id"] == x["txn_id"])) == ent]
        recs.append({"entity": ent, "results": res, "rows": sum(r["entity"] == ent
                                                                for r in LABELS),
                     "missing": [m for m in missing if next(r["entity"] for r in LABELS
                                                            if r["txn_id"] == m) == ent],
                     "made_up_items": {}, "tool_failures": 0, "transport_retries": 0,
                     "rate_limit_waits": [], "rate_limit_wait_seconds": 0,
                     "input_tokens": 1000, "output_tokens": 100, "wall_seconds": 10,
                     "wall_seconds_excluding_rate_limit_waits": 10,
                     "temperature_used": "0", "models_returned": ["m"]})
    return {"attempt": 1, "dir": "x", "model": "claude-opus-5-5", "records_data": recs}


def test_perfect_run_scores_perfectly():
    s = S.score_run(attempt([perfect(r) for r in LABELS]), LABELS)
    assert s["accuracy"] == 100.0 and s["demo_accuracy"] == 100.0
    assert (s["demo_n"], s["xero_wrong_n"], s["xero_correct_n"]) == (145, 14, 131)
    assert s["xero_wrong_fixed"] == 14 and s["xero_correct_broken"] == 0
    assert s["n_ai_review"] == 47 and s["n_not_ai_review"] == 249
    for e in S.ENTITIES:
        for k in ("G1", "1A", "1B"):
            assert s["bas"][e][k]["abs"] == 0.0
    assert s["flags"]["micro_scored"]["precision"] == 100.0
    assert s["flags"]["micro_scored"]["recall"] == 100.0
    assert s["cost_usd"] == pytest.approx(2000 / 1e6 * 4 + 200 / 1e6 * 20)


def test_abstained_and_missing_rows_take_label_values_in_bas():
    rows = [r for r in LABELS]
    cred = next(r for r in rows if r["final_code"] == "INPUT" and not r["flagset"])
    unc = [r for r in rows if r["uncertain"]]
    res = [perfect(r) for r in rows if r["txn_id"] != cred["txn_id"]]
    res = [dict(x, abstain=True, code=None) if x["txn_id"] in {u["txn_id"] for u in unc}
           else x for x in res]
    s = S.score_run(attempt(res, missing=[cred["txn_id"]]), LABELS)
    for e in S.ENTITIES:
        assert s["bas"][e]["1B"]["abs"] == 0.0
    assert s["uncertain_abstained"] == 6 and s["abstention_rate"] == 0.0
    assert s["accuracy"] == pytest.approx(100 * 295 / 296)  # the missing row counts as wrong


def test_wrong_codes_hit_accuracy_h1b_and_bas():
    xc = [r for r in LABELS if r["is_demo"] and not r["uncertain"]
          and r["xero_or_intended_code"] == r["final_code"] and r["final_code"] == "INPUT"
          and not r["flagset"]][:2]
    ids = {r["txn_id"] for r in xc}
    res = [perfect(r, code="BASEXCLUDED") if r["txn_id"] in ids else perfect(r) for r in LABELS]
    s = S.score_run(attempt(res), LABELS)
    assert s["xero_correct_broken"] == 2
    assert s["accuracy"] == pytest.approx(100 * 294 / 296)
    lost = sum(-float(r["amount"]) / 11 for r in xc)
    assert s["bas"]["Demo Company (AU)"]["1B"]["signed"] == pytest.approx(-lost, abs=0.011)


def test_consistency_and_best_model_ties():
    a = S.score_run(attempt([perfect(r) for r in LABELS]), LABELS)
    b = S.score_run(attempt([perfect(r, code="OUTPUT") if i == 0 else perfect(r)
                             for i, r in enumerate(LABELS)]), LABELS)
    assert S.consistency([a, a, a], LABELS) == 100.0
    assert S.consistency([a, a, b], LABELS) == pytest.approx(100 * 301 / 302)
    summ = {"claude-opus-5-5": S.model_summary([a, a, a], LABELS),
            "z-ai/glm-5.3-flash": S.model_summary([a, a, a], LABELS)}
    best, notes = S.pick_best(summ)
    assert best in summ and notes  # exact tie goes through the tie-break chain


def test_baseline_from_labels():
    base = [r for r in LABELS if r["is_demo"] and not r["uncertain"]]
    assert round(S.pct(sum(r["xero_or_intended_code"] == r["final_code"] for r in base),
                       len(base)), 1) == 90.3
