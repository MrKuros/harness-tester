# Harness with MCP tools

The refund agent again, but its tools come from the tester's fake MCP server (`$HT_MCP_URL`,
Streamable HTTP) through the official MCP clients, unmodified: `mcp` 2.3.0 for Python and
`@modelcontextprotocol/client` 2.4.0 for Node. Both negotiate the 2026-07-28 protocol. The model is
plain Chat Completions over HTTP. The idempotency key is the tool call id, sent as
`params._meta.idempotency_key` (`call_tool(..., meta=...)` in Python, `callTool({_meta})` in TS).

```sh
uv venv /tmp/mcp && uv pip install -p /tmp/mcp/bin/python mcp==2.3.0
uv run harness-tester explore --runs 40 -- /tmp/mcp/bin/python examples/mcp_harness/harness.py

(cd examples/mcp_harness && npm install)
uv run harness-tester explore --runs 40 -- node examples/mcp_harness/harness.mjs

# Without the key in _meta, a lost ack or a crash after the effect refunds twice:
uv run harness-tester explore -- env MCP_BUGS=no_idempotency node examples/mcp_harness/harness.mjs
```

When the server drops the connection during `tools/call` (lost ack, kill), neither client retries
or hangs; both fail within milliseconds:

- TypeScript: `callTool` rejects with `TypeError: fetch failed`. The client stays usable.
- Python: `call_tool` raises `CancelledError` (a `BaseException`, so `except Exception` misses it),
  the client is dead afterwards (`MCPError: Connection closed`), and leaving `async with Client`
  raises an `ExceptionGroup` wrapping `httpx2.RemoteProtocolError`. So `harness.py` opens one client
  per operation and catches `Exception` around the whole `async with`.

The tester found one more bug while these were written: after a lost response or a restart, a
retried call that then fails (`isError`) proves nothing, yet reporting it to the model makes the
model ask again under a new call id, i.e. a new key, and the refund happens twice. Both harnesses
give up (exit 2) in that case instead.
