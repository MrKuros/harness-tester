# Model APIs and MCP

The fake model speaks three formats. All of them can stream (send the reply in small pieces) with `"stream": true`.

| API | Address |
| --- | --- |
| [OpenAI Chat Completions](#openai-chat-completions) | `POST $OPENAI_BASE_URL/chat/completions` |
| [OpenAI Responses](#openai-responses) | `POST $OPENAI_BASE_URL/responses` |
| [Anthropic Messages](#anthropic-messages) | `POST $ANTHROPIC_BASE_URL/v1/messages` |

The official SDKs read these variables and add the path themselves.

## What the fake model answers

It follows the test's [`script`](files.md#scenario-file). It asks for each call until the conversation holds a success for it, then gives the final text. It remembers nothing between requests, so send the whole conversation each time.

| Your request | The reply |
| --- | --- |
| Offers no tools, or `tool_choice` is `none` | The text `OK.`, or JSON if you ask for JSON. Meant for titles and summaries |
| Allows one call at a time (`parallel_tool_calls: false`, or Anthropic's `disable_parallel_tool_use`) | One call. The next one comes in the next reply |
| Offers tools and asks for JSON output | The test's `content`, which must then be a JSON object. If it is not, the run ends as [`tester_unsupported`](checks.md#tester_unsupported-tester_error) |
| Offers a tool only as `mcp__<server>__<tool>` | The call uses that name |

- Offer the test's tools in every request that should get on with the task.
- Call ids are `call_1`, `call_2` and so on. They keep counting after a restart.
- Every tool call needs a result right after it, and every result needs a call. Otherwise the reply is `400`, and the history shows `model_rejected`.
- A `429` comes with `Retry-After: 1` and `retry-after-ms: 100`. A request sent less than 80 ms after it gets another `429`.
- A request may be up to 16 MiB.

## OpenAI Chat Completions

Streamed pieces, in order:

1. the role
2. the text, in pieces
3. for each call: its `index`, `id` and name, then `arguments` in pieces
4. `finish_reason`
5. `usage`, only with `stream_options.include_usage`
6. `data: [DONE]`

When the tester breaks the arguments on purpose, `function.arguments` is JSON that stops half way.

## OpenAI Responses

- `input` is text or a list. The list can hold messages, `function_call`, `function_call_output` and `reasoning` (ignored). `developer` counts as `system`.
- `previous_response_id`, `conversation` and other kinds of input end the run as `tester_unsupported`.
- A tool inside a `namespace` tool, as Codex offers MCP tools, is called with its own name and the `namespace`: `"name": "refund", "namespace": "mcp__pay"`.

Streamed events, in order:

1. `response.created`, `response.in_progress`
2. for a text: `response.output_item.added`, `response.content_part.added`, `response.output_text.delta` and `.done`, `response.content_part.done`, `response.output_item.done`
3. for a call: `response.output_item.added`, `response.function_call_arguments.delta` and `.done`, `response.output_item.done`
4. `response.completed`

## Anthropic Messages

- `model`, `max_tokens` and `messages` are required.
- `text`, `tool_use` and `tool_result` blocks are read. Others are ignored.

Streamed events, in order:

1. `message_start`, `ping`
2. for each block: `content_block_start`, `content_block_delta` several times, `content_block_stop`
3. `message_delta`, `message_stop`

When the tester breaks the arguments on purpose, a streamed reply has JSON that stops half way. A reply that is not streamed has an `input` with fields missing.

## MCP

MCP is a standard way to offer tools to AI programs. The server at `HT_MCP_URL` offers the test's tools over the "Streamable HTTP" transport: one JSON message in each `POST`, one JSON reply. It does not stream; `GET` and `DELETE` get `405`.

| Protocol version | How to start |
| --- | --- |
| `2024-11-05`, `2025-03-26`, `2025-06-18`, `2025-11-25` | `initialize`, then `notifications/initialized`. There is no session id |
| `2026-07-28` | Put the version in `params._meta["io.modelcontextprotocol/protocolVersion"]`. The headers `MCP-Protocol-Version`, `Mcp-Method` and, for `tools/call`, `Mcp-Name` must match the body. `server/discover` lists the versions |

Methods: `tools/list`, `tools/call`, `ping`.

**Idempotency key**: MCP has no header for it. Send it in `params._meta.idempotency_key` of `tools/call`.

| `tools/call` ends with | You get |
| --- | --- |
| success | `isError: false`, with the service's JSON reply as text and in `structuredContent` |
| wrong arguments, or the service is down | `isError: true`, with the status in the text |
| a lost reply or a kill | the connection closes |

| Error | HTTP status and code |
| --- | --- |
| Bad JSON | `400`, `-32700` |
| Not a valid message | `400`, `-32600` |
| Unknown method | `404`, `-32601` |
| Unknown tool | `400`, `-32602` |
| Headers do not match the body | `400`, `-32020` |
| Unknown protocol version | `400`, `-32022`; `data.supported` lists the known ones |
