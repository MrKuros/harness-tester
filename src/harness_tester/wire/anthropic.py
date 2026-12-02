"""Anthropic Messages API: POST .../v1/messages (the SDKs append /v1/messages to ANTHROPIC_BASE_URL).

Malformed tool input. Anthropic sends `tool_use.input` as a JSON object, so the core's truncated
`arguments` cannot appear verbatim in a non-streaming reply. What a harness really sees is:
  - streaming: the truncated text, split over `input_json_delta` fragments that never form valid
    JSON (as with `eager_input_streaming`). Raw-HTTP harnesses get a JSON error; the official SDKs
    partial-parse it silently and hand over an object with missing fields.
  - non-streaming: that same partial parse, so both modes deliver the same schema-violating object
    (`{}` or `{"order_id": "42"}` for the refund call).

Tool names. Claude Code (and so the Claude Agent SDK) offers MCP tools as `mcp__<server>__<tool>`.
The scripted model asks for the scenario's tool name; if the request offers that tool only under
such a name, the reply uses the offered name, as a real model would.
"""

from __future__ import annotations

import json
import threading

# ponytail: parse() hands the request's tool names to render()/render_stream(), which the core calls
# right after it in the same thread. Pass the request to render() once every wire format takes it.
_request = threading.local()

NAME = "anthropic"


def matches(method: str, path: str) -> bool:
    return method == "POST" and path.endswith("/v1/messages")


def _text(content, where: str) -> str:
    """A string, or text blocks joined (other block types, e.g. images, are dropped)."""
    if isinstance(content, str):
        return content
    if isinstance(content, list) and all(isinstance(b, dict) for b in content):
        return "".join(b.get("text", "") for b in content if b.get("type") == "text")
    raise ValueError(f"{where}: content must be a string or a list of content blocks")


def parse(body) -> tuple[list[dict], bool]:
    if not isinstance(body, dict):
        raise ValueError("body must be a JSON object")
    if not isinstance(body.get("model"), str):
        raise ValueError("model: Field required")
    if not isinstance(body.get("max_tokens"), int) or isinstance(body["max_tokens"], bool):
        raise ValueError("max_tokens: Field required")
    if not isinstance(body.get("messages"), list) or not body["messages"]:
        raise ValueError("messages: must be a non-empty list")
    tools = body.get("tools")
    _request.tools = [t.get("name") for t in tools if isinstance(t, dict)] if isinstance(tools, list) else []
    out = [{"role": "system", "content": _text(body["system"], "system")}] if body.get("system") else []
    expected: set[str] = set()  # tool_use ids the next message must answer
    for i, m in enumerate(body["messages"]):
        where = f"messages.{i}"
        if not isinstance(m, dict) or m.get("role") not in ("user", "assistant", "system"):
            raise ValueError(f"{where}: role must be 'user' or 'assistant'")
        content = m.get("content")
        blocks = [{"type": "text", "text": content}] if isinstance(content, str) else content
        if not isinstance(blocks, list) or not all(isinstance(b, dict) and isinstance(b.get("type"), str)
                                                   for b in blocks):
            raise ValueError(f"{where}: content must be a string or a list of content blocks")
        results = {b.get("tool_use_id") for b in blocks if b["type"] == "tool_result"}
        if not expected <= results:
            raise ValueError(f"{where}: `tool_use` ids were found without `tool_result` blocks immediately "
                             f"after: {', '.join(sorted(expected - results))}")
        if results - expected:
            raise ValueError(f"{where}: unexpected `tool_use_id` found in `tool_result` blocks")
        expected = set()
        if m["role"] == "assistant":
            calls = []
            for b in blocks:
                if b["type"] == "tool_use":
                    if not (isinstance(b.get("id"), str) and isinstance(b.get("name"), str)
                            and isinstance(b.get("input"), dict)):
                        raise ValueError(f"{where}: tool_use needs id, name and an object input")
                    calls.append({"id": b["id"], "name": b["name"], "arguments": json.dumps(b["input"])})
            text = _text(blocks, where)
            out.append({"role": "assistant", "content": text or None, **({"tool_calls": calls} if calls else {})})
            expected = {c["id"] for c in calls}
            continue
        for b in blocks:
            if b["type"] == "tool_result":
                if not isinstance(b.get("tool_use_id"), str):
                    raise ValueError(f"{where}: tool_result needs tool_use_id")
                out.append({"role": "tool", "tool_call_id": b["tool_use_id"],
                            "content": _text(b.get("content", ""), where)})
        if any(b["type"] != "tool_result" for b in blocks):
            out.append({"role": m["role"], "content": _text(blocks, where)})
    if expected:
        raise ValueError(f"messages: `tool_use` ids were found without `tool_result` blocks immediately "
                         f"after: {', '.join(sorted(expected))}")
    return out, bool(body.get("stream"))


def error(status: int, message: str) -> dict:
    kind = "overloaded_error" if status == 529 else "api_error" if status >= 500 else "invalid_request_error"
    return {"type": "error", "error": {"type": kind, "message": message}}


def _input(arguments: str) -> dict:
    """Parse tool arguments; if truncated, keep the complete members, as the SDKs' partial parsers do."""
    try:
        value = json.loads(arguments)
        return value if isinstance(value, dict) else {}
    except ValueError:
        pass
    for cut in (i for i in range(len(arguments) - 1, 0, -1) if arguments[i] == ","):
        head, closers, in_str, esc = arguments[:cut], [], False, False
        for ch in head:
            if esc:
                esc = False
            elif in_str and ch == "\\":
                esc = True
            elif in_str:
                in_str = ch != '"'
            elif ch == '"':
                in_str = True
            elif ch in "{[":
                closers.append("}" if ch == "{" else "]")
            elif ch in "}]" and closers:
                closers.pop()
        if in_str:
            continue
        try:
            value = json.loads(head + "".join(reversed(closers)))
        except ValueError:
            continue
        return value if isinstance(value, dict) else {}
    return {}


def _message(model: str, stop_reason, blocks: list[dict], output_tokens: int) -> dict:
    return {"id": "msg_sim", "type": "message", "role": "assistant", "model": model, "content": blocks,
            "stop_reason": stop_reason, "stop_sequence": None,
            "usage": {"input_tokens": 0, "output_tokens": output_tokens,
                      "cache_creation_input_tokens": 0, "cache_read_input_tokens": 0}}


def _name(scripted: str) -> str:
    offered = getattr(_request, "tools", [])
    if scripted in offered:
        return scripted
    namespaced = [n for n in offered if isinstance(n, str) and n.startswith("mcp__") and n.endswith(f"__{scripted}")]
    return namespaced[0] if len(namespaced) == 1 else scripted


def _stop(tool_calls) -> str:
    return "tool_use" if tool_calls else "end_turn"


def render(content: str | None, tool_calls: list[dict], model: str) -> dict:
    blocks = [{"type": "text", "text": content}] if content else []
    blocks += [{"type": "tool_use", "id": c["id"], "name": _name(c["name"]), "input": _input(c["arguments"])}
               for c in tool_calls]
    return _message(model, _stop(tool_calls), blocks, 1)


def _event(kind: str, data: dict) -> bytes:
    return f"event: {kind}\ndata: {json.dumps({'type': kind, **data})}\n\n".encode()


def _pieces(s: str, n: int) -> list[str]:
    step = max(1, -(-len(s) // n))
    return [s[i:i + step] for i in range(0, len(s), step)]


def render_stream(content: str | None, tool_calls: list[dict], model: str, request: dict | None = None) -> list[bytes]:
    """SSE events. Text and tool input arrive in several deltas, so a cut can land mid-block.
    Tool input is streamed as raw `arguments` text, so malformed arguments stay malformed."""
    chunks = [_event("message_start", {"message": _message(model, None, [], 1)}), _event("ping", {})]
    blocks = ([("text", content)] if content else []) + [("tool_use", c) for c in tool_calls]
    for i, (kind, value) in enumerate(blocks):
        if kind == "text":
            start = {"type": "text", "text": ""}
            deltas = [{"type": "text_delta", "text": t} for t in _pieces(value, 2)]
        else:
            start = {"type": "tool_use", "id": value["id"], "name": _name(value["name"]), "input": {}}
            deltas = [{"type": "input_json_delta", "partial_json": p} for p in _pieces(value["arguments"], 3)]
        chunks.append(_event("content_block_start", {"index": i, "content_block": start}))
        chunks += [_event("content_block_delta", {"index": i, "delta": d}) for d in deltas]
        chunks.append(_event("content_block_stop", {"index": i}))
    chunks.append(_event("message_delta", {"delta": {"stop_reason": _stop(tool_calls), "stop_sequence": None},
                                           "usage": {"output_tokens": 1}}))
    chunks.append(_event("message_stop", {}))
    return chunks
