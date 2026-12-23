"""Demo viewer: replays saved test-set runs. It makes no model calls and never contacts Xero.

    .venv/bin/uvicorn app.demo:app --port 8000      # then open http://localhost:8000

It reads only:
  * logs/test_runs/<model>/<arm>/attempt<N>/  (saved run records, valid attempts only)
  * data/labels/to_label.csv                 (date, payee, description and amount of each row)
  * results/test_set/metrics.json            (the scorecard)
The BAS card shows the figures saved in each run record. The rows behind each figure are
recomputed here with the same rules as app/agent/bas.py, and the totals are checked against the
saved figures.
"""
from __future__ import annotations

import csv
import json
from decimal import ROUND_HALF_UP, Decimal
from functools import lru_cache
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse

from app.agent.schema import CREDIT_CODES, SALES_CODES

ROOT = Path(__file__).resolve().parent.parent
RUNS = ROOT / "logs" / "test_runs"
LABELS = ROOT / "data" / "labels" / "to_label.csv"
METRICS = ROOT / "results" / "test_set" / "metrics.json"
TAX_CODES = ROOT / "data" / "tax_codes.json"
PAGE = Path(__file__).resolve().parent / "static" / "demo.html"

MODELS = {  # display order: best model first (preregistered pick)
    "z-ai/glm-5.3-flash": "GLM-5.3-Flash",
    "claude-opus-5-5": "Claude Opus 5.5",
    "nvidia/nemotron-3-ultra-550b-a55b": "Nemotron 3 Ultra",
}
ENTITIES = {"fictional-floors": "Fictional Floors", "demo-company-au": "Demo Company (AU)"}
CENT = Decimal("0.01")

app = FastAPI(title="bas-ready-agent demo (replay only)", version="0.1.0")


def slug(model: str) -> str:
    return model.replace("/", "-").replace(".", "-")


def money(d: Decimal) -> str:
    return str(d.quantize(CENT, ROUND_HALF_UP))


@lru_cache
def ledger() -> dict[str, dict]:
    with LABELS.open(newline="") as f:
        return {r["txn_id"]: r for r in csv.DictReader(f)}


@lru_cache
def code_names() -> dict[str, str]:
    return {c["code"]: c["name"] for c in json.loads(TAX_CODES.read_text())["codes"]}


@lru_cache
def attempts(model: str) -> list[dict]:
    """Valid main-arm attempts for a model, in attempt order."""
    out = []
    base = RUNS / slug(model) / "main"
    for d in sorted(base.glob("attempt*"), key=lambda p: int(p.name.removeprefix("attempt"))):
        meta_path = d / "attempt.json"
        if not meta_path.exists():
            continue
        meta = json.loads(meta_path.read_text())
        if meta.get("status") != "valid":
            continue
        out.append({"attempt": meta["attempt"], "deviation": meta.get("deviation"),
                    "started_utc": meta.get("started_utc"), "dir": d})
    return out


def record(model: str, entity_slug: str, attempt: int) -> dict:
    for a in attempts(model):
        if a["attempt"] == attempt:
            files = list(a["dir"].glob(f"*_{entity_slug}.json"))
            if len(files) == 1:
                return json.loads(files[0].read_text())
    raise HTTPException(404, "no saved valid run for that model, business and attempt")


def bas_breakdown(results: list[dict]) -> dict:
    """Same rules as app/agent/bas.py, keeping each row's contribution."""
    g1, a1, b1 = [], [], []
    excluded = []
    tot = {"G1": Decimal(0), "1A": Decimal(0), "1B": Decimal(0)}
    for r in results:
        tid, flags = r["txn_id"], set(r.get("flags") or [])
        if "out_of_period" in flags:
            excluded.append({"txn_id": tid, "why": "Out of period"})
            continue
        if "possible_duplicate" in flags:
            excluded.append({"txn_id": tid, "why": "Possible duplicate (counted once)"})
            continue
        code = r.get("code")
        if r.get("abstain") or not code:
            excluded.append({"txn_id": tid, "why": "Check with your accountant (not coded)"})
            continue
        a = Decimal(str(r["amount"]))
        if code in SALES_CODES or (code == "INPUTTAXED" and a > 0):
            g1.append({"txn_id": tid, "value": money(a)})
            tot["G1"] += a
        if code == "OUTPUT":
            a1.append({"txn_id": tid, "value": money(a / 11)})
            tot["1A"] += a / 11
        if code in CREDIT_CODES:
            pct = Decimal(str(r["business_use_pct"])) if r.get("business_use_pct") not in (None, "") \
                else Decimal(100)
            gst = -a / 11 * pct / 100
            if "no_tax_invoice" in flags:
                excluded.append({"txn_id": tid, "why": f"GST of {money(gst)} held back: no tax invoice"})
            else:
                b1.append({"txn_id": tid, "value": money(gst),
                           "note": f"{pct:g}% business use" if pct != 100 else ""})
                tot["1B"] += gst
    return {"G1": g1, "1A": a1, "1B": b1, "excluded": excluded,
            "totals": {k: money(v) for k, v in tot.items()}}


@app.get("/")
def page() -> FileResponse:
    return FileResponse(PAGE)


@app.get("/api/options")
def options() -> dict:
    return {
        "entities": [{"id": k, "name": v} for k, v in ENTITIES.items()],
        "models": [{"id": m, "name": n,
                    "runs": [{"attempt": a["attempt"], "deviation": a["deviation"]}
                             for a in attempts(m)]} for m, n in MODELS.items()],
    }


@app.get("/api/run")
def run(model: str, entity: str, attempt: int | None = None) -> dict:
    if model not in MODELS or entity not in ENTITIES:
        raise HTTPException(400, "unknown model or business")
    avail = attempts(model)
    if not avail:
        raise HTTPException(404, "no saved runs for that model")
    if attempt is None:
        attempt = avail[0]["attempt"]
    rec = record(model, entity, attempt)
    led, names = ledger(), code_names()
    rows = []
    for r in rec["results"]:
        l = led.get(r["txn_id"], {})
        rows.append({
            "txn_id": r["txn_id"], "date": l.get("date"), "payee": l.get("payee"),
            "description": l.get("description"), "amount": r["amount"],
            "xero_code": l.get("xero_or_intended_code") if l.get("source") != "synthetic" else None,
            "code": r.get("code"), "code_name": names.get(r.get("code") or "", r.get("code")),
            "abstain": bool(r.get("abstain")), "confidence": r.get("confidence"),
            "business_use_pct": r.get("business_use_pct"), "flags": r.get("flags") or [],
            "reason": r.get("reason"),
        })
    rows.sort(key=lambda x: (x["date"] or "", x["txn_id"]))
    breakdown = bas_breakdown(rec["results"])
    saved = rec["bas"]
    for k in ("G1", "1A", "1B"):  # the replay must reproduce the saved figures exactly
        if breakdown["totals"][k] != saved[k]:
            raise HTTPException(500, f"recomputed {k} {breakdown['totals'][k]} != saved {saved[k]}")
    meta = next(a for a in avail if a["attempt"] == attempt)
    return {
        "model": model, "model_name": MODELS[model], "entity": ENTITIES[entity],
        "attempt": attempt, "deviation": meta["deviation"], "period": rec["period"],
        "started_utc": rec.get("started_utc"), "wall_seconds": rec.get("wall_seconds"),
        "tokens": {"input": rec.get("input_tokens"), "output": rec.get("output_tokens")},
        "bas": {"G1": saved["G1"], "1A": saved["1A"], "1B": saved["1B"],
                "held_back_gst": saved.get("held_back_gst")},
        "breakdown": breakdown, "rows": rows,
    }


@app.get("/api/scorecard")
def scorecard() -> dict:
    m = json.loads(METRICS.read_text())
    keys = ["valid_runs", "accuracy", "demo_accuracy", "xero_wrong_fixed", "xero_correct_broken",
            "accuracy_ai_review", "sum_abs_1B", "abstention_rate", "flag_micro_precision",
            "flag_micro_recall", "made_up_total", "consistency", "total_tokens", "cost_usd",
            "wall_seconds"]
    out = []
    for model, name in MODELS.items():
        s = m["summary"][model]
        row = {"model": model, "name": name}
        for k in keys:
            v = s.get(k)
            row[k] = v["mean"] if isinstance(v, dict) and "mean" in v else v
        out.append(row)
    return {"best_model": m["best_model"], "baseline_demo_accuracy": m["baseline_copy_xero_demo_accuracy"],
            "hypotheses": m["hypotheses"], "forced": {
                k: (m["forced_summary"][k]["mean"] if isinstance(m["forced_summary"].get(k), dict)
                    else m["forced_summary"].get(k)) for k in ("accuracy", "sum_abs_1B")},
            "models": out}
