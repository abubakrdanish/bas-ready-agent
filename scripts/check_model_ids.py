"""Confirm each preregistered model ID resolves, with one trivial call per model. No test-set rows.

    .venv/bin/python scripts/check_model_ids.py

Per model: GET the model's metadata, then one tiny generation ("Reply with OK", temperature 0).
If the API rejects temperature 0, the generation is repeated without it and that is reported
(PREREGISTRATION section 2). Keys come from .env or the environment and are never printed.
Writes logs/model_id_check.json.
"""
from __future__ import annotations

import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path

import httpx
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "logs" / "model_id_check.json"
PROMPT = "Reply with OK."
# PREREGISTRATION Amendment 3 (Kimi K3.1 Pro replaced by GLM-5.3-Flash)
MODELS = [("anthropic", "claude-opus-5-5", "ANTHROPIC_API_KEY"),
          ("nvidia", "z-ai/glm-5.3-flash", "NVIDIA_API_KEY"),
          ("nvidia", "nvidia/nemotron-3-ultra-550b-a55b", "NVIDIA_API_KEY")]
# Tool-call probe: one trivial tool, unrelated to the task and the test set.
ECHO = {"name": "echo", "description": "Echo a short text back.",
        "input_schema": {"type": "object", "properties": {"text": {"type": "string"}},
                         "required": ["text"]}}
TOOL_PROMPT = "Call the echo tool with text OK. Do not answer in plain text."
NVIDIA = "https://integrate.api.nvidia.com/v1"


def anthropic(model: str, key: str, temp: bool) -> tuple[httpx.Response, httpx.Response]:
    h = {"x-api-key": key, "anthropic-version": "2023-06-01"}
    meta = httpx.get(f"https://api.anthropic.com/v1/models/{model}", headers=h, timeout=60)
    body = {"model": model, "max_tokens": 16, "messages": [{"role": "user", "content": PROMPT}]}
    if temp:
        body["temperature"] = 0
    return meta, httpx.post("https://api.anthropic.com/v1/messages", headers=h, json=body,
                            timeout=120)


def openai(model: str, key: str, temp: bool) -> tuple[httpx.Response, httpx.Response]:
    h = {"Authorization": f"Bearer {key}"}
    meta = httpx.get(f"https://api.openai.com/v1/models/{model}", headers=h, timeout=60)
    body = {"model": model, "input": PROMPT, "max_output_tokens": 64}
    if temp:
        body["temperature"] = 0
    return meta, httpx.post("https://api.openai.com/v1/responses", headers=h, json=body,
                            timeout=120)


def google(model: str, key: str, temp: bool) -> tuple[httpx.Response, httpx.Response]:
    h = {"x-goog-api-key": key}
    base = f"https://generativelanguage.googleapis.com/v1beta/models/{model}"
    meta = httpx.get(base, headers=h, timeout=60)
    body = {"contents": [{"parts": [{"text": PROMPT}]}],
            "generationConfig": {"maxOutputTokens": 64, **({"temperature": 0} if temp else {})}}
    return meta, httpx.post(f"{base}:generateContent", headers=h, json=body, timeout=120)


class _Meta:
    """Stand-in metadata response: NVIDIA's catalog is checked through the model list."""

    def __init__(self, status_code: int):
        self.status_code = status_code


def nvidia(model: str, key: str, temp: bool):
    h = {"Authorization": f"Bearer {key}"}
    lst = httpx.get(f"{NVIDIA}/models", headers=h, timeout=60)
    listed = lst.status_code == 200 and model in {m["id"] for m in lst.json().get("data", [])}
    body = {"model": model, "max_tokens": 1024, "stream": False,
            "messages": [{"role": "user", "content": PROMPT}]}
    if temp:
        body["temperature"] = 0
    return _Meta(200 if listed else 404), httpx.post(f"{NVIDIA}/chat/completions", headers=h,
                                                     json=body, timeout=300)


CALL = {"anthropic": anthropic, "openai": openai, "google": google, "nvidia": nvidia}


def tool_probe(provider: str, model: str, key: str, temp: bool) -> dict:
    """One call offering the echo tool; passes if the model calls it with {"text": "OK"}."""
    if provider == "anthropic":
        body = {"model": model, "max_tokens": 256, "tools": [ECHO],
                "messages": [{"role": "user", "content": TOOL_PROMPT}]}
        if temp:
            body["temperature"] = 0
        r = httpx.post("https://api.anthropic.com/v1/messages", json=body, timeout=120,
                       headers={"x-api-key": key, "anthropic-version": "2023-06-01"})
        if r.status_code != 200:
            return {"http": r.status_code, "passed": False, "error": r.text[:300]}
        calls = [(b["name"], b.get("input")) for b in r.json().get("content", [])
                 if b.get("type") == "tool_use"]
    elif provider == "nvidia":
        body = {"model": model, "max_tokens": 1024, "stream": False,
                "messages": [{"role": "user", "content": TOOL_PROMPT}],
                "tools": [{"type": "function", "function": {
                    "name": ECHO["name"], "description": ECHO["description"],
                    "parameters": ECHO["input_schema"]}}]}
        if temp:
            body["temperature"] = 0
        r = httpx.post(f"{NVIDIA}/chat/completions", json=body, timeout=300,
                       headers={"Authorization": f"Bearer {key}"})
        if r.status_code != 200:
            return {"http": r.status_code, "passed": False, "error": r.text[:300]}
        msg = (r.json().get("choices") or [{}])[0].get("message") or {}
        calls = []
        for tc in msg.get("tool_calls") or []:
            fn = tc.get("function") or {}
            a = fn.get("arguments")
            try:
                a = a if isinstance(a, dict) else json.loads(a or "{}")
            except json.JSONDecodeError:
                pass
            calls.append((fn.get("name"), a))
    else:
        return {"passed": None, "error": "no tool probe for this provider"}
    ok = any(n == "echo" and isinstance(a, dict) and str(a.get("text", "")).strip() == "OK"
             for n, a in calls)
    return {"http": 200, "passed": ok, "tool_calls": calls, "usage": usage(r.json())}


def usage(d: dict) -> dict:
    """Token counts of the trivial call, for costing against the provider's current price list."""
    if "usageMetadata" in d:
        u = d["usageMetadata"]
        return {"input_tokens": u.get("promptTokenCount", 0),
                "output_tokens": u.get("candidatesTokenCount", 0) + u.get("thoughtsTokenCount", 0)}
    u = d.get("usage") or {}
    return {"input_tokens": u.get("input_tokens", u.get("prompt_tokens", 0)),
            "output_tokens": u.get("output_tokens", u.get("completion_tokens", 0))}


def returned_model(provider: str, d: dict) -> str:
    return d.get("model") or d.get("modelVersion") or d.get("id") or ""


def main() -> int:
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", help="check one model ID; writes logs/model_id_check_<id>.json")
    only = ap.parse_args().only
    models = [m for m in MODELS if not only or m[1] == only]
    if not models:
        raise SystemExit(f"{only!r} is not one of {[m[1] for m in MODELS]}")
    out = OUT if not only else OUT.with_name(
        "model_id_check_" + "".join(c if c.isalnum() else "-" for c in only) + ".json")
    load_dotenv(ROOT / ".env")
    report = {"checked_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
              "models": []}
    for provider, model, env in models:
        key = os.getenv(env) or (os.getenv("GOOGLE_API_KEY") if provider == "google" else None)
        entry = {"provider": provider, "model": model}
        if not key:
            entry["result"] = f"skipped: {env} not set"
        else:
            t0 = time.time()
            try:
                meta, gen = CALL[provider](model, key, temp=True)
            except httpx.HTTPError as e:  # e.g. no response within the timeout
                entry["result"] = "failed"
                entry["error"] = f"{type(e).__name__} after {time.time() - t0:.0f}s"
                report["models"].append(entry)
                print(f"{provider:9} {model:34} failed ({entry['error']})")
                continue
            entry["metadata_http"] = meta.status_code
            entry["temperature_0"] = "accepted"
            if gen.status_code == 400 and "temperature" in gen.text.lower():
                entry["temperature_0"] = "rejected: API default used"
                meta, gen = CALL[provider](model, key, temp=False)
            entry["generate_http"] = gen.status_code
            if gen.status_code == 200:
                entry["model_returned"] = returned_model(provider, gen.json())
                entry["usage"] = usage(gen.json())
                entry["seconds"] = round(time.time() - t0, 1)
                entry["result"] = "resolves"
                try:
                    entry["tool_call"] = tool_probe(provider, model, key,
                                                    temp=entry["temperature_0"] == "accepted")
                except httpx.HTTPError as e:
                    entry["tool_call"] = {"passed": False, "error": type(e).__name__}
            else:
                entry["result"] = "failed"
                entry["error"] = gen.text[:300]
        report["models"].append(entry)
        print(f"{provider:9} {model:34} {entry['result']}"
              + (f" (temperature 0 {entry['temperature_0']}, returned "
                 f"{entry.get('model_returned', '?')}, tokens {entry.get('usage')}, "
                 f"tool call {'passed' if entry.get('tool_call', {}).get('passed') else 'FAILED'})"
                 if "tool_call" in entry else ""))
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps(report, indent=2))
    return 0 if all(m["result"] == "resolves" and m.get("tool_call", {}).get("passed")
                    for m in report["models"]) else 1


if __name__ == "__main__":
    raise SystemExit(main())
