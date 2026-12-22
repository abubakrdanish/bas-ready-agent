"""Model adapters. Raw HTTPS with httpx (no SDKs), so the harness controls retries and settings.

Neutral message format used by the runner:
  {"role": "user", "text": str}
  {"role": "assistant", "tool_calls": [ToolCall], "text": str, "raw": provider content}
  {"role": "tool", "results": [{"id": str, "content": str, "is_error": bool}]}

Transport errors (429, 5xx, timeouts, connection errors) are retried up to 3 times with
exponential backoff (PREREGISTRATION section 6) and counted in `transport_retries`.
Temperature 0 is requested; if the API rejects the temperature setting for a model, the call is
repeated without it and `temperature_used` records "api_default" (section 2).

All three adapters get the same system prompt and the same tool definitions (tools.json, written in
Anthropic's name/description/input_schema form and converted mechanically for the other APIs; the
JSON Schema itself is passed unchanged). OpenAI uses the Responses API with store=false (reasoning
items are replayed with their encrypted content); Google uses generateContent with
parametersJsonSchema and replays the model's parts verbatim (thought signatures included).
"""
from __future__ import annotations

import json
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


PROVIDERS = {"anthropic": AnthropicProvider, "openai": OpenAIProvider,
             "google": GoogleProvider}


def make_provider(name: str, model: str) -> Provider:
    if name not in PROVIDERS:
        raise ValueError(f"provider {name!r} not implemented yet; have {sorted(PROVIDERS)}")
    return PROVIDERS[name](model)
