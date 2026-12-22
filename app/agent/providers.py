"""Model adapters. Raw HTTPS with httpx (no SDKs), so the harness controls retries and settings.

Neutral message format used by the runner:
  {"role": "user", "text": str}
  {"role": "assistant", "tool_calls": [ToolCall], "text": str, "raw": provider content}
  {"role": "tool", "results": [{"id": str, "content": str, "is_error": bool}]}

Transport errors (429, 5xx, timeouts, connection errors) are retried up to 3 times with
exponential backoff (PREREGISTRATION section 6) and counted in `transport_retries`.
Temperature 0 is requested; if the API rejects the temperature setting for a model, the call is
repeated without it and `temperature_used` records "api_default" (section 2).

Only Anthropic is implemented so far. OpenAI and Google adapters must be added, and their
hashes logged, before any test-set run that uses them.
"""
from __future__ import annotations

import os
import time
from dataclasses import dataclass, field
from typing import Callable

import httpx
from dotenv import load_dotenv

from app.agent.schema import ROOT

MAX_TRANSPORT_RETRIES = 3
TIMEOUT_S = 300


@dataclass
class ToolCall:
    id: str
    name: str
    input: dict


@dataclass
class Response:
    tool_calls: list[ToolCall]
    text: str
    raw: object
    input_tokens: int = 0
    output_tokens: int = 0
    model_returned: str = ""
    stop_reason: str = ""


@dataclass
class Provider:
    name: str
    model: str
    temperature_used: str = "0"
    transport_retries: int = 0
    settings: dict = field(default_factory=dict)

    def complete(self, system: str, messages: list[dict], tools: list[dict]) -> Response:
        raise NotImplementedError


def _post_with_retries(p: Provider, url: str, headers: dict, body: dict) -> httpx.Response:
    for attempt in range(MAX_TRANSPORT_RETRIES + 1):
        try:
            r = httpx.post(url, headers=headers, json=body, timeout=TIMEOUT_S)
        except (httpx.TimeoutException, httpx.TransportError):
            if attempt == MAX_TRANSPORT_RETRIES:
                raise
            p.transport_retries += 1
            time.sleep(2 ** (attempt + 1))
            continue
        if r.status_code == 429 or r.status_code >= 500:
            if attempt == MAX_TRANSPORT_RETRIES:
                r.raise_for_status()
            p.transport_retries += 1
            wait = r.headers.get("retry-after")
            time.sleep(float(wait) if wait and wait.replace(".", "").isdigit() else 2 ** (attempt + 1))
            continue
        return r
    raise RuntimeError("unreachable")


class AnthropicProvider(Provider):
    URL = "https://api.anthropic.com/v1/messages"
    VERSION = "2023-06-01"

    def __init__(self, model: str, max_tokens: int = 16000):
        super().__init__(name="anthropic", model=model,
                         settings={"max_tokens": max_tokens, "temperature": 0})
        load_dotenv(ROOT / ".env")
        self._key = os.getenv("ANTHROPIC_API_KEY")
        if not self._key:
            raise RuntimeError("ANTHROPIC_API_KEY is not set")

    def _messages(self, messages: list[dict]) -> list[dict]:
        out = []
        for m in messages:
            if m["role"] == "user":
                out.append({"role": "user", "content": m["text"]})
            elif m["role"] == "assistant":
                out.append({"role": "assistant", "content": m["raw"]})  # keep blocks verbatim
            else:
                out.append({"role": "user", "content": [
                    {"type": "tool_result", "tool_use_id": r["id"], "content": r["content"],
                     "is_error": r["is_error"]} for r in m["results"]]})
        return out

    def complete(self, system: str, messages: list[dict], tools: list[dict]) -> Response:
        headers = {"x-api-key": self._key, "anthropic-version": self.VERSION,
                   "content-type": "application/json"}
        body = {"model": self.model, "max_tokens": self.settings["max_tokens"], "system": system,
                "messages": self._messages(messages), "tools": tools}
        if self.temperature_used == "0":
            body["temperature"] = 0
        r = _post_with_retries(self, self.URL, headers, body)
        if r.status_code == 400 and "temperature" in r.text.lower() and "temperature" in body:
            self.temperature_used = "api_default"
            self.settings.pop("temperature", None)
            body.pop("temperature")
            r = _post_with_retries(self, self.URL, headers, body)
        if r.status_code != 200:
            raise RuntimeError(f"anthropic HTTP {r.status_code}: {r.text[:500]}")
        d = r.json()
        content = d.get("content", [])
        return Response(
            tool_calls=[ToolCall(b["id"], b["name"], b.get("input") or {})
                        for b in content if b.get("type") == "tool_use"],
            text="".join(b.get("text", "") for b in content if b.get("type") == "text"),
            raw=content,
            input_tokens=d.get("usage", {}).get("input_tokens", 0),
            output_tokens=d.get("usage", {}).get("output_tokens", 0),
            model_returned=d.get("model", ""), stop_reason=d.get("stop_reason", ""))


class ScriptedProvider(Provider):
    """Offline stand-in for tests and dry runs. Not a model: `script` decides every reply."""

    def __init__(self, script: Callable[[str, list[dict], list[dict]], Response]):
        super().__init__(name="scripted", model="scripted-offline", temperature_used="n/a")
        self._script = script

    def complete(self, system: str, messages: list[dict], tools: list[dict]) -> Response:
        return self._script(system, messages, tools)


PROVIDERS = {"anthropic": AnthropicProvider}


def make_provider(name: str, model: str) -> Provider:
    if name not in PROVIDERS:
        raise ValueError(f"provider {name!r} not implemented yet; have {sorted(PROVIDERS)}")
    return PROVIDERS[name](model)
