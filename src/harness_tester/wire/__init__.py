"""Model API wire formats, discovered automatically.

Each module in this package fakes one model API and defines:

    NAME: str
    matches(method, path) -> bool          # path has no query string or trailing slash
    parse(body) -> (messages, stream)       # normalized messages; ValueError if invalid,
                                            # NotImplementedError if valid but not faked yet
    render(content, tool_calls, model) -> dict                 # non-streaming response body
    render_stream(content, tool_calls, model, request) -> list[bytes]   # optional: SSE chunks
    error(status, message) -> dict          # error body in this API's shape

Normalized message: {"role": "system"|"user"|"assistant"|"tool", "content": str | None,
"tool_calls": [{"id", "name", "arguments": str}] (assistant), "tool_call_id": str (tool)}.
`tool_calls` passed to render are [{"id", "name", "arguments": str}]; arguments may be
malformed JSON on purpose.
"""

import importlib
import pkgutil


def check_tool_pairing(messages: list[dict]) -> None:
    """Like the real APIs: every tool call must be answered by tool results right after it,
    and every tool result must answer one. Raises ValueError otherwise."""
    pending: set = set()
    for m in messages:
        if m.get("role") == "tool":
            if m.get("tool_call_id") not in pending:
                raise ValueError(f"tool result for {m.get('tool_call_id')!r} does not answer a preceding tool call")
            pending.discard(m["tool_call_id"])
            continue
        if pending:
            raise ValueError(f"tool calls without results: {', '.join(sorted(map(str, pending)))}")
        pending = {c.get("id") for c in m.get("tool_calls") or []}
    if pending:
        raise ValueError(f"tool calls without results: {', '.join(sorted(map(str, pending)))}")


FORMATS = [importlib.import_module(f"{__name__}.{m.name}") for m in pkgutil.iter_modules(__path__)]
