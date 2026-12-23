"""OpenAI Responses API: POST .../responses. Stateless: the full history must be in `input`."""

from __future__ import annotations

import json

from harness_tester.wire import check_tool_pairing
from harness_tester.wire.openai_chat import _split, _text, error  # noqa: F401 (error is part of the interface)

NAME = "openai_responses"


def matches(method: str, path: str) -> bool:
    return method == "POST" and path.endswith("/responses")


def parse(body) -> tuple[list[dict], bool]:
    if not isinstance(body, dict):
        raise ValueError("body must be a JSON object")
    if body.get("previous_response_id") or body.get("conversation"):
        raise NotImplementedError("harness-tester keeps no server-side state: previous_response_id and conversation are "
                         "not supported; send the full history in `input`")
    messages = [{"role": "system", "content": body["instructions"]}] if body.get("instructions") else []
    items = body.get("input")
    if isinstance(items, str):
        items = [{"role": "user", "content": items}]
    if not isinstance(items, list):
        raise ValueError("input must be a string or a list of items")
    for item in items:
        if not isinstance(item, dict):
            raise ValueError("each input item must be an object")
        kind = item.get("type", "message")
        if kind == "message":
            role = "system" if item.get("role") == "developer" else item.get("role")
            messages.append({"role": role, "content": _text(item.get("content"))})
        elif kind == "function_call":
            # A reply's function calls (and any text before them) form one assistant message.
            if not (messages and messages[-1]["role"] == "assistant"):
                messages.append({"role": "assistant", "content": None})
            messages[-1].setdefault("tool_calls", []).append(
                {"id": item.get("call_id"), "name": item.get("name"), "arguments": item.get("arguments")})
        elif kind == "function_call_output":
            out = item.get("output")
            messages.append({"role": "tool", "tool_call_id": item.get("call_id"),
                             "content": out if isinstance(out, str) else _text(out)})
        elif kind != "reasoning":  # reasoning items carry nothing the script reads
            raise NotImplementedError(f"input item type {kind!r}")
    check_tool_pairing(messages)
    return messages, bool(body.get("stream"))


def _output(content: str | None, tool_calls: list[dict]) -> list[dict]:
    out = []
    if content is not None:
        out.append({"id": "msg_sim", "type": "message", "role": "assistant", "status": "completed",
                    "content": [{"type": "output_text", "text": content, "annotations": [], "logprobs": []}]})
    for c in tool_calls:
        out.append({"id": "fc_" + c["id"].removeprefix("call_"), "type": "function_call", "status": "completed",
                    "call_id": c["id"], "name": c["name"], **({"namespace": c["namespace"]} if c.get("namespace") else {}),
                    "arguments": c["arguments"]})
    return out


def _response(model: str, output: list[dict], status: str) -> dict:
    return {"id": "resp_sim", "object": "response", "created_at": 0, "status": status, "model": model,
            "output": output, "error": None, "incomplete_details": None, "instructions": None, "metadata": {},
            "parallel_tool_calls": True, "temperature": 1.0, "tool_choice": "auto", "tools": [], "top_p": 1.0,
            "usage": {"input_tokens": 0, "input_tokens_details": {"cached_tokens": 0, "cache_write_tokens": 0}, "output_tokens": 0,
                      "output_tokens_details": {"reasoning_tokens": 0}, "total_tokens": 0}}


def render(content: str | None, tool_calls: list[dict], model: str) -> dict:
    return _response(model, _output(content, tool_calls), "completed")


def render_stream(content: str | None, tool_calls: list[dict], model: str, request: dict | None = None) -> list[bytes]:
    out: list[bytes] = []

    def ev(kind, **data):
        data = {"type": kind, "sequence_number": len(out), **data}
        out.append(f"event: {kind}\ndata: {json.dumps(data)}\n\n".encode())

    ev("response.created", response=_response(model, [], "in_progress"))
    ev("response.in_progress", response=_response(model, [], "in_progress"))
    items = _output(content, tool_calls)
    for i, item in enumerate(items):
        at = {"item_id": item["id"], "output_index": i}
        if item["type"] == "message":
            part = item["content"][0]
            ev("response.output_item.added", output_index=i, item={**item, "status": "in_progress", "content": []})
            ev("response.content_part.added", **at, content_index=0, part={**part, "text": ""})
            for d in _split(part["text"]):
                ev("response.output_text.delta", **at, content_index=0, delta=d, logprobs=[])
            ev("response.output_text.done", **at, content_index=0, text=part["text"], logprobs=[])
            ev("response.content_part.done", **at, content_index=0, part=part)
        else:
            ev("response.output_item.added", output_index=i, item={**item, "status": "in_progress", "arguments": ""})
            for d in _split(item["arguments"]):
                ev("response.function_call_arguments.delta", **at, delta=d)
            ev("response.function_call_arguments.done", **at, name=item["name"], arguments=item["arguments"])
        ev("response.output_item.done", output_index=i, item=item)
    ev("response.completed", response=_response(model, items, "completed"))
    return out
