"""OpenAI wire formats: Chat Completions and Responses, plain and streaming."""

import json
import sys
from pathlib import Path

import pytest

from harness_tester import explore, refund
from harness_tester.wire import openai_chat as chat
from harness_tester.wire import openai_responses as responses

ARGS = '{"order_id": "42", "amount": 50}'
CALLS = [{"id": "call_3", "name": "refund", "arguments": ARGS}]
CASES = [("Refund issued.", []), (None, CALLS), ("On it.", CALLS)]


def chat_chunks(chunks):
    assert chunks[-1] == b"data: [DONE]\n\n"
    for c in chunks[:-1]:
        assert c.startswith(b"data: ") and c.endswith(b"\n\n")
    return [json.loads(c[6:]) for c in chunks[:-1]]


def response_events(chunks):
    events = []
    for c in chunks:
        head, data = c.decode().removesuffix("\n\n").split("\n")
        ev = json.loads(data.removeprefix("data: "))
        assert head == f"event: {ev['type']}"
        events.append(ev)
    assert [e["sequence_number"] for e in events] == list(range(len(events)))
    return events


@pytest.mark.parametrize("content,calls", CASES)
def test_chat_stream_reassembles_to_render(content, calls):
    text, args, ids, finish = "", {}, {}, None
    for chunk in chat_chunks(chat.render_stream(content, calls, "m")):
        assert chunk["object"] == "chat.completion.chunk"
        choice = chunk["choices"][0]
        text += choice["delta"].get("content") or ""
        for d in choice["delta"].get("tool_calls", []):
            ids.setdefault(d["index"], (d.get("id"), d.get("function", {}).get("name")))
            args[d["index"]] = args.get(d["index"], "") + d["function"]["arguments"]
        finish = choice["finish_reason"] or finish
    message = chat.render(content, calls, "m")["choices"][0]["message"]
    assert text == (message["content"] or "")
    assert [(*ids[i], args[i]) for i in sorted(ids)] == [(c["id"], c["name"], c["arguments"]) for c in calls]
    assert finish == ("tool_calls" if calls else "stop")


def test_cut_streams_end_mid_arguments():
    for fmt in (chat, responses):
        chunks = fmt.render_stream(None, CALLS, "m")
        cut = b"".join(chunks[: len(chunks) // 2])
        assert b"refund" in cut and b'"order_id' in cut.replace(b'\\"', b'"') and b"50}" not in cut.replace(b'\\"', b'"')


def test_responses_parse_normalizes_items():
    body = {"instructions": "Be brief.", "stream": True, "input": [
        {"role": "user", "content": [{"type": "input_text", "text": "Refund "}, {"type": "input_text", "text": "42"}]},
        {"type": "reasoning", "id": "rs_1", "summary": []},
        {"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": "Sure."}]},
        {"type": "function_call", "id": "fc_1", "call_id": "call_1", "name": "refund", "arguments": ARGS},
        {"type": "function_call", "call_id": "call_2", "name": "refund", "arguments": "{"},
        {"type": "function_call_output", "call_id": "call_1", "output": '{"refund_id": "rf_1"}'},
        {"type": "function_call_output", "call_id": "call_2", "output": [{"type": "input_text", "text": "bad"}]},
        {"role": "developer", "content": "Note."},
    ]}
    messages, stream = responses.parse(body)
    assert stream is True
    assert messages == [
        {"role": "system", "content": "Be brief."},
        {"role": "user", "content": "Refund 42"},
        {"role": "assistant", "content": "Sure.", "tool_calls": [
            {"id": "call_1", "name": "refund", "arguments": ARGS}, {"id": "call_2", "name": "refund", "arguments": "{"}]},
        {"role": "tool", "tool_call_id": "call_1", "content": '{"refund_id": "rf_1"}'},
        {"role": "tool", "tool_call_id": "call_2", "content": "bad"},
        {"role": "system", "content": "Note."},
    ]
    assert responses.parse({"input": "hi"}) == ([{"role": "user", "content": "hi"}], False)


@pytest.mark.parametrize("body", [
    {"input": "more", "previous_response_id": "resp_1"},
    {"input": "more", "conversation": "conv_1"},
    {"input": [{"type": "item_reference", "id": "fc_1"}]},
])
def test_responses_server_state_is_reported_as_unsupported_not_invalid(body):
    with pytest.raises(NotImplementedError):
        responses.parse(body)


@pytest.mark.parametrize("body", [{"input": 3}, []])
def test_responses_parse_rejects_invalid(body):
    with pytest.raises(ValueError):
        responses.parse(body)


def test_responses_render_function_call_ids():
    r = responses.render("On it.", CALLS, "m")
    assert r["object"] == "response" and r["status"] == "completed"
    msg, fc = r["output"]
    assert msg["type"] == "message" and msg["content"][0] == {
        "type": "output_text", "text": "On it.", "annotations": [], "logprobs": []}
    assert (fc["type"], fc["id"], fc["call_id"], fc["arguments"]) == ("function_call", "fc_3", "call_3", ARGS)


@pytest.mark.parametrize("content,calls", CASES)
def test_responses_stream_reassembles_to_render(content, calls):
    events = response_events(responses.render_stream(content, calls, "m"))
    assert [e["type"] for e in events[:2]] == ["response.created", "response.in_progress"]
    assert events[-1]["type"] == "response.completed"
    assert events[-1]["response"] == responses.render(content, calls, "m")
    text = "".join(e["delta"] for e in events if e["type"] == "response.output_text.delta")
    args = "".join(e["delta"] for e in events if e["type"] == "response.function_call_arguments.delta")
    assert text == (content or "") and args == "".join(c["arguments"] for c in calls)
    assert sum(e["type"] == "response.function_call_arguments.delta" for e in events) == (3 if calls else 0)
    done = [e["item"] for e in events if e["type"] == "response.output_item.done"]
    assert done == events[-1]["response"]["output"]


def test_official_sdk_types_accept_everything_we_render():
    pytest.importorskip("openai")
    from pydantic import TypeAdapter
    from openai.types.chat import ChatCompletion, ChatCompletionChunk
    from openai.types.responses import Response, ResponseStreamEvent

    strict = {"strict": True}
    for content, calls in CASES:
        ChatCompletion.model_validate(chat.render(content, calls, "m"), **strict)
        for c in chat_chunks(chat.render_stream(content, calls, "m")):
            ChatCompletionChunk.model_validate(c, **strict)
        for c in chat_chunks(chat.render_stream(content, calls, "m", {"stream_options": {"include_usage": True}})):
            ChatCompletionChunk.model_validate(c, **strict)
        Response.model_validate(responses.render(content, calls, "m"), **strict)
        for e in response_events(responses.render_stream(content, calls, "m")):
            TypeAdapter(ResponseStreamEvent).validate_python(e, **strict)


def test_streaming_responses_harness_passes_with_stream_cuts():
    fixture = Path(__file__).parent / "fixtures" / "responses_stream_harness.py"
    report = explore(refund, [sys.executable, str(fixture)], runs=40)
    assert report.failure is None, report.failure.violations
    for fault in ("model:stream_cut", "model:malformed_args", "tool:refund:crash_after_effect"):
        assert report.coverage[fault] > 0, f"{fault} never injected"


@pytest.mark.parametrize("parse,body", [
    (chat.parse, {"messages": [{"role": "user", "content": "x"},
                               {"role": "assistant", "tool_calls": [{"id": "c1", "type": "function",
                                                                     "function": {"name": "refund", "arguments": "{}"}}]}]}),
    (chat.parse, {"messages": [{"role": "user", "content": "x"}, {"role": "tool", "tool_call_id": "c9", "content": "{}"}]}),
    (responses.parse, {"input": [{"role": "user", "content": "x"},
                                 {"type": "function_call", "call_id": "c1", "name": "refund", "arguments": "{}"}]}),
    (responses.parse, {"input": [{"role": "user", "content": "x"},
                                 {"type": "function_call_output", "call_id": "c9", "output": "{}"}]}),
])
def test_unanswered_or_orphan_tool_calls_are_rejected_like_the_real_api(parse, body):
    with pytest.raises(ValueError):
        parse(body)


def test_chat_stream_usage_follows_include_usage():
    plain = chat_chunks(chat.render_stream("Hi.", [], "m"))
    assert all("usage" not in c for c in plain)
    with_usage = chat_chunks(chat.render_stream("Hi.", [], "m", {"stream_options": {"include_usage": True}}))
    assert all(c["usage"] is None for c in with_usage[:-1])
    assert with_usage[-1]["choices"] == [] and with_usage[-1]["usage"]["total_tokens"] == 0
