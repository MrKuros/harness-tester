"""OpenAI Chat Completions: POST .../chat/completions."""

from __future__ import annotations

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
    return messages, bool(body.get("stream"))


def error(status: int, message: str) -> dict:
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
