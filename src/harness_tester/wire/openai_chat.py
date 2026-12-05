"""OpenAI Chat Completions: POST .../chat/completions."""

from __future__ import annotations

from harness_tester.wire import check_tool_pairing

import json

NAME = "openai_chat"


def matches(method: str, path: str) -> bool:
    return method == "POST" and path.endswith("/chat/completions")


def _text(content) -> str | None:
    if content is None or isinstance(content, str):
        return content
    if isinstance(content, list):  # content parts
        return "".join(p.get("text", "") for p in content if isinstance(p, dict))
    raise ValueError("message content must be a string, a list of parts, or null")


def parse(body) -> tuple[list[dict], bool]:
    if not isinstance(body, dict) or not isinstance(body.get("messages"), list):
        raise ValueError("messages must be a list")
    messages = []
    for m in body["messages"]:
        if not isinstance(m, dict):
            raise ValueError("each message must be an object")
        n = {"role": m.get("role"), "content": _text(m.get("content"))}
        if m.get("tool_calls"):
            n["tool_calls"] = [{"id": c.get("id"), "name": (c.get("function") or {}).get("name"),
                                "arguments": (c.get("function") or {}).get("arguments")} for c in m["tool_calls"]]
        if m.get("tool_call_id"):
            n["tool_call_id"] = m["tool_call_id"]
        messages.append(n)
    check_tool_pairing(messages)
    return messages, bool(body.get("stream"))


def error(status: int, message: str) -> dict:
    if status == 429:
        return {"error": {"message": message, "type": "requests", "code": "rate_limit_exceeded"}}
    return {"error": {"message": message, "type": "server_error" if status >= 500 else "invalid_request_error"}}


def render(content: str | None, tool_calls: list[dict], model: str) -> dict:
    message = {"role": "assistant", "content": content}
    if tool_calls:
        message["tool_calls"] = [{"id": c["id"], "type": "function",
                                  "function": {"name": c["name"], "arguments": c["arguments"]}} for c in tool_calls]
    return {
        "id": "chatcmpl-sim", "object": "chat.completion", "created": 0, "model": model,
        "choices": [{"index": 0, "message": message, "logprobs": None,
                     "finish_reason": "tool_calls" if tool_calls else "stop"}],
        "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
    }


def _split(s: str, n: int = 3) -> list[str]:
    """`s` in up to `n` non-empty fragments, so a cut stream can end mid-string."""
    step = max(1, -(-len(s) // n))
    return [s[i:i + step] for i in range(0, len(s), step)]


def render_stream(content: str | None, tool_calls: list[dict], model: str, request: dict | None = None) -> list[bytes]:
    include_usage = bool(((request or {}).get("stream_options") or {}).get("include_usage"))

    def chunk(delta, finish=None, **extra):
        if include_usage:
            extra.setdefault("usage", None)
        c = {"id": "chatcmpl-sim", "object": "chat.completion.chunk", "created": 0, "model": model,
             "system_fingerprint": None,
             "choices": [{"index": 0, "delta": delta, "logprobs": None, "finish_reason": finish}], **extra}
        return b"data: " + json.dumps(c).encode() + b"\n\n"

    # like the real API: "" for a text reply (an empty one too), null for a reply with only tool calls
    out = [chunk({"role": "assistant", "content": None if tool_calls and not content else "", "refusal": None})]
    out += [chunk({"content": part}) for part in _split(content or "")]
    for i, c in enumerate(tool_calls):
        out.append(chunk({"tool_calls": [{"index": i, "id": c["id"], "type": "function",
                                          "function": {"name": c["name"], "arguments": ""}}]}))
        out += [chunk({"tool_calls": [{"index": i, "function": {"arguments": part}}]})
                for part in _split(c["arguments"])]
    # With stream_options.include_usage the real API adds `usage: null` to every chunk and sends
    # usage in one extra chunk with no choices; without it there is no usage at all.
    out.append(chunk({}, "tool_calls" if tool_calls else "stop"))
    if include_usage:
        last = {"id": "chatcmpl-sim", "object": "chat.completion.chunk", "created": 0, "model": model,
                "system_fingerprint": None, "choices": [],
                "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}}
        out.append(b"data: " + json.dumps(last).encode() + b"\n\n")
    return out + [b"data: [DONE]\n\n"]
