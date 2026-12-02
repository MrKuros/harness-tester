"""Fake MCP server (Streamable HTTP, JSON responses) exposing the scenario's tools.

One POST endpoint speaks both eras of the spec:
- 2026-07-28 (stateless): `server/discover`; every request carries its protocol
  version in `params._meta`, mirrored into `MCP-Protocol-Version`, `Mcp-Method`
  and `Mcp-Name` headers, which are validated.
- 2024-11-05 .. 2025-11-25: `initialize` + `notifications/initialized`. No
  `Mcp-Session-Id` is issued (optional in those revisions), so replays match.

`tools/call` goes through `world.call`, so MCP tools get the same fault points
as HTTP tools. MCP has no idempotency header: the key travels in
`params._meta["idempotency_key"]`. A tool failure is a `CallToolResult` with
`isError: true`; a lost ack or kill drops the connection without a response.
"""

import base64
import json

NAME = "mcp"
MODERN = "2026-07-28"
HANDSHAKE = ("2024-11-05", "2025-03-26", "2025-06-18", "2025-11-25")
VERSION_KEY = "io.modelcontextprotocol/protocolVersion"
KEY = "idempotency_key"
SERVER_INFO = {"name": "harness-tester", "version": "0"}
CAPABILITIES = {"tools": {}}
HTTP_STATUS = {-32700: 400, -32600: 400, -32602: 400, -32020: 400, -32022: 400, -32601: 404}


def handle(sim, scenario, world, method: str, headers, body):
    if method != "POST":  # no standalone SSE stream (GET), no sessions to end (DELETE)
        return 405, None, {"Allow": "POST"}
    if not isinstance(body, dict):  # core leaves unparseable JSON as a str
        return _error(None, -32700 if isinstance(body, str) or body is None else -32600, "expected one JSON-RPC message")
    rid, rpc, params = body.get("id"), body.get("method"), body.get("params", {})
    if body.get("jsonrpc") != "2.0" or not isinstance(rpc, str) or not isinstance(params, dict):
        return _error(rid, -32600, "invalid JSON-RPC request")
    if "id" not in body:  # notification, e.g. notifications/initialized
        return 202, None
    meta = params.get("_meta") if isinstance(params.get("_meta"), dict) else {}
    version = meta.get(VERSION_KEY)
    if version is not None:
        if version != MODERN:
            return _error(rid, -32022, f"unsupported protocol version {version!r}",
                          {"supported": [MODERN, *HANDSHAKE], "requested": version})
        if mismatch := _check_headers(headers, version, rpc, params):
            return _error(rid, -32020, mismatch)

    if rpc == "initialize":
        asked = params.get("protocolVersion")
        return _ok(rid, {"protocolVersion": asked if asked in HANDSHAKE else HANDSHAKE[-1],
                         "capabilities": CAPABILITIES, "serverInfo": SERVER_INFO})
    if rpc == "server/discover":
        return _ok(rid, {"supportedVersions": [MODERN, *HANDSHAKE], "capabilities": CAPABILITIES,
                         "cacheScope": "public", "ttlMs": 0})
    if rpc == "ping":
        return _ok(rid, {})
    if rpc == "tools/list":
        tools = [{"name": t["name"], "description": t["description"], "inputSchema": t["input_schema"]}
                 for t in scenario.TOOLS]
        return _ok(rid, {"tools": tools, "cacheScope": "public", "ttlMs": 0})
    if rpc == "tools/call":
        name, key = params.get("name"), meta.get(KEY)
        if not isinstance(name, str) or name not in {t["name"] for t in scenario.TOOLS}:
            return _error(rid, -32602, f"unknown tool {name!r}")
        if key is not None and not isinstance(key, str):
            return _error(rid, -32602, f"_meta.{KEY} must be a string")
        out = world.call(name, params.get("arguments"), key)
        if out is None:  # lost ack or killed harness: drop the connection
            return None
        status, result = out
        if status == 200:
            return _ok(rid, {"content": [_text(result)], "structuredContent": result, "isError": False})
        return _ok(rid, {"content": [_text({"status": status, **result})], "isError": True})
    return _error(rid, -32601, f"method not found: {rpc}")


def _check_headers(headers, version, rpc, params) -> str | None:
    expected = {"MCP-Protocol-Version": version, "Mcp-Method": rpc}
    if rpc == "tools/call":
        expected["Mcp-Name"] = params.get("name")
    for name, want in expected.items():
        got = headers.get(name)
        if got and got.startswith("=?base64?") and got.endswith("?="):
            try:
                got = base64.b64decode(got[9:-2], validate=True).decode()
            except ValueError:  # bad base64 or UTF-8
                return f"header {name} has an invalid base64 value"
        if got != want:
            return f"header {name} is {got!r}, body says {want!r}"
    return None


def _text(value) -> dict:
    return {"type": "text", "text": json.dumps(value)}


def _ok(rid, result: dict):
    # resultType is required from 2026-07-28 on; older clients ignore it.
    return 200, {"jsonrpc": "2.0", "id": rid, "result": {"resultType": "complete", **result,
                                                          "_meta": {"io.modelcontextprotocol/serverInfo": SERVER_INFO}}}


def _error(rid, code: int, message: str, data=None):
    error = {"code": code, "message": message, **({"data": data} if data is not None else {})}
    return HTTP_STATUS.get(code, 200), {"jsonrpc": "2.0", "id": rid, "error": error}
