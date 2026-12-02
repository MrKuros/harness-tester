"""Model API wire formats, discovered automatically.

Each module in this package fakes one model API and defines:

    NAME: str
    matches(method, path) -> bool          # path has no query string or trailing slash
    parse(body) -> (messages, stream)       # normalized messages; ValueError if invalid,
                                            # NotImplementedError if valid but not faked yet
    render(content, tool_calls, model) -> dict                 # non-streaming response body
    render_stream(content, tool_calls, model) -> list[bytes]   # optional: SSE chunks
    error(status, message) -> dict          # error body in this API's shape

Normalized message: {"role": "system"|"user"|"assistant"|"tool", "content": str | None,
"tool_calls": [{"id", "name", "arguments": str}] (assistant), "tool_call_id": str (tool)}.
`tool_calls` passed to render are [{"id", "name", "arguments": str}]; arguments may be
malformed JSON on purpose.
"""

import importlib
import pkgutil

FORMATS = [importlib.import_module(f"{__name__}.{m.name}") for m in pkgutil.iter_modules(__path__)]
