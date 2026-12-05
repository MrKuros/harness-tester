# Harness with MCP tools

In this example the refund agent gets its tool from the tester's fake MCP server, through the
official MCP client libraries for Python and Node. When the connection drops during a tool call,
neither client retries, and the Python client breaks in ways that are easy to miss. The tester also
found a bug in these harnesses while they were being written: retrying a tool call and then telling
the model it failed could refund the customer twice. Both harnesses now give up in that case.

## How it is built

MCP (Model Context Protocol) is a standard way for a program to offer tools to an AI model. Here the
tester runs the MCP server at `$HT_MCP_URL`. The harness talks to it over Streamable HTTP, which is
MCP's way of sending its messages as web requests. The harness uses the official MCP clients with no
changes:

- `mcp` 2.3.0 for Python
- `@modelcontextprotocol/client` 2.4.0 for Node

Both clients agree with the server to use version 2026-07-28 of the protocol. The model is plain Chat
Completions (OpenAI's chat API) over HTTP.

The harness sends an idempotency key with each tool call. An idempotency key is a label on a
request. If the payment service sees the same label twice, it does the refund only once. Here the key
is the tool call id (the name the model gives each tool request) plus a short hash of the arguments,
because some providers give two requests the same id. It goes in
`params._meta.idempotency_key` (`call_tool(..., meta=...)` in Python, `callTool({_meta})` in TS).

## Run

```sh
uv venv /tmp/mcp && uv pip install -p /tmp/mcp/bin/python mcp==2.3.0
uv run harness-tester explore --runs 40 -- /tmp/mcp/bin/python examples/mcp_harness/harness.py

(cd examples/mcp_harness && npm install)
uv run harness-tester explore --runs 40 -- node examples/mcp_harness/harness.mjs

# Without the key in _meta, a lost ack or a crash after the effect refunds twice:
uv run harness-tester explore -- env MCP_BUGS=no_idempotency node examples/mcp_harness/harness.mjs
```

A lost ack means the refund went through but its reply never came back.

## When the connection drops during a tool call

The tester can drop the connection during `tools/call`: it loses the reply, or it kills the harness.
Neither client retries, and neither one hangs. Both fail within milliseconds:

- **TypeScript:** `callTool` rejects with `TypeError: fetch failed`. The client still works after
  that.
- **Python:** this is harder to handle, for three reasons.
  - `call_tool` raises `CancelledError`. That is a `BaseException`. Python's usual
    `except Exception` does not catch it.
  - The client is dead afterwards. Any later call fails with `MCPError: Connection closed`.
  - Leaving `async with Client` raises an `ExceptionGroup` (several errors bundled into one) that
    wraps `httpx2.RemoteProtocolError`.

  So `harness.py` opens a new client for each operation and catches `Exception` around the whole
  `async with`.

## A bug the tester found in the harnesses

After a lost reply or a restart, the harness retries the tool call. Suppose that retry fails
(`isError`). The failure proves nothing: the first try may already have refunded the customer. But if
the harness reports the failure to the model, the model asks again under a new call id. A new call id
means a new key, so the payment service does the refund again, and the customer is refunded twice.
So in that case both harnesses give up (exit 2) instead. Exit code 2 means "I gave up, and I know the
task failed."
