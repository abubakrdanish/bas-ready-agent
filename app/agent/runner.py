"""The agent loop: one quarter, one model, rows in file order, in batches.

Per batch: a fresh conversation (system prompt + the batch's rows as JSON). The model may call
find_possible_duplicates (read-only, searches the whole quarter) and must finish with
submit_results. Rejected submissions and unknown tools are returned to the model as errors, at
most MAX_TOOL_RETRIES times per batch (PREREGISTRATION section 6); after that the rows that
passed validation are kept and the rest are recorded as missing. Every submission and problem is
kept in the run record, so made-up items stay countable after a retry fixes them.
"""
from __future__ import annotations

import json
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from app.agent.bas import compute_bas
from app.agent.providers import Provider, RunDeadlineExceeded
from app.agent.quarter import Quarter
from app.agent.schema import ROOT, tax_codes
from app.agent.tools import (MADE_UP_TYPES, find_possible_duplicates, problems_message,
                             tool_definitions, validate_submission)

PROMPTS = Path(__file__).resolve().parent / "prompts"
RULEBOOK = ROOT / "docs" / "gst-rules.md"
BATCH_SIZE = 20
MAX_TOOL_RETRIES = 2
MAX_NUDGES = 2
MAX_TURNS = 30
RUN_LIMIT_S = 4 * 3600  # PREREGISTRATION section 6: a run over 4 hours of wall-clock time fails


def render_system_prompt(q: Quarter, allow_abstain: bool) -> str:
    tmpl = (PROMPTS / ("system.md" if allow_abstain else "system_forced.md")).read_text()
    codes = "\n".join(f"- {c['code']}: {c['name']} ({c['rate_percent']:g}%, {c['status']})"
                      for c in tax_codes())
    return (tmpl.replace("<<ENTITY>>", q.entity)
            .replace("<<PERIOD_START>>", q.start.isoformat())
            .replace("<<PERIOD_END>>", q.end.isoformat())
            .replace("<<TAX_CODES>>", codes)
            .replace("<<RULEBOOK>>", RULEBOOK.read_text().strip()))


def _batch_message(batch: list[dict]) -> str:
    rows = [{k: v for k, v in r.items() if k != "entity" and v != ""} for r in batch]
    return (f"Rows in this batch ({len(rows)}):\n" + json.dumps(rows, indent=1)
            + "\n\nReturn every row with submit_results.")


def run_batch(provider: Provider, system: str, tools: list[dict], quarter_rows: list[dict],
              batch: list[dict], allow_abstain: bool) -> dict:
    log = {"txn_ids": [r["txn_id"] for r in batch], "turns": 0, "submissions": [],
           "problems": [], "tool_failures": 0, "nudges": 0, "dup_lookups": 0,
           "input_tokens": 0, "output_tokens": 0, "models_returned": [], "ended": ""}
    messages: list[dict] = [{"role": "user", "text": _batch_message(batch)}]
    accepted: dict[str, dict] = {}
    while True:
        if log["turns"] >= MAX_TURNS:
            log["ended"] = "max_turns"
            break
        resp = provider.complete(system, messages, tools)
        log["turns"] += 1
        log["input_tokens"] += resp.input_tokens
        log["output_tokens"] += resp.output_tokens
        if resp.model_returned and resp.model_returned not in log["models_returned"]:
            log["models_returned"].append(resp.model_returned)
        messages.append({"role": "assistant", "tool_calls": resp.tool_calls, "text": resp.text,
                         "raw": resp.raw})
        if not resp.tool_calls:
            if log["nudges"] >= MAX_NUDGES:
                log["ended"] = "no_submission"
                break
            log["nudges"] += 1
            messages.append({"role": "user",
                             "text": "Call submit_results with every row of the batch."})
            continue
        results, done, give_up = [], False, False
        for call in resp.tool_calls:
            if call.name == "find_possible_duplicates":
                log["dup_lookups"] += 1
                out = find_possible_duplicates(quarter_rows, str(call.input.get("txn_id", "")))
                err = "error" in out
                if err:
                    log["tool_failures"] += 1
                    log["problems"].append({"type": "bad_tool_args", "txn_id":
                                            call.input.get("txn_id"), "detail": out["error"]})
                results.append({"id": call.id, "content": json.dumps(out), "is_error": err})
            elif call.name == "submit_results":
                ok, problems = validate_submission(call.input, batch, allow_abstain)
                log["submissions"].append({"input": call.input, "problems": problems})
                accepted.update(ok)
                if problems:
                    log["tool_failures"] += 1
                    log["problems"] += problems
                    results.append({"id": call.id, "content": problems_message(problems),
                                    "is_error": True})
                else:
                    results.append({"id": call.id, "content": "All rows accepted.",
                                    "is_error": False})
                    done = True
            else:
                log["tool_failures"] += 1
                log["problems"].append({"type": "unknown_tool", "txn_id": None,
                                        "detail": call.name})
                results.append({"id": call.id, "content": f"Unknown tool {call.name!r}.",
                                "is_error": True})
        if done and all(r["txn_id"] in accepted for r in batch):
            log["ended"] = "submitted"
            break
        if log["tool_failures"] > MAX_TOOL_RETRIES:
            log["ended"] = "tool_retries_exhausted"
            break
        messages.append({"role": "tool", "results": results})
    log["accepted"] = accepted
    return log


def run_quarter(q: Quarter, provider: Provider, *, allow_abstain: bool = True,
                batch_size: int = BATCH_SIZE, run_started_epoch: float | None = None) -> dict:
    """run_started_epoch: when the whole run began (a full test-set run covers two entity
    quarters); the 4-hour limit counts from it. Defaults to now."""
    system = render_system_prompt(q, allow_abstain)
    tools = tool_definitions(allow_abstain)
    rows = list(q.rows)
    started = datetime.now(timezone.utc)
    run_start = run_started_epoch if run_started_epoch is not None else time.time()
    provider.deadline = run_start + RUN_LIMIT_S
    waits_before = len(provider.rate_limit_waits)
    t0 = time.monotonic()
    batches, failed = [], None
    for i in range(0, len(rows), batch_size):
        try:
            batches.append(run_batch(provider, system, tools, rows, rows[i:i + batch_size],
                                     allow_abstain))
        except RunDeadlineExceeded as e:
            failed = f"exceeded 4-hour limit: {e}"
            break
        if time.time() > provider.deadline:
            failed = "exceeded 4-hour limit"
            break
    seconds = time.monotonic() - t0
    waits = provider.rate_limit_waits[waits_before:]

    results = {}
    for b in batches:
        results.update(b.pop("accepted"))
    missing = [r["txn_id"] for r in rows if r["txn_id"] not in results]
    problems = [p for b in batches for p in b["problems"]]
    ordered = [results[r["txn_id"]] for r in rows if r["txn_id"] in results]
    bas = compute_bas(ordered)
    bas.needs_review += missing  # rows the model never returned are left out and listed
    return {
        "entity": q.entity, "period": [q.start.isoformat(), q.end.isoformat()],
        "source_file": q.source_file, "rows": len(rows),
        "provider": provider.name, "model_requested": provider.model,
        "models_returned": sorted({m for b in batches for m in b["models_returned"]}),
        "temperature_used": provider.temperature_used, "settings": provider.settings,
        "allow_abstain": allow_abstain, "batch_size": batch_size,
        "started_utc": started.isoformat(timespec="seconds"), "wall_seconds": round(seconds, 2),
        "input_tokens": sum(b["input_tokens"] for b in batches),
        "output_tokens": sum(b["output_tokens"] for b in batches),
        "transport_retries": provider.transport_retries,
        "rate_limit_waits": waits,
        "rate_limit_wait_seconds": round(sum(w["seconds"] for w in waits), 2),
        "wall_seconds_excluding_rate_limit_waits": round(
            seconds - sum(w["seconds"] for w in waits), 2),
        "failed": failed,
        "tool_failures": sum(b["tool_failures"] for b in batches),
        "made_up_items": dict(Counter(p["type"] for p in problems if p["type"] in MADE_UP_TYPES)),
        "missing": missing,
        "abstained": [r["txn_id"] for r in ordered if r["abstain"]],
        "results": ordered,
        "bas": bas.as_dict(),
        "batches": batches,
    }
