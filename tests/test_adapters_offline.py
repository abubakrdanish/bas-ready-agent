"""Offline adapter tests: httpx.post is replaced by a fake server speaking each API's wire format.

No network, no keys (dummy values are set). Checks that each adapter turns tools.json into its
API's tool format, sends temperature 0 (and falls back on a temperature 400), parses tool calls,
and replays the conversation correctly on the next turn, end to end through run_quarter.
"""
from __future__ import annotations

import json

import httpx
import pytest

from app.agent import providers as P
from app.agent.runner import run_quarter
from tests.test_agent_offline import answer, expected, quarter


def _rows_from_text(text: str) -> list[dict]:
    return json.loads(text[text.index("["):text.rindex("]") + 1])


def _answers(rows):
    exp = expected()
    return [answer(r, exp[r["txn_id"]]) for r in rows]


class FakeServer:
    """Turn 1: look up duplicates for the first row. Turn 2: submit every row correctly."""

    def __init__(self, kind: str, reject_temperature: bool = False):
        self.kind, self.reject_temperature, self.bodies = kind, reject_temperature, []

    def __call__(self, url, headers=None, json=None, timeout=None):  # noqa: A002
        body = json
        self.bodies.append(body)
        req = httpx.Request("POST", url)
        if self.reject_temperature and self._has_temp(body):
            return httpx.Response(400, request=req,
                                  json={"error": {"message": "temperature is not supported"}})
        return httpx.Response(200, request=req, json=getattr(self, self.kind)(body))

    def _has_temp(self, b):
        return "temperature" in b or "temperature" in b.get("generationConfig", {})

    # --- OpenAI Responses API
    def openai(self, b):
        rows = _rows_from_text(b["input"][0]["content"])
        if len(b["input"]) == 1:
            out = [{"type": "reasoning", "id": "rs_1", "encrypted_content": "xyz", "summary": []},
                   {"type": "function_call", "id": "fc_1", "call_id": "call_1",
                    "name": "find_possible_duplicates",
                    "arguments": json_dumps({"txn_id": rows[0]["txn_id"]})}]
        else:
            out = [{"type": "function_call", "id": "fc_2", "call_id": "call_2",
                    "name": "submit_results",
                    "arguments": json_dumps({"results": _answers(rows)})}]
        return {"model": "gpt-test-returned", "status": "completed", "output": out,
                "usage": {"input_tokens": 100, "output_tokens": 50}}

    # --- OpenAI-compatible Chat Completions (NVIDIA)
    def chat(self, b):
        rows = _rows_from_text(b["messages"][1]["content"])
        if len(b["messages"]) == 2:
            msg = {"role": "assistant", "content": None, "reasoning_content": "thinking",
                   "tool_calls": [{"id": "tc_1", "type": "function", "function": {
                       "name": "find_possible_duplicates",
                       "arguments": json_dumps({"txn_id": rows[0]["txn_id"]})}}]}
        else:
            msg = {"role": "assistant", "content": "",
                   "tool_calls": [{"id": "tc_2", "type": "function", "function": {
                       "name": "submit_results",
                       "arguments": json_dumps({"results": _answers(rows)})}}]}
        return {"model": "chat-test-returned",
                "choices": [{"message": msg, "finish_reason": "tool_calls"}],
                "usage": {"prompt_tokens": 100, "completion_tokens": 50}}

    # --- Google generateContent
    def google(self, b):
        rows = _rows_from_text(b["contents"][0]["parts"][0]["text"])
        if len(b["contents"]) == 1:
            parts = [{"text": "thinking", "thought": True},
                     {"functionCall": {"name": "find_possible_duplicates",
                                       "args": {"txn_id": rows[0]["txn_id"]}},
                      "thoughtSignature": "sig1"}]
        else:
            parts = [{"functionCall": {"name": "submit_results",
                                       "args": {"results": _answers(rows)}}}]
        return {"modelVersion": "gemini-test-returned",
                "candidates": [{"content": {"role": "model", "parts": parts},
                                "finishReason": "STOP"}],
                "usageMetadata": {"promptTokenCount": 100, "candidatesTokenCount": 40,
                                  "thoughtsTokenCount": 10}}


def json_dumps(o):
    return json.dumps(o)


@pytest.fixture
def keys(monkeypatch):
    for k in ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "GEMINI_API_KEY", "NVIDIA_API_KEY"):
        monkeypatch.setenv(k, "dummy-offline")
    monkeypatch.setattr(P, "load_dotenv", lambda *a, **k: None)


def _run(monkeypatch, cls, kind, model, **kw):
    fake = FakeServer(kind, **kw)
    monkeypatch.setattr(P.httpx, "post", fake)
    run = run_quarter(quarter(), cls(model))
    return run, fake


def _check_run(run):
    assert run["missing"] == [] and run["tool_failures"] == 0 and run["made_up_items"] == {}
    b = run["bas"]
    assert (b["G1"], b["1A"], b["1B"], b["held_back_gst"]) == ("2860.00", "260.00", "327.50",
                                                                 "12.18")


def test_openai_adapter_end_to_end(keys, monkeypatch):
    run, fake = _run(monkeypatch, P.OpenAIProvider, "openai", "gpt-6.3-astra")
    _check_run(run)
    assert run["models_returned"] == ["gpt-test-returned"] and run["temperature_used"] == "0"
    first, second = fake.bodies
    assert first["temperature"] == 0 and first["store"] is False
    assert first["instructions"].startswith(second["instructions"][:50])
    assert {t["name"] for t in first["tools"]} == {"find_possible_duplicates", "submit_results"}
    assert all(t["type"] == "function" and "parameters" in t for t in first["tools"])
    replay = second["input"]
    assert replay[1] == {"type": "reasoning", "id": "rs_1", "encrypted_content": "xyz",
                         "summary": []}
    assert replay[2]["type"] == "function_call" and replay[2]["call_id"] == "call_1"
    assert replay[3]["type"] == "function_call_output" and replay[3]["call_id"] == "call_1"
    assert '"matches"' in replay[3]["output"]


def test_google_adapter_end_to_end(keys, monkeypatch):
    run, fake = _run(monkeypatch, P.GoogleProvider, "google", "gemini-4-carbon")
    _check_run(run)
    assert run["output_tokens"] == 100  # 2 turns x (40 candidates + 10 thoughts)
    first, second = fake.bodies
    assert first["generationConfig"]["temperature"] == 0
    decls = first["tools"][0]["functionDeclarations"]
    assert {d["name"] for d in decls} == {"find_possible_duplicates", "submit_results"}
    assert all("parametersJsonSchema" in d for d in decls)
    model_turn, tool_turn = second["contents"][1], second["contents"][2]
    assert model_turn["role"] == "model" and model_turn["parts"][1]["thoughtSignature"] == "sig1"
    fr = tool_turn["parts"][0]["functionResponse"]
    assert tool_turn["role"] == "user" and fr["name"] == "find_possible_duplicates"
    assert "id" not in fr and "output" in fr["response"]


def test_nvidia_chat_adapter_end_to_end(keys, monkeypatch):
    run, fake = _run(monkeypatch, P.NvidiaProvider, "chat", "moonshotai/kimi-k3.1-pro")
    _check_run(run)
    first, second = fake.bodies
    assert first["temperature"] == 0 and first["model"] == "moonshotai/kimi-k3.1-pro"
    assert first["messages"][0]["role"] == "system"
    assert {t["function"]["name"] for t in first["tools"]} == {"find_possible_duplicates",
                                                               "submit_results"}
    asst, tool = second["messages"][2], second["messages"][3]
    assert asst["role"] == "assistant" and asst["tool_calls"][0]["id"] == "tc_1"
    assert asst["reasoning_content"] == "thinking"
    assert tool == {"role": "tool", "tool_call_id": "tc_1", "content": tool["content"]}
    assert '"matches"' in tool["content"]


@pytest.mark.parametrize("cls,kind,model", [(P.OpenAIProvider, "openai", "gpt-6.3-astra"),
                                            (P.GoogleProvider, "google", "gemini-4-carbon"),
                                            (P.NvidiaProvider, "chat", "nvidia/nemotron-3-ultra-550b-a55b")])
def test_temperature_rejected_falls_back_to_api_default(keys, monkeypatch, cls, kind, model):
    run, fake = _run(monkeypatch, cls, kind, model, reject_temperature=True)
    _check_run(run)
    assert run["temperature_used"] == "api_default" and "temperature" not in run["settings"]
    assert not fake._has_temp(fake.bodies[-1])


def test_run_path_is_anthropic_and_nvidia_only(keys):
    for name in ("anthropic", "nvidia"):
        assert P.make_provider(name, "m").name == name
    for name in ("openai", "google"):  # code kept, not selectable (Amendment 2)
        with pytest.raises(ValueError):
            P.make_provider(name, "m")


class RateLimited(FakeServer):
    """Answers 429 for the first `n` calls, then behaves like the chat server."""

    def __init__(self, n, retry_after=None):
        super().__init__("chat")
        self.n, self.retry_after = n, retry_after

    def __call__(self, url, headers=None, json=None, timeout=None):  # noqa: A002
        if self.n > 0:
            self.n -= 1
            h = {"retry-after": self.retry_after} if self.retry_after else {}
            return httpx.Response(429, headers=h, request=httpx.Request("POST", url))
        return super().__call__(url, headers, json, timeout)


def test_rate_limits_retry_past_three_and_record_every_wait(keys, monkeypatch):
    slept = []
    monkeypatch.setattr(P.time, "sleep", slept.append)
    monkeypatch.setattr(P.httpx, "post", RateLimited(7))
    run = run_quarter(quarter(), P.NvidiaProvider("moonshotai/kimi-k3.1-pro"))
    _check_run(run)
    assert run["failed"] is None and run["transport_retries"] == 0
    assert [w["seconds"] for w in run["rate_limit_waits"]] == [5, 10, 20, 40, 80, 120, 120]
    assert slept == [5, 10, 20, 40, 80, 120, 120]
    assert run["rate_limit_wait_seconds"] == 395


def test_rate_limit_honours_retry_after(keys, monkeypatch):
    monkeypatch.setattr(P.time, "sleep", lambda s: None)
    monkeypatch.setattr(P.httpx, "post", RateLimited(2, retry_after="7"))
    run = run_quarter(quarter(), P.NvidiaProvider("moonshotai/kimi-k3.1-pro"))
    assert [w["seconds"] for w in run["rate_limit_waits"]] == [7.0, 7.0]


def test_run_fails_only_when_a_wait_would_pass_four_hours(keys, monkeypatch):
    clock = [1_000_000.0]  # fake wall clock, moved only by sleep (time.time is shared)
    monkeypatch.setattr(P.time, "time", lambda: clock[0])
    monkeypatch.setattr(P.time, "sleep", lambda s: clock.__setitem__(0, clock[0] + s))
    monkeypatch.setattr(P.httpx, "post", RateLimited(100, retry_after="600"))
    started = clock[0] - 4 * 3600 + 1000  # 1000 s of the 4 hours left
    run = run_quarter(quarter(), P.NvidiaProvider("moonshotai/kimi-k3.1-pro"),
                      run_started_epoch=started)
    assert run["failed"].startswith("exceeded 4-hour limit")
    # the first 600 s wait fits; the second would pass the limit: recorded, then the run stops
    assert len(run["rate_limit_waits"]) == 2
    assert len(run["missing"]) == 10 and set(run["bas"]["needs_review"]) >= set(run["missing"])
