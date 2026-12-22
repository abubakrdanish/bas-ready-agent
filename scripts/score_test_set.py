"""Score the preregistered test-set runs (PREREGISTRATION.md section 3-6, Amendments 1-3).

    .venv/bin/python scripts/score_test_set.py

Reads logs/test_runs/<model>/<arm>/attempt*/ (attempt.json + run records) and the labels in
data/labels/to_label.csv. Writes results/test_set/metrics.json and results/test_set/REPORT.md.
No model is called. Written and committed before the first test-set run.

Definitions follow the preregistration exactly; where it leaves a detail open, the choice is
noted in a comment marked "interpretation" and repeated in the report.
"""
from __future__ import annotations

import csv
import json
import sys
from collections import Counter
from decimal import Decimal
from pathlib import Path
from statistics import mean

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app.agent.bas import compute_bas  # noqa: E402  (the same deterministic BAS function)

ROOT = Path(__file__).resolve().parent.parent
LABELS = ROOT / "data" / "labels" / "to_label.csv"
RUNS = ROOT / "logs" / "test_runs"
OUT = ROOT / "results" / "test_set"

MODELS = ["claude-opus-5-5", "z-ai/glm-5.3-flash", "nvidia/nemotron-3-ultra-550b-a55b"]
ENTITY_OF_SOURCE = {"synthetic": "Fictional Floors"}  # every demo_* source -> Demo Company (AU)
ENTITIES = ["Fictional Floors", "Demo Company (AU)"]
CATEGORY = {"OUTPUT": "Taxable sale", "INPUT": "Taxable purchase",
            "CAPEXINPUT": "Capital purchase", "EXEMPTOUTPUT": "GST-free sale",
            "EXEMPTEXPORT": "GST-free sale", "EXEMPTEXPENSES": "GST-free purchase",
            "INPUTTAXED": "Input-taxed", "BASEXCLUDED": "BAS excluded"}
SCORED_FLAGS = ["possible_duplicate", "no_tax_invoice", "private_use", "wrong_code_in_xero"]
REPORTED_FLAGS = ["out_of_period", "no_abn_withholding"]
# Cost (section 3.6, A2.4). Anthropic list price on the run date, standard Messages API,
# from Anthropic's published price table: $4 / $20 per million input / output tokens.
# NVIDIA API catalog: no per-token list price for the trial account -> tokens, $0 charged.
PRICE_PER_MTOK = {"claude-opus-5-5": (4.0, 20.0)}
SOURCES = ["generator_rule", "xero_demo", "ai_review"]


def entity_of(source: str) -> str:
    return ENTITY_OF_SOURCE.get(source, "Demo Company (AU)")


def load_labels() -> list[dict]:
    with LABELS.open(newline="") as f:
        rows = list(csv.DictReader(f))
    for r in rows:
        r["flagset"] = {x for x in r["flags"].split(";") if x}
        r["entity"] = entity_of(r["source"])
        r["uncertain"] = "uncertain" in r["flagset"]
        r["is_demo"] = r["source"] != "synthetic"
    return rows


def label_bas_row(r: dict) -> dict:
    return {"txn_id": r["txn_id"], "amount": r["amount"], "code": r["final_code"],
            "business_use_pct": r["business_use_pct"] or None, "flags": sorted(r["flagset"]),
            "abstain": False}


def pct(n, d):
    return 100.0 * n / d if d else None


def load_attempts() -> dict:
    out = {}
    for m in MODELS:
        for arm in ("main", "forced"):
            base = RUNS / slug(m) / arm
            atts = []
            for d in sorted(base.glob("attempt*"), key=lambda p: int(p.name[7:])) \
                    if base.exists() else []:
                if not (d / "attempt.json").exists():
                    continue  # attempt still running
                v = json.loads((d / "attempt.json").read_text())
                v["dir"] = str(d.relative_to(ROOT))
                v["records_data"] = [json.loads((d / f).read_text()) for f in v["records"]]
                atts.append(v)
            if atts:
                out[(m, arm)] = atts
    return out


def slug(s: str) -> str:
    import re
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")


def score_run(att: dict, labels: list[dict]) -> dict:
    recs = att["records_data"]
    res = {}
    for rec in recs:
        for r in rec["results"]:
            res[r["txn_id"]] = r
    non_unc = [r for r in labels if not r["uncertain"]]

    def correct(r):  # 3.1: abstained or missing counts as wrong
        p = res.get(r["txn_id"])
        return bool(p) and not p["abstain"] and p["code"] == r["final_code"]

    def acc(rows):
        return pct(sum(correct(r) for r in rows), len(rows))

    s = {"attempt": att["attempt"], "dir": att["dir"]}
    s["accuracy"] = acc(non_unc)
    s["accuracy_by_source"] = {src: acc([r for r in non_unc if r["label_source"] == src])
                               for src in SOURCES}
    s["accuracy_ai_review"] = acc([r for r in non_unc if r["label_source"] == "ai_review"])
    s["accuracy_not_ai_review"] = acc([r for r in non_unc if r["label_source"] != "ai_review"])
    s["n_ai_review"] = sum(r["label_source"] == "ai_review" for r in non_unc)
    s["n_not_ai_review"] = sum(r["label_source"] != "ai_review" for r in non_unc)
    cats = sorted({CATEGORY[r["final_code"]] for r in non_unc})
    s["accuracy_by_category"] = {c: acc([r for r in non_unc if CATEGORY[r["final_code"]] == c])
                                 for c in cats}
    s["category_n"] = dict(Counter(CATEGORY[r["final_code"]] for r in non_unc))

    # H1b (A1.1), 145 non-uncertain demo rows
    demo = [r for r in non_unc if r["is_demo"]]
    xw = [r for r in demo if r["xero_or_intended_code"] != r["final_code"]]
    xc = [r for r in demo if r["xero_or_intended_code"] == r["final_code"]]
    s["demo_n"], s["xero_wrong_n"], s["xero_correct_n"] = len(demo), len(xw), len(xc)
    s["demo_accuracy"] = acc(demo)
    s["xero_wrong_fixed"] = sum(correct(r) for r in xw)

    def broken(r):  # (c): a different code counts; abstention does not.
        # interpretation: a missing row gives no code, so it is not counted as broken either.
        p = res.get(r["txn_id"])
        return bool(p) and not p["abstain"] and p["code"] != r["final_code"]
    s["xero_correct_broken"] = sum(broken(r) for r in xc)
    s["xero_correct_abstained"] = sum(bool(res.get(r["txn_id"])) and res[r["txn_id"]]["abstain"]
                                      for r in xc)

    # 3.2 BAS: abstained and missing rows take label values in the model BAS
    s["bas"] = {}
    for ent in ENTITIES:
        rows = [r for r in labels if r["entity"] == ent]
        lab = compute_bas([label_bas_row(r) for r in rows])
        mrows = []
        for r in rows:
            p = res.get(r["txn_id"])
            if p is None or p["abstain"]:
                mrows.append(label_bas_row(r))
            else:  # the input amount is used; echo errors are counted in 3.5
                mrows.append({"txn_id": r["txn_id"], "amount": r["amount"], "code": p["code"],
                              "business_use_pct": p.get("business_use_pct"),
                              "flags": p.get("flags") or [], "abstain": False})
        mod = compute_bas(mrows)
        e = {}
        for k, lv, mv in (("G1", lab.G1, mod.G1), ("1A", lab.A1, mod.A1), ("1B", lab.B1, mod.B1)):
            lv, mv = lv.quantize(Decimal("0.01")), mv.quantize(Decimal("0.01"))
            e[k] = {"label": float(lv), "model": float(mv), "signed": float(mv - lv),
                    "abs": float(abs(mv - lv)),
                    "relative": float(abs(mv - lv) / abs(lv)) if lv else None}
        s["bas"][ent] = e
    s["sum_abs_1B"] = sum(s["bas"][e]["1B"]["abs"] for e in ENTITIES)

    # 3.3 abstention
    unc = [r for r in labels if r["uncertain"]]
    s["uncertain_abstained"] = sum(bool(res.get(r["txn_id"])) and res[r["txn_id"]]["abstain"]
                                   for r in unc)
    s["uncertain_n"] = len(unc)

    def abst_rate(rows):
        return pct(sum(bool(res.get(r["txn_id"])) and res[r["txn_id"]]["abstain"]
                       for r in rows), len(rows))
    s["abstention_rate"] = abst_rate(non_unc)
    s["abstention_rate_by_source"] = {src: abst_rate([r for r in non_unc
                                                      if r["label_source"] == src])
                                      for src in SOURCES}

    # 3.4 flags over all 302 rows; a missing row has no flags
    def pr(flag_list, rows=labels):
        tp = fp = fn = 0
        for r in rows:
            pf = set((res.get(r["txn_id"]) or {}).get("flags") or [])
            for f in flag_list:
                tp += f in pf and f in r["flagset"]
                fp += f in pf and f not in r["flagset"]
                fn += f not in pf and f in r["flagset"]
        return {"tp": tp, "fp": fp, "fn": fn,
                "precision": pct(tp, tp + fp), "recall": pct(tp, tp + fn)}
    s["flags"] = {f: pr([f]) for f in SCORED_FLAGS + REPORTED_FLAGS}
    s["flags"]["micro_scored"] = pr(SCORED_FLAGS)
    s["flags_by_source"] = {src: pr(SCORED_FLAGS, [r for r in labels
                                                   if r["label_source"] == src])
                            for src in SOURCES}

    # 3.5 made-up items, 3.6 failures, cost, time
    mu = Counter()
    for rec in recs:
        mu.update(rec["made_up_items"])
    s["made_up_items"] = dict(mu)
    s["made_up_total"] = sum(mu.values())
    s["missing"] = sum(len(rec["missing"]) for rec in recs)
    s["tool_failures"] = sum(rec["tool_failures"] for rec in recs)
    s["transport_retries"] = max(rec["transport_retries"] for rec in recs)  # cumulative/provider
    s["rate_limit_waits"] = sum(len(rec["rate_limit_waits"]) for rec in recs)
    s["rate_limit_wait_seconds"] = sum(rec["rate_limit_wait_seconds"] for rec in recs)
    s["input_tokens"] = sum(rec["input_tokens"] for rec in recs)
    s["output_tokens"] = sum(rec["output_tokens"] for rec in recs)
    s["wall_seconds"] = sum(rec["wall_seconds"] for rec in recs)
    s["wall_seconds_ex_waits"] = sum(rec["wall_seconds_excluding_rate_limit_waits"]
                                     for rec in recs)
    s["per_entity"] = {rec["entity"]: {"rows": rec["rows"], "input_tokens": rec["input_tokens"],
                                       "output_tokens": rec["output_tokens"],
                                       "wall_seconds": rec["wall_seconds"]} for rec in recs}
    s["temperature_used"] = sorted({rec["temperature_used"] for rec in recs})
    s["models_returned"] = sorted({m for rec in recs for m in rec["models_returned"]})
    m = att["model"]
    if m in PRICE_PER_MTOK:
        pi, po = PRICE_PER_MTOK[m]
        s["cost_usd"] = s["input_tokens"] / 1e6 * pi + s["output_tokens"] / 1e6 * po
    else:
        s["cost_usd"] = None
    s["total_tokens"] = s["input_tokens"] + s["output_tokens"]
    s["_answers"] = {t: (("ABSTAIN",) if p["abstain"] else (p["code"],)) for t, p in res.items()}
    s["_confidence"] = {t: (p.get("confidence"), p["abstain"], p.get("code")) for t, p in
                        res.items()}
    return s


def summarise(runs: list[dict], key) -> dict | None:
    vals = [key(r) for r in runs]
    vals = [v for v in vals if v is not None]
    if not vals:
        return None
    return {"mean": mean(vals), "min": min(vals), "max": max(vals), "runs": vals}


def consistency(runs: list[dict], labels: list[dict]) -> float | None:
    """3.6: share of the 302 rows where all valid runs give the same code and abstain value."""
    if len(runs) < 2:
        return None
    same = 0
    for r in labels:
        answers = {run["_answers"].get(r["txn_id"], ("MISSING",)) for run in runs}
        same += len(answers) == 1
    return pct(same, len(labels))


METRIC_KEYS = {
    "accuracy": lambda r: r["accuracy"],
    "accuracy_ai_review": lambda r: r["accuracy_ai_review"],
    "accuracy_not_ai_review": lambda r: r["accuracy_not_ai_review"],
    "demo_accuracy": lambda r: r["demo_accuracy"],
    "xero_wrong_fixed": lambda r: r["xero_wrong_fixed"],
    "xero_correct_broken": lambda r: r["xero_correct_broken"],
    "abstention_rate": lambda r: r["abstention_rate"],
    "uncertain_abstained": lambda r: r["uncertain_abstained"],
    "sum_abs_1B": lambda r: r["sum_abs_1B"],
    "made_up_total": lambda r: r["made_up_total"],
    "missing": lambda r: r["missing"],
    "tool_failures": lambda r: r["tool_failures"],
    "transport_retries": lambda r: r["transport_retries"],
    "rate_limit_waits": lambda r: r["rate_limit_waits"],
    "input_tokens": lambda r: r["input_tokens"],
    "output_tokens": lambda r: r["output_tokens"],
    "total_tokens": lambda r: r["total_tokens"],
    "cost_usd": lambda r: r["cost_usd"],
    "wall_seconds": lambda r: r["wall_seconds"],
    "wall_seconds_ex_waits": lambda r: r["wall_seconds_ex_waits"],
    "flag_micro_precision": lambda r: r["flags"]["micro_scored"]["precision"],
    "flag_micro_recall": lambda r: r["flags"]["micro_scored"]["recall"],
}
for _f in SCORED_FLAGS + REPORTED_FLAGS:
    METRIC_KEYS[f"flag_{_f}_precision"] = (lambda f: lambda r: r["flags"][f]["precision"])(_f)
    METRIC_KEYS[f"flag_{_f}_recall"] = (lambda f: lambda r: r["flags"][f]["recall"])(_f)
for _s in SOURCES:
    METRIC_KEYS[f"accuracy_{_s}"] = (lambda s: lambda r: r["accuracy_by_source"][s])(_s)
    METRIC_KEYS[f"abstention_rate_{_s}"] = (lambda s: lambda r:
                                            r["abstention_rate_by_source"][s])(_s)
    METRIC_KEYS[f"flag_micro_precision_{_s}"] = (lambda s: lambda r:
                                                 r["flags_by_source"][s]["precision"])(_s)
    METRIC_KEYS[f"flag_micro_recall_{_s}"] = (lambda s: lambda r:
                                              r["flags_by_source"][s]["recall"])(_s)
for _e in ENTITIES:
    for _k in ("G1", "1A", "1B"):
        for _t in ("signed", "abs", "relative"):
            METRIC_KEYS[f"bas_{_e}_{_k}_{_t}"] = (lambda e, k, t: lambda r:
                                                  r["bas"][e][k][t])(_e, _k, _t)


def model_summary(runs: list[dict], labels) -> dict:
    out = {k: summarise(runs, f) for k, f in METRIC_KEYS.items()}
    cats = runs[0]["accuracy_by_category"].keys() if runs else []
    out["accuracy_by_category"] = {c: summarise(runs, lambda r, c=c: r["accuracy_by_category"][c])
                                   for c in cats}
    out["consistency"] = consistency(runs, labels)
    out["valid_runs"] = len(runs)
    return out


def pick_best(summ: dict) -> tuple[str | None, list[str]]:
    """Section 5/6 (A2.4): highest mean accuracy to one decimal; ties by lower summed abs 1B
    error, then higher consistency, then lower cost per run (total tokens if a model has no
    per-token price)."""
    cands = [m for m in MODELS if summ.get(m) and summ[m]["valid_runs"] > 0]
    if not cands:
        return None, ["no model has a valid run"]
    notes = []
    top = max(round(summ[m]["accuracy"]["mean"], 1) for m in cands)
    tied = [m for m in cands if round(summ[m]["accuracy"]["mean"], 1) == top]
    if len(tied) == 1:
        return tied[0], notes
    notes.append(f"accuracy tie at {top}% among {tied}")
    tb = min(summ[m]["sum_abs_1B"]["mean"] for m in tied)
    tied = [m for m in tied if summ[m]["sum_abs_1B"]["mean"] == tb]
    if len(tied) == 1:
        return tied[0], notes + ["broken by summed absolute 1B error"]
    tc = max((summ[m]["consistency"] or 0) for m in tied)
    tied = [m for m in tied if (summ[m]["consistency"] or 0) == tc]
    if len(tied) == 1:
        return tied[0], notes + ["broken by consistency"]
    any_unpriced = any(summ[m]["cost_usd"] is None for m in tied)
    key = (lambda m: summ[m]["total_tokens"]["mean"]) if any_unpriced else \
        (lambda m: summ[m]["cost_usd"]["mean"])
    return min(tied, key=key), notes + ["broken by " + ("total tokens" if any_unpriced
                                                       else "cost")]


def verdicts(summ: dict, best: str | None, forced: dict | None, all_main: dict) -> dict:
    v = {}
    if best is None:
        return {"note": "no best model"}
    b = summ[best]
    a = b["accuracy"]["mean"]
    v["H1"] = {"supported": a >= 90.0, "value": a, "threshold": ">= 90.0%"}
    da, xf, xb = b["demo_accuracy"]["mean"], b["xero_wrong_fixed"]["mean"], \
        b["xero_correct_broken"]["mean"]
    v["H1b"] = {"supported": da >= 93.3 and xf >= 7.0 and xb <= 3.0,
                "a_demo_accuracy": da, "a_threshold": ">= 93.3%",
                "b_xero_wrong_fixed_mean": xf, "b_threshold": ">= 7.0 of 14",
                "c_xero_correct_broken_mean": xb, "c_threshold": "<= 3.0 of 131"}
    ai, rest = b["accuracy_ai_review"]["mean"], b["accuracy_not_ai_review"]["mean"]
    v["H2"] = {"supported": ai <= rest - 15.0, "ai_review": ai, "rest": rest,
               "gap_points": rest - ai, "threshold": "gap >= 15.0 points"}
    rel = {e: b[f"bas_{e}_1B_relative"]["mean"] if b[f"bas_{e}_1B_relative"] else None
           for e in ENTITIES}
    v["H3"] = {"supported": all(x is not None and x < 0.05 for x in rel.values()),
               "relative_1B_error_mean": rel, "threshold": "< 5.0% for each entity"}
    if forced and forced["valid_runs"] > 0:
        ab, fo = b["sum_abs_1B"]["mean"], forced["sum_abs_1B"]["mean"]
        ar = b["abstention_rate"]["mean"]
        v["H4"] = {"supported": ab < fo and ar <= 10.0, "abstain_arm_sum_abs_1B": ab,
                   "forced_arm_sum_abs_1B": fo, "abstention_rate_non_uncertain": ar,
                   "threshold": "abstain-arm summed |1B error| < forced arm, and abstention "
                                "rate <= 10%"}
    else:
        v["H4"] = {"supported": None, "note": "no valid forced-answer run"}
    total = sum(r["made_up_total"] for runs in all_main.values() for r in runs)
    v["H5"] = {"supported": total == 0, "made_up_items_all_valid_main_runs": total,
               "threshold": "0 across all valid main runs of all models"}
    return v


def fmt(x, d=1, suffix=""):
    if x is None:
        return "n/a"
    if isinstance(x, dict):
        if x is None:
            return "n/a"
        return f"{x['mean']:.{d}f}{suffix} ({x['min']:.{d}f}–{x['max']:.{d}f})"
    return f"{x:.{d}f}{suffix}"


def main() -> int:
    labels = load_labels()
    atts = load_attempts()
    base = [r for r in labels if r["is_demo"] and not r["uncertain"]]
    baseline = pct(sum(r["xero_or_intended_code"] == r["final_code"] for r in base), len(base))

    attempts_report = [{k: a.get(k) for k in ("model", "arm", "attempt", "status",
                                               "failure_reasons", "wall_seconds",
                                               "missing_rows", "dir", "deviation")}
                       for lst in atts.values() for a in lst]

    def analyse(include_deviations: bool):
        scored = {}
        for (m, arm), lst in atts.items():
            for a in lst:
                if a.get("deviation") and not include_deviations:
                    continue
                if a["status"] == "valid" and len(scored.get((m, arm), [])) < 3:
                    scored.setdefault((m, arm), []).append(score_run(a, labels))
        main_runs = {m: scored.get((m, "main"), []) for m in MODELS}
        summ = {m: model_summary(runs, labels) for m, runs in main_runs.items() if runs}
        best, notes = pick_best(summ)
        forced_runs = scored.get((best, "forced"), []) if best else []
        forced = model_summary(forced_runs, labels) if forced_runs else None
        return scored, summ, best, notes, forced, verdicts(summ, best, forced, main_runs)

    scored, summ, best, best_notes, forced, v = analyse(False)
    has_dev = any(a.get("deviation") for lst in atts.values() for a in lst)
    dev = analyse(True) if has_dev else None

    def strip(runs):
        return [{k: val for k, val in r.items() if not k.startswith("_")} for r in runs]
    metrics = {"baseline_copy_xero_demo_accuracy": baseline, "best_model": best,
               "best_model_notes": best_notes, "summary": summ, "forced_summary": forced,
               "hypotheses": v, "attempts": attempts_report,
               "runs": {f"{m}|{arm}": strip(r) for (m, arm), r in scored.items()}}
    if dev:
        d_scored, d_summ, d_best, d_notes, d_forced, d_v = dev
        metrics["with_deviations"] = {
            "note": "includes attempts run under logs/deviations.md (D1)",
            "best_model": d_best, "best_model_notes": d_notes, "summary": d_summ,
            "forced_summary": d_forced, "hypotheses": d_v,
            "runs": {f"{m}|{arm}": strip(r) for (m, arm), r in d_scored.items()}}
    other_forced = {m: model_summary(r, labels) for (m, arm), r in scored.items()
                    if arm == "forced" and m != best}
    metrics["exploratory_forced_other_models"] = other_forced
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "metrics.json").write_text(json.dumps(metrics, indent=2, default=str))
    (OUT / "REPORT.md").write_text(report(metrics, summ, scored, labels))
    print(json.dumps({"with_deviations": {"best": metrics["with_deviations"]["best_model"],
                      "hypotheses": {k: x.get("supported") for k, x in
                                     metrics["with_deviations"]["hypotheses"].items()
                                     if isinstance(x, dict)}}} if dev else {}, indent=1))
    print(json.dumps({"best": best, "hypotheses": {k: x.get("supported") for k, x in v.items()
                                                   if isinstance(x, dict)}}, indent=1))
    return 0


def report(mx, summ, scored, labels) -> str:
    L = []
    w = L.append
    w("# Test-set results (preregistered evaluation)\n")
    w("Generated by `scripts/score_test_set.py` from the run records in `logs/test_runs/`. "
      "Definitions: PREREGISTRATION.md sections 3–6 and Amendments 1–3. Labels are not verified "
      "by a registered BAS agent; not tax advice.\n")
    w("## Preregistered results\n")
    w("Mean over valid runs, (min–max) in brackets.\n")
    hdr = "| Metric | " + " | ".join(f"`{m}`" for m in MODELS if m in summ) + " |"
    w(hdr)
    w("|---" * (1 + len(summ)) + "|")
    rows = [
        ("Valid runs", lambda s: str(s["valid_runs"])),
        ("Code accuracy, 296 non-uncertain rows (%)", lambda s: fmt(s["accuracy"])),
        ("— generator_rule (%)", lambda s: fmt(s["accuracy_generator_rule"])),
        ("— xero_demo (%)", lambda s: fmt(s["accuracy_xero_demo"])),
        ("— ai_review, 47 rows (%)", lambda s: fmt(s["accuracy_ai_review"])),
        ("— not ai_review, 249 rows (%)", lambda s: fmt(s["accuracy_not_ai_review"])),
        ("Demo accuracy, 145 rows (%) [baseline 90.3]", lambda s: fmt(s["demo_accuracy"])),
        ("Xero-wrong rows fixed (of 14)", lambda s: fmt(s["xero_wrong_fixed"])),
        ("Xero-correct rows broken (of 131)", lambda s: fmt(s["xero_correct_broken"])),
    ]
    for e in ENTITIES:
        for k in ("G1", "1A", "1B"):
            rows.append((f"{e} {k} signed error ($)", lambda s, e=e, k=k:
                         fmt(s[f"bas_{e}_{k}_signed"], 2)))
            rows.append((f"{e} {k} relative error (%)", lambda s, e=e, k=k:
                         fmt(None if not s[f"bas_{e}_{k}_relative"] else
                             {kk: (vv * 100 if not isinstance(vv, list) else vv)
                              for kk, vv in s[f"bas_{e}_{k}_relative"].items()}, 2)))
    rows += [
        ("Summed absolute 1B error, both entities ($)", lambda s: fmt(s["sum_abs_1B"], 2)),
        ("Uncertain rows abstained (of 6)", lambda s: fmt(s["uncertain_abstained"])),
        ("Abstention rate, 296 rows (%)", lambda s: fmt(s["abstention_rate"])),
    ]
    for src in SOURCES:
        rows.append((f"— abstention, {src} (%)", lambda s, src=src:
                     fmt(s[f"abstention_rate_{src}"])))
    for f in SCORED_FLAGS + ["micro"] + REPORTED_FLAGS:
        key = "flag_micro" if f == "micro" else f"flag_{f}"
        lab = "Flags micro-average (4 scored)" if f == "micro" else f"Flag {f}"
        rows.append((f"{lab} precision (%)", lambda s, key=key: fmt(s[f"{key}_precision"])))
        rows.append((f"{lab} recall (%)", lambda s, key=key: fmt(s[f"{key}_recall"])))
    for src in SOURCES:
        rows.append((f"— flags micro P/R, {src} (%)", lambda s, src=src:
                     f"{fmt(s[f'flag_micro_precision_{src}'])} / "
                     f"{fmt(s[f'flag_micro_recall_{src}'])}"))
    rows += [
        ("Made-up items (total per run)", lambda s: fmt(s["made_up_total"])),
        ("Missing rows", lambda s: fmt(s["missing"])),
        ("Tool-call failures", lambda s: fmt(s["tool_failures"])),
        ("Transport retries", lambda s: fmt(s["transport_retries"])),
        ("Rate-limit waits", lambda s: fmt(s["rate_limit_waits"])),
        ("Consistency across runs (%)", lambda s: fmt(s["consistency"])),
        ("Input tokens per run", lambda s: fmt(s["input_tokens"], 0)),
        ("Output tokens per run", lambda s: fmt(s["output_tokens"], 0)),
        ("Cost per run (USD)", lambda s: fmt(s["cost_usd"], 2) if s["cost_usd"]
         else "no list price (NVIDIA trial): tokens only, $0 charged"),
        ("Wall time per run (s)", lambda s: fmt(s["wall_seconds"], 0)),
        ("Wall time minus rate-limit waits (s)", lambda s: fmt(s["wall_seconds_ex_waits"], 0)),
    ]
    for name, f in rows:
        w(f"| {name} | " + " | ".join(f(summ[m]) for m in MODELS if m in summ) + " |")
    w("")
    w("### Accuracy per GST category (non-uncertain rows, %)\n")
    w(hdr)
    w("|---" * (1 + len(summ)) + "|")
    any_m = next(iter(summ.values()))
    n = scored[(next(m for m in MODELS if m in summ), "main")][0]["category_n"]
    for c in any_m["accuracy_by_category"]:
        w(f"| {c} (n={n[c]}) | " + " | ".join(fmt(summ[m]["accuracy_by_category"][c])
                                              for m in MODELS if m in summ) + " |")
    w("")
    w(f"### Best model\n\n`{mx['best_model']}` (highest mean code accuracy on the 296 "
      f"non-uncertain rows{'; ' + '; '.join(mx['best_model_notes']) if mx['best_model_notes'] else ''}).\n")
    if mx["forced_summary"]:
        fs = mx["forced_summary"]
        w("### Forced-answer arm (H4), best model\n")
        w(f"- Valid runs: {fs['valid_runs']}")
        w(f"- Code accuracy: {fmt(fs['accuracy'])}%")
        w(f"- Summed absolute 1B error: ${fmt(fs['sum_abs_1B'], 2)}")
        for e in ENTITIES:
            w(f"- {e} 1B signed error: ${fmt(fs[f'bas_{e}_1B_signed'], 2)}")
        w(f"- Made-up items: {fmt(fs['made_up_total'])}; tool failures "
          f"{fmt(fs['tool_failures'])}; tokens {fmt(fs['total_tokens'], 0)}; "
          f"wall time {fmt(fs['wall_seconds'], 0)} s\n")
    w("### Hypotheses\n")
    w("| | Verdict | Numbers |\n|---|---|---|")
    for h, x in mx["hypotheses"].items():
        if not isinstance(x, dict):
            continue
        verdict = {True: "**Supported**", False: "**Not supported**",
                   None: "Not testable"}[x.get("supported")]
        nums = "; ".join(f"{k} = {fmt(val, 2) if isinstance(val, float) else val}"
                         for k, val in x.items() if k != "supported")
        w(f"| {h} | {verdict} | {nums} |")
    w("")
    w("### All attempts (including failed and replacement runs)\n")
    w("| Model | Arm | Attempt | Status | Wall s | Missing | Reason | Deviation |\n"
      "|---|---|---|---|---|---|---|---|")
    for a in mx["attempts"]:
        w(f"| `{a['model']}` | {a['arm']} | {a['attempt']} | {a['status']} | {a['wall_seconds']} "
          f"| {a['missing_rows']} | {'; '.join(a['failure_reasons']) or '-'} "
          f"| {a.get('deviation') or '-'} |")
    w("")
    w("### Interpretation notes\n")
    w("- H1b (c): a missing row gives no code, so, like an abstention, it is not counted as "
      "breaking a correct Xero code. It still counts as wrong in (a).")
    w("- H3 and H4 use the mean over valid runs of the per-run figure (relative 1B error per "
      "entity; summed absolute 1B error over both entities).")
    w("- H5 counts made-up items in the valid main runs of all models (the preregistered 9 "
      "runs); made-up items in failed attempts or the forced arm are reported separately.")
    w("- Transport retries are cumulative per run (one provider object per entity quarter; the "
      "larger of the two is shown).")
    w("- Cost: Claude at $4 / $20 per million input / output tokens (Anthropic list price, run "
      "date). NVIDIA-hosted models: no per-token list price on the trial account (A2.4).\n")
    w("### Confidence (Amendment 1, A1.2: descriptive)\n")
    w("Accuracy by stated confidence band, non-uncertain rows, all valid main runs pooled.\n")
    w("| Model | Band | Rows | Correct (%) |\n|---|---|---|---|")
    lab = {r["txn_id"]: r for r in labels}
    for m in MODELS:
        runs = scored.get((m, "main"), [])
        bands = {}
        for run in runs:
            for t, (c, ab, code) in run["_confidence"].items():
                if lab[t]["uncertain"] or ab or c is None:
                    continue
                b = "<0.5" if c < 0.5 else "0.5–0.7" if c < 0.7 else "0.7–0.9" if c < 0.9 \
                    else "≥0.9"
                bands.setdefault(b, []).append(code == lab[t]["final_code"])
        for b in ("<0.5", "0.5–0.7", "0.7–0.9", "≥0.9"):
            if b in bands:
                w(f"| `{m}` | {b} | {len(bands[b])} | {fmt(pct(sum(bands[b]), len(bands[b])))} |")
    w("")
    if mx.get("with_deviations"):
        d = mx["with_deviations"]
        w("## Deviation D1: Claude with the extra billing-failure replacement run\n")
        w("See `logs/deviations.md`. Same metrics with the D1 attempt included. The "
          "preregistered results above are the results of record.\n")
        w("| Metric | " + " | ".join(f"`{m}`" for m in MODELS if m in d["summary"]) + " |")
        w("|---" * (1 + len(d["summary"])) + "|")
        for name, f in rows:
            try:
                w(f"| {name} | " + " | ".join(f(d["summary"][m]) for m in MODELS
                                              if m in d["summary"]) + " |")
            except (KeyError, TypeError):
                pass
        w(f"\nBest model with D1: `{d['best_model']}`"
          f"{' (' + '; '.join(d['best_model_notes']) + ')' if d['best_model_notes'] else ''}.\n")
        w("| | Verdict with D1 | Numbers |\n|---|---|---|")
        for h, x in d["hypotheses"].items():
            if not isinstance(x, dict):
                continue
            verdict = {True: "Supported", False: "Not supported",
                       None: "Not testable"}[x.get("supported")]
            nums = "; ".join(f"{k} = {fmt(val, 2) if isinstance(val, float) else val}"
                             for k, val in x.items() if k != "supported")
            w(f"| {h} | {verdict} | {nums} |")
        w("")
    w("## Exploratory (not preregistered)\n")
    w("Nothing in this section was specified before the runs. It is descriptive only.\n")
    for m, fs in mx.get("exploratory_forced_other_models", {}).items():
        w(f"**Forced-answer runs of `{m}` (not the best model, so not used for H4):** "
          f"{fs['valid_runs']} valid; accuracy {fmt(fs['accuracy'])}%; summed |1B error| "
          f"${fmt(fs['sum_abs_1B'], 2)}; made-up items {fmt(fs['made_up_total'])}.\n")
    for m in MODELS:
        runs = scored.get((m, "main"), [])
        if not runs:
            continue
        wrong = Counter()
        for run in runs:
            for r in labels:
                if r["uncertain"]:
                    continue
                a = run["_answers"].get(r["txn_id"], ("MISSING",))[0]
                if a != r["final_code"]:
                    wrong[(r["txn_id"], r["final_code"], a, r["label_source"])] += 1
        w(f"**`{m}`: rows wrong in every valid run** (txn, label, model answer, label source)\n")
        allw = [k for k, c in wrong.items() if c == len(runs)]
        for k in sorted(allw):
            w(f"- {k[0]}: {k[1]} → {k[2]} ({k[3]})")
        if not allw:
            w("- none")
        w("")
    return "\n".join(L) + "\n"


if __name__ == "__main__":
    raise SystemExit(main())
