"""Anthropic Messages API wire format: unit tests, plus end-to-end runs under the tester."""

import importlib.util
import json
import os
import shutil
import sys
from pathlib import Path

import pytest

from harness_tester import explore, refund
from harness_tester.wire import anthropic as wire

ROOT = Path(__file__).resolve().parent.parent
FIXTURE = [sys.executable, str(ROOT / "tests" / "fixtures" / "anthropic_harness.py")]
SDK = ROOT / "examples" / "anthropic_sdk"
ARGS = json.dumps({"order_id": "42", "amount": 50})


def body(messages, **extra):
    return {"model": "m", "max_tokens": 10, "messages": messages, **extra}


def sse(chunks):
    """Decode SSE chunks into (event name, data) pairs."""
    out = []
    for c in chunks:
        event, data = c.decode().rstrip("\n").split("\n")
        assert event.startswith("event: ") and data.startswith("data: ")
        out.append((event[7:], json.loads(data[6:])))
    return out


def test_matches_only_messages_endpoint():
    assert wire.matches("POST", "/v1/messages")
    assert not wire.matches("GET", "/v1/messages")
    assert not wire.matches("POST", "/v1/messages/count_tokens")
    assert not wire.matches("POST", "/v1/chat/completions")


def test_parse_normalizes_system_blocks_tool_use_and_tool_results():
    msgs, stream = wire.parse(body([
        {"role": "user", "content": "refund it"},
        {"role": "assistant", "content": [{"type": "text", "text": "ok"},
                                          {"type": "tool_use", "id": "t1", "name": "refund", "input": {"a": 1}}]},
        {"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": "t1", "content": [{"type": "text", "text": "done"}],
             "is_error": False},
            {"type": "text", "text": "thanks"}]},
        {"role": "assistant", "content": "bye"},
    ], system=[{"type": "text", "text": "be "}, {"type": "text", "text": "nice"}], stream=True))
    assert stream is True
    assert msgs == [
        {"role": "system", "content": "be nice"},
        {"role": "user", "content": "refund it"},
        {"role": "assistant", "content": "ok", "tool_calls": [{"id": "t1", "name": "refund", "arguments": '{"a": 1}'}]},
        {"role": "tool", "tool_call_id": "t1", "content": "done"},
        {"role": "user", "content": "thanks"},
        {"role": "assistant", "content": "bye"},
    ]
    assert wire.parse(body([{"role": "user", "content": "hi"}], system="s"))[0][0] == {"role": "system", "content": "s"}


@pytest.mark.parametrize("bad", [
    None, "text", {"model": "m", "messages": [{"role": "user", "content": "x"}]},  # no max_tokens
    body([]), body([{"role": "bot", "content": "x"}]), body([{"role": "user", "content": 5}]),
    body([{"role": "user", "content": [{"text": "no type"}]}]),
    body([{"role": "user", "content": "x"},  # tool_use never answered
          {"role": "assistant", "content": [{"type": "tool_use", "id": "t1", "name": "f", "input": {}}]},
          {"role": "user", "content": "next"}]),
    body([{"role": "user", "content": [{"type": "tool_result", "tool_use_id": "nope", "content": "x"}]}]),
    body([{"role": "user", "content": "x"},  # input must be an object
          {"role": "assistant", "content": [{"type": "tool_use", "id": "t1", "name": "f", "input": "{"}]}]),
])
def test_parse_rejects_garbage(bad):
    with pytest.raises(ValueError):
        wire.parse(bad)


def test_error_shape():
    assert wire.error(400, "bad") == {"type": "error", "error": {"type": "invalid_request_error", "message": "bad"}}
    assert wire.error(500, "x")["error"]["type"] == "api_error"
    assert wire.error(529, "x")["error"]["type"] == "overloaded_error"


def test_render_message_object():
    m = wire.render(None, [{"id": "call_1", "name": "refund", "arguments": ARGS}], "claude-x")
    assert m["type"] == "message" and m["role"] == "assistant" and m["model"] == "claude-x"
    assert m["stop_reason"] == "tool_use" and m["stop_sequence"] is None and "usage" in m
    assert m["content"] == [{"type": "tool_use", "id": "call_1", "name": "refund", "input": json.loads(ARGS)}]
    text = wire.render("done", [], "m")
    assert text["stop_reason"] == "end_turn" and text["content"] == [{"type": "text", "text": "done"}]


def test_render_malformed_arguments_become_schema_violating_objects():
    def first_input(args):
        return wire.render(None, [{"id": "c", "name": "f", "arguments": args}], "m")["content"][0]["input"]

    assert first_input(ARGS[: len(ARGS) // 2]) == {}  # what the core sends: '{"order_id": "42'
    assert first_input('{"order_id": "42", "amount": 5') == {"order_id": "42"}  # no half-written numbers
    assert first_input('{"a": "x, y", "b": [1, {"c": 2}, 3') == {"a": "x, y", "b": [1, {"c": 2}]}
    assert first_input("[1, 2]") == {}


def test_render_stream_is_faithful_sse():
    chunks = wire.render_stream("Done.", [{"id": "call_1", "name": "refund", "arguments": ARGS}], "m")
    events = sse(chunks)
    assert [e for e, _ in events][:2] == ["message_start", "ping"]
    assert [e for e, _ in events][-2:] == ["message_delta", "message_stop"]
    assert all(d["type"] == e for e, d in events)
    assert events[0][1]["message"]["content"] == [] and events[0][1]["message"]["stop_reason"] is None
    assert events[-2][1]["delta"]["stop_reason"] == "tool_use"
    text = "".join(d["delta"]["text"] for e, d in events if e == "content_block_delta" and d["index"] == 0)
    fragments = [d["delta"]["partial_json"] for e, d in events if e == "content_block_delta" and d["index"] == 1]
    assert text == "Done." and len(fragments) >= 3 and "".join(fragments) == ARGS
    starts = [d["content_block"] for e, d in events if e == "content_block_start"]
    assert starts == [{"type": "text", "text": ""},
                      {"type": "tool_use", "id": "call_1", "name": "refund", "input": {}}]


def test_stream_cut_lands_mid_tool_input():
    chunks = wire.render_stream(None, [{"id": "c", "name": "refund", "arguments": ARGS}], "m")
    kept = [e for e, _ in sse(chunks[: len(chunks) // 2])]  # what the core sends on stream_cut
    assert "content_block_start" in kept and "content_block_delta" in kept and "content_block_stop" not in kept


def test_streamed_malformed_arguments_stay_malformed():
    bad = ARGS[: len(ARGS) // 2]
    events = sse(wire.render_stream(None, [{"id": "c", "name": "f", "arguments": bad}], "m"))
    raw = "".join(d["delta"]["partial_json"] for e, d in events if e == "content_block_delta")
    assert raw == bad
    with pytest.raises(ValueError):
        json.loads(raw)


def test_parse_accepts_claude_code_request_shape():
    """What the Claude Code CLI (2.1.x, via the Claude Agent SDK) sends: extra top-level fields, a
    mid-conversation `system` turn, cache_control, and on resume a synthetic error result for a
    tool call the killed session never finished."""
    msgs, stream = wire.parse(body([
        {"role": "user", "content": [{"type": "text", "text": "Refund $50 for order 42."}]},
        {"role": "system", "content": [{"type": "text", "text": "# Environment", "cache_control": {"type": "ephemeral"}}]},
        {"role": "assistant", "content": [{"type": "tool_use", "id": "call_1", "name": "mcp__pay__refund",
                                           "input": {"order_id": "42", "amount": 50}}]},
        {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "call_1", "is_error": True,
                                      "content": "[Tool call interrupted: ... outcome is unknown.]"}]},
        {"role": "assistant", "content": [{"type": "text", "text": "No response requested."}]},
        {"role": "user", "content": [{"type": "text", "text": "Continue.", "cache_control": {"type": "ephemeral"}}]},
    ], system=[{"type": "text", "text": "x-anthropic-billing-header: cc_version=2.1.332;"},
               {"type": "text", "text": "You are a Claude agent.", "cache_control": {"type": "ephemeral"}}],
        stream=True, metadata={"user_id": "{}"}, thinking={"type": "adaptive", "display": "updates"},
        context_management={"edits": [{"type": "clear_thinking_20251015", "keep": "all"}]},
        output_config={"effort": "medium"},
        tools=[{"name": "DeferredToolPlaceholder", "description": "-", "input_schema": {"type": "object"},
                "defer_loading": True}]))
    assert stream is True
    assert [m["role"] for m in msgs] == ["system", "user", "system", "assistant", "tool", "assistant", "user"]
    assert msgs[3]["tool_calls"][0]["name"] == "mcp__pay__refund"


@pytest.mark.parametrize("offered, expected", [
    (["DeferredToolPlaceholder", "mcp__pay__refund"], "mcp__pay__refund"),  # Claude Code's MCP namespacing
    (["refund", "mcp__pay__refund"], "refund"),  # an exact match wins
    (["mcp__a__refund", "mcp__b__refund"], "refund"),  # ambiguous: keep the scripted name
    (["mcp__pay__refund_all"], "refund"),
    ([], "refund"),
])
def test_tool_name_follows_the_offered_mcp_name(offered, expected):
    wire.parse(body([{"role": "user", "content": "x"}],
                    tools=[{"name": n, "input_schema": {"type": "object"}} for n in offered]))
    call = [{"id": "call_1", "name": "refund", "arguments": ARGS}]
    assert wire.render(None, call, "m")["content"][0]["name"] == expected
    starts = [d["content_block"] for e, d in sse(wire.render_stream(None, call, "m")) if e == "content_block_start"]
    assert starts[0]["name"] == expected


def _passes_with_coverage(cmd, runs, faults):
    report = explore(refund, cmd, runs=runs)
    assert report.failure is None, (report.failure.violations, report.failure.stderr)
    for fault in faults:
        assert report.coverage[fault] > 0, f"{fault} never injected"


def test_stdlib_streaming_harness_passes():
    _passes_with_coverage(FIXTURE, 40, ["model:stream_cut", "model:malformed_args", "model:lost_reply",
                                        "tool:refund:lost_ack", "tool:refund:crash_after_effect"])


# The official SDKs, unmodified. Python: set ANTHROPIC_SDK_PYTHON to an interpreter with `anthropic`
# installed, or install it into this environment. Node: `npm install` in examples/anthropic_sdk.
SDK_PYTHON = os.environ.get("ANTHROPIC_SDK_PYTHON") or (sys.executable if importlib.util.find_spec("anthropic") else None)
has_node_sdk = shutil.which("node") and (SDK / "node_modules" / "@anthropic-ai" / "sdk").exists()


@pytest.mark.parametrize("cmd", [
    pytest.param([SDK_PYTHON, str(SDK / "harness.py")], id="python",
                 marks=pytest.mark.skipif(not SDK_PYTHON, reason="anthropic SDK not installed")),
    pytest.param(["node", str(SDK / "harness.mjs")], id="node",
                 marks=pytest.mark.skipif(not has_node_sdk, reason="@anthropic-ai/sdk not installed")),
])
def test_official_sdk_streaming_harness_passes(cmd):
    _passes_with_coverage(["env", "HT_STREAM=1", *cmd], 20, ["model:stream_cut", "model:malformed_args"])


# The Claude Agent SDK, which drives the Claude Code CLI. Opt-in: set CLAUDE_AGENT_SDK_PYTHON to an
# interpreter with claude-agent-sdk installed (see examples/claude_agent_sdk/README.md).
CAS_PYTHON = os.environ.get("CLAUDE_AGENT_SDK_PYTHON")


@pytest.mark.skipif(not CAS_PYTHON, reason="CLAUDE_AGENT_SDK_PYTHON not set")
def test_claude_agent_sdk_harness_with_business_keys_passes():
    cmd = ["env", "CAS_KEY=args", CAS_PYTHON, str(ROOT / "examples" / "claude_agent_sdk" / "harness.py")]
    _passes_with_coverage(cmd, 20, ["model:stream_cut", "model:malformed_args"])
