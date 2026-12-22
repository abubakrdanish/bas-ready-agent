"""Model adapters. Raw HTTPS with httpx (no SDKs), so the harness controls retries and settings.

Neutral message format used by the runner:
  {"role": "user", "text": str}
  {"role": "assistant", "tool_calls": [ToolCall], "text": str, "raw": provider content}
  {"role": "tool", "results": [{"id": str, "content": str, "is_error": bool}]}

5xx, timeouts and connection errors are retried up to 3 times with exponential backoff
(PREREGISTRATION section 6) and counted in `transport_retries`. HTTP 429 (rate limit) is retried
with backoff and no retry cap; every wait is recorded in `rate_limit_waits`, and a wait that would
pass the run's 4-hour deadline raises RunDeadlineExceeded (Amendment 2).
Temperature 0 is requested; if the API rejects the temperature setting for a model, the call is
repeated without it and `temperature_used` records "api_default" (section 2).

Run path (PREREGISTRATION Amendment 2): Anthropic Messages, and NVIDIA's OpenAI-compatible Chat
Completions endpoint via ChatCompletionsProvider. The OpenAI Responses and Google adapters below
are kept but are not in PROVIDERS.

Every adapter gets the same system prompt and the same tool definitions (tools.json, written in
Anthropic's name/description/input_schema form and converted mechanically for the other APIs; the
JSON Schema itself is passed unchanged). OpenAI uses the Responses API with store=false (reasoning
items are replayed with their encrypted content); Google uses generateContent with
parametersJsonSchema and replays the model's parts verbatim (thought signatures included).
"""
from __future__ import annotations

import json
import os
import time
from datetime import datetime, timezone
from dataclasses import dataclass, field
from typing import Callable

import httpx
from dotenv import load_dotenv

from app.agent.schema import ROOT

MAX_TRANSPORT_RETRIES = 3
TIMEOUT_S = 300
RATE_LIMIT_BASE_S = 5     # 429 backoff: 5, 10, 20, 40, 80, 120, 120, ... seconds
RATE_LIMIT_MAX_S = 120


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
    rate_limit_waits: list = field(default_factory=list)
    deadline: float | None = None  # epoch seconds; set by the runner (4-hour run limit)

    def complete(self, system: str, messages: list[dict], tools: list[dict]) -> Response:
        raise NotImplementedError


class RunDeadlineExceeded(RuntimeError):
    """A rate-limit wait would carry the run past its 4-hour limit (Amendment 2, A2.3)."""


def _retry_after(r: httpx.Response) -> float | None:
    v = r.headers.get("retry-after")
    try:
        return float(v) if v is not None else None
    except ValueError:
        return None


def _sleep(p: Provider, seconds: float) -> None:
    if p.deadline is not None and time.time() + seconds > p.deadline:
        raise RunDeadlineExceeded(f"waiting {seconds:.0f}s would pass the run's 4-hour limit")
    time.sleep(seconds)


def _post_with_retries(p: Provider, url: str, headers: dict, body: dict) -> httpx.Response:
    """429: wait and retry with backoff, with no retry cap; every wait is recorded, and only the
    run's 4-hour deadline stops it. 5xx and timeouts: up to MAX_TRANSPORT_RETRIES retries."""
    attempt = 0       # 5xx / transport attempts
    rate_limited = 0  # consecutive 429s for this call
    while True:
        try:
            r = httpx.post(url, headers=headers, json=body, timeout=TIMEOUT_S)
        except (httpx.TimeoutException, httpx.TransportError):
            if attempt == MAX_TRANSPORT_RETRIES:
                raise
            p.transport_retries += 1
            attempt += 1
            _sleep(p, 2 ** attempt)
            continue
        if r.status_code == 429:
            wait = _retry_after(r)
            wait = wait if wait is not None else min(RATE_LIMIT_BASE_S * 2 ** rate_limited,
                                                     RATE_LIMIT_MAX_S)
            rate_limited += 1
            p.rate_limit_waits.append({"utc": datetime.now(timezone.utc).isoformat(
                timespec="seconds"), "seconds": round(wait, 2), "consecutive": rate_limited,
                "retry_after_header": r.headers.get("retry-after")})
            _sleep(p, wait)
            continue
        if r.status_code >= 500:
            if attempt == MAX_TRANSPORT_RETRIES:
                r.raise_for_status()
            p.transport_retries += 1
            attempt += 1
            wait = _retry_after(r)
            _sleep(p, wait if wait is not None else 2 ** attempt)
            continue
        return r


def _post_temp_fallback(p: Provider, url: str, headers: dict, body: dict, set_temp, drop_temp
                        ) -> httpx.Response:
    """POST with temperature 0; on a 400 that mentions temperature, retry once without it."""
    if p.temperature_used == "0":
        set_temp(body)
    r = _post_with_retries(p, url, headers, body)
    if r.status_code == 400 and "temperature" in r.text.lower() and p.temperature_used == "0":
        p.temperature_used = "api_default"
        p.settings.pop("temperature", None)
        drop_temp(body)
        r = _post_with_retries(p, url, headers, body)
    if r.status_code != 200:
        raise RuntimeError(f"{p.name} HTTP {r.status_code}: {r.text[:500]}")
    return r


def _key(*names: str) -> str:
    load_dotenv(ROOT / ".env")
    for n in names:
        if os.getenv(n):
            return os.environ[n]
    raise RuntimeError(f"{names[0]} is not set")


class AnthropicProvider(Provider):
    URL = "https://api.anthropic.com/v1/messages"
    VERSION = "2023-06-01"

    def __init__(self, model: str, max_tokens: int = 16000):
        super().__init__(name="anthropic", model=model,
                         settings={"max_tokens": max_tokens, "temperature": 0})
        self._key = _key("ANTHROPIC_API_KEY")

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
        r = _post_temp_fallback(self, self.URL, headers, body,
                                lambda b: b.__setitem__("temperature", 0),
                                lambda b: b.pop("temperature", None))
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


class OpenAIProvider(Provider):
    URL = "https://api.openai.com/v1/responses"

    def __init__(self, model: str, max_tokens: int = 32000):
        super().__init__(name="openai", model=model,
                         settings={"max_output_tokens": max_tokens, "temperature": 0,
                                   "store": False})
        self._key = _key("OPENAI_API_KEY")

    @staticmethod
    def tools(tools: list[dict]) -> list[dict]:
        return [{"type": "function", "name": t["name"], "description": t["description"],
                 "parameters": t["input_schema"], "strict": False} for t in tools]

    @staticmethod
    def _input(messages: list[dict]) -> list[dict]:
        out: list[dict] = []
        for m in messages:
            if m["role"] == "user":
                out.append({"role": "user", "content": m["text"]})
            elif m["role"] == "assistant":
                for item in m["raw"]:
                    t = item.get("type")
                    if t == "reasoning":
                        out.append(item)  # carries encrypted_content (store=false)
                    elif t == "function_call":
                        out.append({"type": "function_call", "call_id": item["call_id"],
                                    "name": item["name"], "arguments": item["arguments"]})
                    elif t == "message":
                        text = "".join(c.get("text", "") for c in item.get("content", []))
                        if text:
                            out.append({"role": "assistant", "content": text})
            else:
                out += [{"type": "function_call_output", "call_id": r["id"],
                         "output": ("ERROR: " if r["is_error"] else "") + r["content"]}
                        for r in m["results"]]
        return out

    def complete(self, system: str, messages: list[dict], tools: list[dict]) -> Response:
        headers = {"Authorization": f"Bearer {self._key}", "content-type": "application/json"}
        body = {"model": self.model, "instructions": system, "input": self._input(messages),
                "tools": self.tools(tools), "max_output_tokens": self.settings["max_output_tokens"],
                "store": False, "include": ["reasoning.encrypted_content"]}
        r = _post_temp_fallback(self, self.URL, headers, body,
                                lambda b: b.__setitem__("temperature", 0),
                                lambda b: b.pop("temperature", None))
        d = r.json()
        output = d.get("output", [])
        calls = []
        for item in output:
            if item.get("type") == "function_call":
                try:
                    args = json.loads(item.get("arguments") or "{}")
                except json.JSONDecodeError:
                    args = {"_unparseable_arguments": item.get("arguments", "")}
                calls.append(ToolCall(item["call_id"], item["name"], args))
        text = "".join(c.get("text", "") for i in output if i.get("type") == "message"
                       for c in i.get("content", []) if c.get("type") == "output_text")
        u = d.get("usage") or {}
        return Response(tool_calls=calls, text=text, raw=output,
                        input_tokens=u.get("input_tokens", 0),
                        output_tokens=u.get("output_tokens", 0),  # includes reasoning tokens
                        model_returned=d.get("model", ""),
                        stop_reason=d.get("status", "") + (
                            f":{d['incomplete_details'].get('reason')}"
                            if d.get("incomplete_details") else ""))


class ChatCompletionsProvider(Provider):
    """OpenAI-compatible Chat Completions (POST {base_url}/chat/completions). Used for NVIDIA."""

    def __init__(self, name: str, model: str, base_url: str, key_env: str,
                 max_tokens: int = 32000):
        super().__init__(name=name, model=model,
                         settings={"max_tokens": max_tokens, "temperature": 0,
                                   "base_url": base_url})
        self._url = base_url.rstrip("/") + "/chat/completions"
        self._key = _key(key_env)

    @staticmethod
    def tools(tools: list[dict]) -> list[dict]:
        return [{"type": "function", "function": {"name": t["name"],
                 "description": t["description"], "parameters": t["input_schema"]}}
                for t in tools]

    @staticmethod
    def _messages(system: str, messages: list[dict]) -> list[dict]:
        out: list[dict] = [{"role": "system", "content": system}]
        for m in messages:
            if m["role"] == "user":
                out.append({"role": "user", "content": m["text"]})
            elif m["role"] == "assistant":
                raw = m["raw"]
                msg = {"role": "assistant", "content": raw.get("content") or ""}
                for k in ("tool_calls", "reasoning_content", "reasoning"):
                    if raw.get(k):
                        msg[k] = raw[k]
                out.append(msg)
            else:
                out += [{"role": "tool", "tool_call_id": r["id"],
                         "content": ("ERROR: " if r["is_error"] else "") + r["content"]}
                        for r in m["results"]]
        return out

    def complete(self, system: str, messages: list[dict], tools: list[dict]) -> Response:
        headers = {"Authorization": f"Bearer {self._key}", "content-type": "application/json",
                   "accept": "application/json"}
        body = {"model": self.model, "messages": self._messages(system, messages),
                "tools": self.tools(tools), "max_tokens": self.settings["max_tokens"],
                "stream": False}
        r = _post_temp_fallback(self, self._url, headers, body,
                                lambda b: b.__setitem__("temperature", 0),
                                lambda b: b.pop("temperature", None))
        d = r.json()
        choice = (d.get("choices") or [{}])[0]
        msg = choice.get("message") or {}
        calls = []
        for i, tc in enumerate(msg.get("tool_calls") or []):
            fn = tc.get("function") or {}
            raw_args = fn.get("arguments")
            if isinstance(raw_args, dict):
                args = raw_args
            else:
                try:
                    args = json.loads(raw_args or "{}")
                except json.JSONDecodeError:
                    args = {"_unparseable_arguments": raw_args}
            calls.append(ToolCall(tc.get("id") or f"call_{i}", fn.get("name", ""), args))
        u = d.get("usage") or {}
        return Response(tool_calls=calls, text=msg.get("content") or "", raw=msg,
                        input_tokens=u.get("prompt_tokens", 0),
                        output_tokens=u.get("completion_tokens", 0),
                        model_returned=d.get("model", ""),
                        stop_reason=choice.get("finish_reason") or "")


NVIDIA_BASE_URL = "https://integrate.api.nvidia.com/v1"


class NvidiaProvider(ChatCompletionsProvider):
    def __init__(self, model: str):
        super().__init__("nvidia", model, NVIDIA_BASE_URL, "NVIDIA_API_KEY")


class GoogleProvider(Provider):
    BASE = "https://generativelanguage.googleapis.com/v1beta/models"

    def __init__(self, model: str, max_tokens: int = 32000):
        super().__init__(name="google", model=model,
                         settings={"maxOutputTokens": max_tokens, "temperature": 0})
        self._key = _key("GEMINI_API_KEY", "GOOGLE_API_KEY")
        self._call_names: dict[str, str] = {}
        self._n = 0

    @staticmethod
    def tools(tools: list[dict]) -> list[dict]:
        return [{"functionDeclarations": [
            {"name": t["name"], "description": t["description"],
             "parametersJsonSchema": t["input_schema"]} for t in tools]}]

    def _contents(self, messages: list[dict]) -> list[dict]:
        out = []
        for m in messages:
            if m["role"] == "user":
                out.append({"role": "user", "parts": [{"text": m["text"]}]})
            elif m["role"] == "assistant":
                out.append(m["raw"])  # verbatim, keeps thoughtSignature parts
            else:
                parts = []
                for r in m["results"]:
                    fr = {"name": self._call_names[r["id"]],
                          "response": {"error" if r["is_error"] else "output": r["content"]}}
                    if not r["id"].startswith("_local_"):
                        fr["id"] = r["id"]
                    parts.append({"functionResponse": fr})
                out.append({"role": "user", "parts": parts})
        return out

    def complete(self, system: str, messages: list[dict], tools: list[dict]) -> Response:
        headers = {"x-goog-api-key": self._key, "content-type": "application/json"}
        body = {"systemInstruction": {"parts": [{"text": system}]},
                "contents": self._contents(messages), "tools": self.tools(tools),
                "generationConfig": {"maxOutputTokens": self.settings["maxOutputTokens"]}}
        r = _post_temp_fallback(self, f"{self.BASE}/{self.model}:generateContent", headers, body,
                                lambda b: b["generationConfig"].__setitem__("temperature", 0),
                                lambda b: b["generationConfig"].pop("temperature", None))
        d = r.json()
        cands = d.get("candidates") or [{}]
        content = cands[0].get("content") or {"role": "model", "parts": []}
        content.setdefault("role", "model")
        calls, text = [], ""
        for part in content.get("parts", []):
            if "functionCall" in part:
                fc = part["functionCall"]
                cid = fc.get("id")
                if not cid:
                    self._n += 1
                    cid = f"_local_{self._n}"
                self._call_names[cid] = fc["name"]
                calls.append(ToolCall(cid, fc["name"], fc.get("args") or {}))
            elif "text" in part and not part.get("thought"):
                text += part["text"]
        u = d.get("usageMetadata") or {}
        return Response(tool_calls=calls, text=text, raw=content,
                        input_tokens=u.get("promptTokenCount", 0),
                        output_tokens=u.get("candidatesTokenCount", 0)
                        + u.get("thoughtsTokenCount", 0),
                        model_returned=d.get("modelVersion", ""),
                        stop_reason=cands[0].get("finishReason", ""))


class ScriptedProvider(Provider):
    """Offline stand-in for tests and dry runs. Not a model: `script` decides every reply."""

    def __init__(self, script: Callable[[str, list[dict], list[dict]], Response]):
        super().__init__(name="scripted", model="scripted-offline", temperature_used="n/a")
        self._script = script

    def complete(self, system: str, messages: list[dict], tools: list[dict]) -> Response:
        return self._script(system, messages, tools)


# Run path (Amendment 2): Anthropic and NVIDIA only. The OpenAI Responses and Google adapters are
# kept in the code but are not selectable for runs.
PROVIDERS = {"anthropic": AnthropicProvider, "nvidia": NvidiaProvider}
NOT_IN_RUN_PATH = {"openai": OpenAIProvider, "google": GoogleProvider}


def make_provider(name: str, model: str) -> Provider:
    if name not in PROVIDERS:
        raise ValueError(f"provider {name!r} not implemented yet; have {sorted(PROVIDERS)}")
    return PROVIDERS[name](model)
