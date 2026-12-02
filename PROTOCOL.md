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

Both fake services speak HTTP/1.1 with keep-alive, and accept `Content-Length` or chunked request bodies.

Fake model, `POST $OPENAI_BASE_URL/chat/completions`:
- Accepts a standard Chat Completions body (`model`, `messages`, `tools`, …).
- Returns a standard non-streaming `chat.completion` object. `stream: true` is not supported yet. It returns `400` and is reported as `tester_unsupported`, never as a pass.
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

## What the harness must do

- Exit `0` when it believes the task is done.
- Exit `2` when it gives up cleanly (it knows it failed).
- Any other exit code, or running longer than the timeout, counts as a crash.
- It may be killed (`SIGKILL`) at any moment. The kill goes to the harness's whole process group, so wrapper scripts are fine. It is then restarted with the same command and the same `HT_WORKDIR`, and must continue from whatever it persisted there.
- Each process may run for at most 30 seconds. Longer counts as a hang.
- With no faults injected, it must finish the task and exit `0`. Otherwise a harness that always gives up would pass.
- It may send requests in parallel. Requests that arrive within a short window of each other (default 5 ms, `--window`) form a batch. They are delivered one at a time, in an order chosen by the tape: choice 0 is a canonical order by request content. So parallel tool calls get explored in different orders, and a failing order replays exactly. If a batch is spread out more than the window allows, for example on an overloaded machine, the replay check reports it as not reproducible.

## Faults the tester can inject

Faults are chosen by a seeded decision tape. At most `max_faults` faults happen per run.

| Point | Faults |
| --- | --- |
| Model call | HTTP 500 error; reply lost (connection dropped, tool-call ids still spent); kill the harness on arrival; malformed `arguments` JSON (only if the reply has tool calls) |
| Tool request | `503` before the effect; kill before the effect. Once an effect has really happened: connection dropped (lost ack), or kill |

A dropped connection means the server closes the socket without sending a response. A kill never sends a response either.

## History events (internal; used by contracts)

Each run records a list of JSON objects with a `kind` field:

| kind | fields |
| --- | --- |
| `start` | `n`: incarnation number, starting at 0 |
| `model_call` | `n_messages` |
| `model_reply` | `tool_calls`: list of `{id, name}`; `content` |
| `fault` | `point` (`"model"` or `"tool:<name>"`), `fault` (name) |
| `crash` | (the tester killed the harness) |
| `tool_request` | `tool`, `key` (`Idempotency-Key` or null) |
| `effect` | `tool`, `args`, `key` |
| `dedup` | `tool`, `key` |
| `exit` | `code` |
| `timeout` | |
| `unsupported` | `what` (a request feature the tester cannot fake yet) |
| `order` | `batch` (number of concurrent requests), `picked` (index in canonical order) |

A contract is a function `events -> list[{"contract": str, "detail": str}]`. An empty list means pass.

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
