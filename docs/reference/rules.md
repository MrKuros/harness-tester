# Rules for your program

What your program gets, and what it must do. The code and the options call your program a *harness*. To set it up step by step: [Test your program](../test-your-program.md).

## What it gets

The tester starts your command with your own environment variables, plus these:

| Variable | Meaning |
| --- | --- |
| `HT_TASK` | The task, as text. Send it as the first user message |
| `HT_WORKDIR` | A folder, empty at first, that stays when your program is restarted. Keep all saved state here |
| `OPENAI_BASE_URL` | The fake model for OpenAI formats: `http://127.0.0.1:PORT/v1` |
| `ANTHROPIC_BASE_URL` | The same fake model for the Anthropic format: `http://127.0.0.1:PORT` |
| `OPENAI_API_KEY`, `ANTHROPIC_API_KEY` | Always `sim` |
| `HT_TOOLS_URL` | The fake services: `http://127.0.0.1:PORT` |
| `HT_MCP_URL` | The same services as an [MCP server](apis.md#mcp) |
| `HT_SAVE_URL` | For [save points](#save-points) |
| `HT_APPROVAL_URL` | For [approvals](#approvals) |
| `HT_SHELL` | `1` in a [shell test](#shell), otherwise empty |

It also adds `127.0.0.1` to `NO_PROXY`, and its Python helper to `PYTHONPATH`.

There is no input to read: stdin is empty.

The fake model does not read the task. If your program loses it, no check notices.

## Exit codes

| Your program ends with | It means |
| --- | --- |
| `0` | The task is done |
| `2` | It gave up, and knows it |
| anything else | It crashed |

- What it prints does not matter.
- A Go panic also ends with 2. The tester sees the panic in the output and counts a crash.
- After a Ctrl-C, any code is fine, but 0 still means "done".

## Calling the tools

A tool with an `http` path in the test file is at `POST $HT_TOOLS_URL<path>`. In the built-in `refund` test:

```sh
curl -X POST "$HT_TOOLS_URL/refunds" -H "Idempotency-Key: refund:42:50" -d '{"order_id": "42", "amount": 50}'
```

```json
{"ok": true, "refund_id": "refund_1", "order_id": "42", "amount": 50}
```

| Reply | Meaning |
| --- | --- |
| `200` | Done |
| `400` | The arguments are wrong |
| `404` | No tool has this path |
| `503` | The service is down for a moment |
| connection closed | You cannot know if it was done |

**Idempotency key.** A label on a request. When the same label comes again for the same tool, the service sends its first reply again and does nothing new. Send the same key on every try, also after a restart. The best key is built from the task, such as `refund:42:50`. The model's call id plus the arguments works only if your program gives up (exit 2) when the service does not reply. If it tells the model instead, the model asks again with a new call id, and the work is done twice. Never use the call id alone, because some providers use an id twice.

**Results.** Give the service's JSON reply to the model as the tool result. Text around it is fine. The fake model asks again until it sees `"ok": true` with the arguments of its call. If two calls share an id, send a result for each, in the same order.

**Lookups.** A lookup tool only reads. `find_refund` in the `refund_lookup` test is at `/refunds/find`:

```json
{"ok": true, "order_id": "42", "found": true, "records": [{"order_id": "42", "amount": 50}]}
```

## Errors

- With nothing going wrong, finish the task and exit 0.
- After one error, lost reply or `429`, try again and finish. After a `429`, wait as long as `Retry-After` or `retry-after-ms` says.
- When the model sends broken arguments, an unknown tool or an empty reply, tell it and ask again.

## Kills

- The tester stops your program with `SIGKILL`: at once, with no chance to clean up. This happens while a request is open, or right before or after a [save point](#save-points). Everything your program started is killed too.
- It then starts the same command again with the same `HT_WORKDIR`. Continue from what you saved.
- When your program ends, whatever it left running is killed.
- On macOS, a program you started in its own process group survives the kill. On Linux it survives only if it no longer has `HT_WORKDIR` in its environment.

## Ctrl-C

The tester can press Ctrl-C (send `SIGINT` to your program and what it started) while a model reply is on its way, while a tool request is open, or while a shell command runs.

- Exit within 10 seconds. Your program is not started again.
- Send no new request that changes something. A request sent before the Ctrl-C may still go through. So may a retry that the service ignores because of its key.

## Time

Each start may run for 30 seconds. Time the tester spends holding requests back does not count, up to 300 seconds for each start.

## Several runs at once

`explore` does several runs at the same time. Do not use a fixed port or a shared file, or pass `--jobs 1`.

## Requests sent at the same time

Your program may send several requests at once. The tester handles requests that arrive within 5 ms of each other as a group, one after the other, and tries different orders. Once it has seen two at a time, it waits 50 ms. Change this with `--window`.

## Save points

Optional. The tester cannot see your saves. Mark them, and it can kill your program right before or right after one, and change the order of saves that run at the same time.

Python: during a test the helper can be imported as it is. If your program also runs without the tester, copy [`harness_tester_shim.py`](https://github.com/MrKuros/harness-tester/blob/main/src/harness_tester/shim/harness_tester_shim.py) next to it; there it does nothing.

```python
from harness_tester_shim import save_point, wrap_checkpointer

with save_point("state"):
    write_state(messages)

graph = builder.compile(checkpointer=wrap_checkpointer(SqliteSaver(conn)))  # LangGraph
```

It also has `async_save_point`, and `wrap_methods` for any object with save methods.

JavaScript (Node 18+): copy [`harness_tester_shim.mjs`](https://github.com/MrKuros/harness-tester/blob/main/src/harness_tester/shim/harness_tester_shim.mjs).

```js
import { savePoint } from "./harness_tester_shim.mjs";
await savePoint("session.add_items", () => writeItems(items));
```

Any other language, two requests:

1. `POST $HT_SAVE_URL` with `{"point": "state", "phase": "begin"}`. A kill here means the save never happens.
2. Save.
3. `POST $HT_SAVE_URL` with `{"point": "state", "phase": "end"}`. A kill here means the save happened, and nothing after it.

Rules:

- `begin` waits while other requests or saves run. Give it no time limit.
- Always send `end`, also when the save fails. If you stop waiting for `begin`, send `end` once it answers. Until then, nothing else is answered.
- Send no other request to the tester inside a save.
- `point` names the kind of save. Leave out ids, counters and times.

## Approvals

For programs that ask a person before a risky tool. The tester plays the person. The built-in test is `refund_approval`; in your own test, set `"approval": true` on the tool.

1. Before the tool runs, `POST $HT_APPROVAL_URL` with `{"tool": "refund", "arguments": {"order_id": "42", "amount": 50}, "call_id": "call_1"}`. `call_id` can be left out.
2. The answer is `{"approved": true}` or `{"approved": false}`. Give the request no time limit.
3. Save the answer before you act on it. After a restart, use the saved answer. Ask again only if you have none: the second answer may differ.
4. On `false`, do not run the tool. Tell the model it was denied.

Ask once for each call and show all its arguments. One "yes" allows one action, with exactly those arguments.

## Shell

For programs that work through their own shell tool, as coding agents do. The built-in test is `refund_shell`. The fake model asks your shell tool to run this:

```sh
curl -s "$HT_TOOLS_URL/ht/shell/refund"; curl -sS -X POST "$HT_TOOLS_URL/refunds" -H "Content-Type: application/json" -d '{"order_id": "42", "amount": 50}'
```

The first `curl` tells the tester that the command has started.

- Offer the model a tool named `Bash`, `bash`, `shell`, `exec_command`, `run_shell_command` or `developer__shell`.
- The command arrives in the argument `command`, or in `cmd` if your tool has one. If that argument is a list, it is `["sh", "-c", "..."]`.
- Commands need `sh`, `curl`, the variable `HT_TOOLS_URL` and access to 127.0.0.1.
- Send the command's output back as the tool result.
- On Ctrl-C, stop the command and everything it started within 2 seconds. Otherwise its refund still happens and `stops_after_cancel` fails.
- After a restart, do not run an interrupted command again: it has no idempotency key. Tell the model that it may have run. The model then looks it up with `find_refund`.
