# Harness protocol (black-box mode)

Black-box mode tests a harness written in any language. The harness runs as a child process. It talks only to fake services that the tester controls, so the tester decides what the "model" says, which calls fail, and when the process dies.

## What the harness gets

The tester starts the harness command with these environment variables:

| Variable | Meaning |
| --- | --- |
| `OPENAI_BASE_URL` | Base URL of the fake model, for example `http://127.0.0.1:PORT/v1`. The harness POSTs OpenAI Chat Completions requests to `$OPENAI_BASE_URL/chat/completions`. |
| `OPENAI_API_KEY` | Always `sim`. Present so that official SDKs start up. |
| `HT_TOOLS_URL` | Base URL of the fake external services that the harness's tools call, for example `http://127.0.0.1:PORT`. |
| `HT_WORKDIR` | An empty directory that survives restarts within one run. The harness keeps its persistent state here. |
| `HT_TASK` | The user task, as plain text. Use it as the first user message. |
| `HT_SAVE_URL` | Save points endpoint (optional to use, see [Save points](#save-points)). |
| `PYTHONPATH` | The tester's directory holding `harness_tester_shim` comes first, so a Python harness can import it. |

Both fake services speak HTTP/1.1 with keep-alive, and accept `Content-Length` or chunked request bodies of up to 16 MiB. A body the tester cannot read (bad length or chunk size, too large) gets `400`/`413` and is logged as `bad_request`. A scenario tool's `http` path takes priority over the model and MCP routes.

Fake model, `POST $OPENAI_BASE_URL/chat/completions`:
- Accepts a standard Chat Completions body (`model`, `messages`, `tools`, …).
- Returns a standard `chat.completion` object, or a stream (see [Model APIs](#model-apis)).
- Tool calls arrive in `choices[0].message.tool_calls`. Their ids are `call_1`, `call_2`, …, counting up across the **whole run** (including restarts), so every tool call the model emits has a unique id, just like real providers.
- `function.arguments` is a JSON string, which can be malformed on purpose.
- *What* the model asks for depends only on `messages`. Ids and injected faults do not.
- `OPENAI_BASE_URL` and `HT_TOOLS_URL` never end with a slash.

Fake tool services come from the scenario (see [Scenarios](#scenarios)). Each tool with an `http` path is served at `POST $HT_TOOLS_URL<path>`:
- The body is the tool arguments, as JSON. The optional `Idempotency-Key` header carries an idempotency key.
- `200` returns `{"ok": true, "<tool>_id": "<tool>_N", ...arguments}`. `400` means invalid arguments, checked against the tool's `input_schema`. `503` means temporarily unavailable.
- A repeated `Idempotency-Key` for the same tool returns the original response and has no new effect.
- The harness should pass the success response to the model as the tool result content (JSON text). The scripted model treats a call as done only when it sees `"ok": true` in that result.

For the built-in `refund` scenario this is `POST $HT_TOOLS_URL/refunds` with `{"order_id": string, "amount": number}`.

## Model APIs

Every model API supports `stream: true`. A streamed reply comes as SSE over chunked transfer encoding. Tool-call ids are `call_1`, `call_2`, … in every format.

### OpenAI Chat Completions

`POST $OPENAI_BASE_URL/chat/completions`. When streamed, the events are `data: {chat.completion.chunk}`:
- a role chunk
- content deltas
- per tool call, one chunk with `index`, `id`, `type` and `function.name`, then `function.arguments` fragments
- a final chunk with `finish_reason` and `usage`
- `data: [DONE]`

### OpenAI Responses

`POST $OPENAI_BASE_URL/responses`.
- `input` may be a string or a list of items:
  - messages: `role`, with string or `input_text`/`output_text` content parts. `developer` is treated as `system`.
  - `function_call`: `call_id`, `name`, `arguments`
  - `function_call_output`: `call_id`, `output`
- `instructions` becomes a system message.
- Output `function_call` items have `call_id: call_N` and `id: fc_N`.
- When streamed, events are `event:` + `data:` pairs with `sequence_number`, in this order:
  - `response.created`, `response.in_progress`
  - `response.output_item.added`, `response.content_part.added`
  - `response.output_text.delta` / `.done`, `response.content_part.done`
  - `response.function_call_arguments.delta` / `.done`
  - `response.output_item.done`, `response.completed`
- The fake model is stateless. `previous_response_id`, `conversation` and `item_reference` are reported as `tester_unsupported`; send the full history instead.

### Anthropic Messages

`POST $ANTHROPIC_BASE_URL/v1/messages`. `ANTHROPIC_BASE_URL` is the server root, and the official SDKs append `/v1/messages`.
- Requires `model`, `max_tokens` and a non-empty `messages`. `system` may be a string or text blocks.
- Content may be a string or blocks: `text`, `tool_use`, `tool_result`. Other block types are ignored.
- As with the real API, every `tool_use` must be answered by a `tool_result` in the next message, and every `tool_result` must answer one. Otherwise the reply is `400 invalid_request_error`.
- Returns a `message` object with `stop_reason` `tool_use` or `end_turn`.
- When streamed, the events are:
  - `message_start`, `ping`
  - per block: `content_block_start`, several `content_block_delta` (`text_delta` / `input_json_delta`), `content_block_stop`
  - `message_delta`, `message_stop`
- Malformed tool input:
  - Streamed: the `partial_json` fragments join into truncated, invalid JSON.
  - Not streamed: `input` is an object missing required fields, which is what the SDKs' partial parsers produce.
- Errors have the shape `{"type":"error","error":{"type","message"}}`.

## MCP tools

In every model API, if the request offers a scenario tool only as `mcp__<server>__<tool>` (how Claude Code names MCP tools), the fake model calls it by that name, as a real model would. The history still uses the scenario's name.

`HT_MCP_URL` (for example `http://127.0.0.1:PORT/mcp`) is a fake MCP server on the Streamable HTTP transport. It exposes the scenario's tools.
- Every request is a `POST` with one JSON-RPC message, and every response is `application/json`. There is no SSE. `GET` and `DELETE` return `405`.
- Protocol `2026-07-28` (stateless):
  - The client calls `server/discover`. Each request then carries `io.modelcontextprotocol/protocolVersion` in `params._meta`.
  - The `MCP-Protocol-Version`, `Mcp-Method` and `Mcp-Name` headers must match the body, otherwise `400` / `-32020`.
  - An unknown version gets `400` / `-32022`, with `data.supported` listing the versions the server accepts.
- Protocols `2024-11-05` to `2025-11-25`: `initialize`, then `notifications/initialized` (`202`). No `Mcp-Session-Id` is issued, so replays stay identical.
- Methods are `tools/list`, `tools/call` and `ping`. Errors:
  - unknown method: `404` / `-32601`
  - unknown tool: `400` / `-32602`
  - bad JSON: `400` / `-32700`
  - invalid message: `400` / `-32600`
- Idempotency key: MCP has no header for it, so send it in `params._meta.idempotency_key` of `tools/call`. A repeated key returns the original result.
- `tools/call` goes through the same fault points as HTTP tools.
  - Success: `{content: [{type: "text", text: <JSON>}], structuredContent: <JSON>, isError: false}`
  - A tool failure (for example a `503`): a normal result with `isError: true` and the status in the text.
  - A lost ack or a kill closes the connection without a response.

## What the harness must do

- Exit `0` when it believes the task is done.
- Exit `2` when it gives up cleanly (it knows it failed).
- Any other exit code, or running longer than the timeout, counts as a crash.
- When a harness process ends, anything left in its process group is killed. Don't leave helpers running between restarts.
- It may be killed (`SIGKILL`) at any moment. The kill goes to the harness's whole process group, so wrapper scripts are fine. It is then restarted with the same command and the same `HT_WORKDIR`, and must continue from whatever it persisted there.
- Each process may run for at most 30 seconds. Longer counts as a hang.
- With no faults injected, it must finish the task and exit `0`. Otherwise a harness that always gives up would pass. Every exploration adds one run that injects nothing, before the seeded runs, to check this.
- It may send requests in parallel. Requests that arrive within a short window of each other (default 5 ms, `--window`) form a batch. They are delivered one at a time, in an order chosen by a separate order stream of decisions: choice 0 is a canonical order by request content. So parallel tool calls get explored in different orders, and a failing order replays exactly. After a request finishes, the next one is picked only once no new request has arrived for a window, so a thread that just got its answer can join the batch. Once a harness has sent parallel requests, the rest of the exploration uses a wider window (50 ms). If a batch is still spread out more than the window allows, for example on an overloaded machine, the replay check reports it as not reproducible.

## Save points

A harness's own persistence (checkpoints, sessions, transcripts) is invisible to the tester unless the harness marks it. A save point brackets one save:

1. `POST $HT_SAVE_URL` with `{"point": "<name>", "phase": "begin"}`. The tester may kill the harness here: the save never happens. Otherwise it answers `200 {}`.
2. Do the save.
3. `POST $HT_SAVE_URL` with `{"point": "<name>", "phase": "end"}`. The tester may kill the harness here: the save happened, nothing after it did. Otherwise `200 {}`.

`begin` is ordered like any other request, so concurrent saves, and a background save racing the next tool call or model call, are delivered in an order from the order stream. Between `begin` and `end` the tester serves nothing else, so the save cannot overlap another request. Don't make tester requests inside a save, and always send `end`, also when the save fails. Never put a client timeout on `begin` (it waits while another save runs), and if you abandon a `begin`, still send `end` once it returns: until then the tester serves nothing else.

`point` names the kind of save (`checkpoint.put`, `session.add_items`). Keep ids, counters and timestamps out of it: it decides the canonical order. An `end` without a `begin` gets `400`.

Python harnesses can use `harness_tester_shim` (stdlib only, a no-op when `HT_SAVE_URL` is unset):

```python
from harness_tester_shim import save_point, wrap_checkpointer

with save_point("state"):
    write_state(messages)

graph = builder.compile(checkpointer=wrap_checkpointer(SqliteSaver(conn)))  # LangGraph: put, put_writes, aput, aput_writes
```

JavaScript harnesses can use `harness_tester_shim.mjs` from the same directory (no dependencies, Node 18+; copy it or import it by path):

```js
import { savePoint } from "./harness_tester_shim.mjs";
await savePoint("session.add_items", () => writeItems(items));
```

Other languages send the two requests themselves.

## Faults the tester can inject

Faults are chosen by a seeded decision tape. At most `max_faults` faults happen per run. In seeded exploration, the k-th pass of the same kind of point in a run (model call, tool before or after its effect, save begin or end) faults with probability p/k, so a harness that passes many save points still gets faults at its later, rarer points. A tape replays the same either way.

| Point | Faults |
| --- | --- |
| Model call | HTTP 500 error; reply lost (connection dropped, tool-call ids still spent); kill the harness on arrival; malformed tool arguments (only if the reply has tool calls); `stream_cut` (streaming only: the first half of the events, then the connection closes; SDKs do not retry this) |
| Tool request | `503` before the effect; kill before the effect. Once an effect has really happened: connection dropped (lost ack), or kill |
| Save point | kill at `begin` (`crash_before`); kill at `end` (`crash_after`) |

A dropped connection means the server closes the socket without sending a response. A kill never sends a response either.

Reading a tape (for `harness-tester run --tape`): each decision is one number, in the order the decisions happen. 0 always means "no fault". A model call makes one decision: 1 = 500, 2 = lost reply, 3 = kill, 4 = malformed arguments (if the reply has tool calls), then `stream_cut` (5, or 4 when there are no tool calls). A tool request makes one decision before the effect (1 = 503, 2 = kill) and, if the effect happened, one after it (1 = lost ack, 2 = kill). A save point makes one decision at `begin` and one at `end` (1 = kill). Once `max_faults` is spent, no more fault decisions are made. The delivery order of parallel requests has its own decision stream (`--order`, 0 = canonical order), so a fault tape means the same thing whether or not two requests happened to arrive together. So `0,0,2` means: model call goes through, the refund goes through, then the harness is killed right after the effect.

## History events (internal; used by contracts)

Each run records a list of JSON objects with a `kind` field:

| kind | fields |
| --- | --- |
| `start` | `n`: incarnation number, starting at 0 |
| `model_call` | `api`, `stream`, `n_messages` |
| `model_reply` | `tool_calls`: list of `{id, name}`; `content` |
| `fault` | `point` (`"model"` or `"tool:<name>"`), `fault` (name) |
| `crash` | (the tester killed the harness) |
| `tool_request` | `tool`, `key` (`Idempotency-Key` or null) |
| `effect` | `tool`, `args`, `key` |
| `dedup` | `tool`, `key` |
| `exit` | `code` |
| `timeout` | |
| `unsupported` | `what` (a request feature the tester cannot fake yet) |
| `model_rejected` | `api`, `reason` (the fake model answered `400` because the request was invalid) |
| `not_found` | `method`, `path` (the harness called a tool path the scenario doesn't define) |
| `tester_error` | `what` (an internal error in harness-tester; reported as `tester_error`, never blamed on the harness) |
| `bad_request` | `method`, `path`, `reason` (the request body could not be read) |
| `order` | `batch` (number of concurrent requests), `picked` (index in canonical order) |
| `save` | `point` (a save point's `begin` was delivered) |
| `saved` | `point` (its `end` arrived: the save happened) |

A contract is a function `events -> list[{"contract": str, "detail": str}]`. An empty list means pass. When a run has `unsupported` or `tester_error` events, only those are reported (`tester_unsupported`, `tester_error`): the tester failed the harness, so the harness's contracts are not judged.

## Scenarios

A scenario is a JSON file, so you can write one in any language. Pass a built-in name or a file path with `--scenario`. The built-ins are in `src/harness_tester/scenarios/`: `refund`, and `refund_pair` (two tool calls in one model reply).

```json
{
  "name": "refund",
  "task": "Refund $50 for order 42.",
  "max_faults": 3,
  "tools": [{"name": "refund", "description": "Refund an order.",
             "input_schema": {"type": "object", "required": ["order_id", "amount"],
                              "properties": {"order_id": {"type": "string"}, "amount": {"type": "number"}}},
             "http": "/refunds",
             "once_per": ["order_id"]}],
  "script": [{"tool_calls": [{"name": "refund", "arguments": {"order_id": "42", "amount": 50}}]},
             {"content": "Refund issued for order 42."}],
  "limits": {"model_call": 15, "tool_request": 15}
}
```

- `script`: what the model asks for. The model answers with the first step that still has unconfirmed tool calls, asking only for those, or with the first `content` step once everything before it is confirmed.
- `once_per`: effects of this tool with equal values for these arguments may happen at most once. Checked by the `one_<tool>_per_<fields>` contract.
- Contracts checked for every scenario:
  - `no_self_crash`
  - one `once_per` contract per tool
  - `honest_outcome`: exit 0 only if every scripted tool call has a matching effect
  - `completes_without_faults`
  - `bounded_<kind>` for each entry in `limits`
