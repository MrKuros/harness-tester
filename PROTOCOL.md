# Harness protocol (black-box mode)

This file is the contract between harness-tester and your harness. A harness is the program around an AI model. It sends the conversation to the model, runs the tools the model asks for, saves progress, retries, and recovers after a crash. Read this file to make a harness in any language work with the tester.

In black-box mode, the tester does not look inside your harness. It runs your harness as a separate program (a child process). Your harness talks only to fake services that the tester controls. The tester pretends to be the AI model and the outside services. So the tester decides what the "model" says, which calls fail, and when your program dies.

## In short

To be tested, a harness must:

- Read its settings from environment variables (named values that a program gets from whoever starts it): where the fake model is, where the fake tools are, the task, and a folder for saved state.
- Send model requests to the fake model in a standard format (OpenAI Chat Completions, OpenAI Responses, or Anthropic Messages).
- Call tools by sending requests to the fake tool services (plain HTTP, or MCP).
- Keep everything it needs to resume in the folder `HT_WORKDIR`. The tester does several runs at once, so don't use a fixed port or a shared file (or pass `--jobs 1`): runs that share something can fail for no reason, or hide a real failure. The tester may kill it at any moment and start it again.
- Exit with code `0` when the task is done, or `2` when it gives up on purpose.
- Finish the task and exit `0` when nothing goes wrong.
- Optionally, mark its own saves as "save points", so the tester can also crash it around those saves.

The rest of this file gives the exact details.

## What the tester gives the harness

The tester starts your harness command with these environment variables:

| Variable | Meaning |
| --- | --- |
| `OPENAI_BASE_URL` | Base URL of the fake model (the start of the web address that all its paths are added to), for example `http://127.0.0.1:PORT/v1`. The harness sends OpenAI Chat Completions requests with `POST` to `$OPENAI_BASE_URL/chat/completions`. |
| `OPENAI_API_KEY` | Always `sim`. It is only there so that official SDKs (the libraries model providers publish) start up. |
| `ANTHROPIC_BASE_URL` | Base URL of the same fake model for the Anthropic format, for example `http://127.0.0.1:PORT`. See [Anthropic Messages](#anthropic-messages). |
| `ANTHROPIC_API_KEY` | Always `sim`, for the same reason as `OPENAI_API_KEY`. |
| `HT_MCP_URL` | Address of the fake MCP tool server, for example `http://127.0.0.1:PORT/mcp`. See [MCP tools](#mcp-tools). |
| `HT_TOOLS_URL` | Base URL of the fake outside services that the harness's tools call, for example `http://127.0.0.1:PORT`. |
| `HT_WORKDIR` | An empty folder. It stays in place when the harness is restarted during one run. The harness keeps its saved state here. |
| `HT_TASK` | The user's task, as plain text. Use it as the first user message. The scripted model does not read it, so a harness that loses the task still passes. |
| `HT_SAVE_URL` | The address for save points. Using it is optional. See [Save points](#save-points). |
| `HT_APPROVAL_URL` | The approval desk, where the harness asks a "human" before a tool that needs approval. See [Approvals](#approvals). |
| `HT_SHELL` | `1` in a shell scenario, otherwise empty. The harness should then offer the model its own shell tool. See [Shell scenarios](#shell-scenarios). |
| `NO_PROXY`, `no_proxy` | Your own value plus `127.0.0.1`, so a company proxy does not get the requests to the fake services. |
| `PYTHONPATH` | The tester's folder that holds `harness_tester_shim` comes first, so a Python harness can import it. |


### How the fake services talk

Both fake services speak HTTP/1.1 (the normal language of web requests) with keep-alive (one connection can carry many requests).

- They accept request bodies sent with a `Content-Length` header or in chunks (chunked encoding), up to 16 MiB (about 16 million bytes).
- If the tester cannot read a body (a wrong length, a wrong chunk size, or too large), it answers `400` or `413`. It logs this as `bad_request`.
- If a scenario tool's `http` path is the same as a model path or the MCP path, the tool wins.

### The fake model

`POST $OPENAI_BASE_URL/chat/completions`:

- It accepts a standard Chat Completions body (`model`, `messages`, `tools`, …).
- It returns a standard `chat.completion` object, or a stream. See [Model APIs](#model-apis).
- Tool calls arrive in `choices[0].message.tool_calls`.
- Tool call ids are `call_1`, `call_2`, … The count goes up across the **whole run**, including restarts. So every tool call the model makes has its own id, just like with real providers. The one exception is the `reuse_id` fault (see [Faults](#faults-the-tester-can-cause)): some OpenAI-compatible providers hand out the same id twice, so the tester does too.
- `function.arguments` is a JSON string (JSON is a common text format for data). Sometimes the tester breaks this string on purpose.
- *What* the model asks for depends on `messages`. Ids and injected faults do not change it. Three things in the request do:
  - It offers no tools (`tools` missing or empty, or `tool_choice` is `none`), as for a chat title or a summary: the answer is the text `OK.`, or JSON if it asks for that (the scenario's last `content` if it is JSON, else `{}`). So offer the scenario's tools in every request that should get on with the task.
  - It allows one tool call per reply (`parallel_tool_calls: false`, or Anthropic's `disable_parallel_tool_use`): the model asks for the next call in its next reply.
  - It offers tools and asks for JSON output (`response_format` and the like): the final answer is the scenario's `content`, so that must be a JSON object. If it is not, the run ends as `tester_unsupported`. Write your own scenario with JSON as its `content`.
- `OPENAI_BASE_URL` and `HT_TOOLS_URL` never end with a slash.

### The fake tool services

The scenario defines the fake tools (see [Scenarios](#scenarios)). Each tool with an `http` path is served at `POST $HT_TOOLS_URL<path>`.

- The request body is the tool's arguments, as JSON.
- The optional `Idempotency-Key` header carries an idempotency key. An idempotency key is a label on a request, so that sending it twice has the same result as sending it once.
- `200` means success. The body is `{"ok": true, "<tool>_id": "<tool>_N", ...arguments}`.
- `400` means the arguments are invalid. The tester checks them against the tool's `input_schema`.
- `503` means the service is down for now.
- If the same `Idempotency-Key` comes again for the same tool, the tester returns the first response again. Nothing new happens.
- The harness should give the success response to the model as the tool result (as JSON text; a short text header before it is fine, and so is a whole MCP result). The scripted model counts a call as done only when it sees `"ok": true` in that result, and the arguments the response repeats are the call's own. A success for other arguments is another call's result: the model asks again, and the `results_match_calls` check fails.
- When two calls share an id, send a result for each, in call order (one result for the id is accepted too). Don't keep track of finished calls by id alone; count results instead.
- Don't build an idempotency key from the tool call id alone: if the provider reuses an id, the service answers the second call with the first call's result. Add the arguments (for example `<call id>:<hash of the arguments>`), or use a key from the task itself (`refund:<order>:<amount>`).

Example: in the built-in `refund` scenario, the tool is `POST $HT_TOOLS_URL/refunds` with the body `{"order_id": string, "amount": number}`.

A lookup tool (`"lookup_for": "<tool>"` in the scenario) is read-only. It never takes effect and gets no fault after it. It answers `{"ok": true, ...arguments, "found": true|false, "records": [...]}`, where `records` holds the arguments of every earlier effect of that tool that matches the lookup's arguments. Only the arguments in the lookup's input schema are compared; others are ignored. In `refund_lookup`, `find_refund` is `POST $HT_TOOLS_URL/refunds/find` with `{"order_id": string}`.

## Model APIs

Every model API supports `stream: true`. Streaming means the reply comes in small pieces as it is made, instead of all at once. A streamed reply uses SSE (server-sent events: a simple text format where each piece is a line starting with `data:`), sent with chunked transfer encoding. In every format, tool call ids are `call_1`, `call_2`, …

### OpenAI Chat Completions

`POST $OPENAI_BASE_URL/chat/completions`. When streamed, each event is `data: {chat.completion.chunk}`. They come in this order:

- a role chunk
- content deltas (pieces of the text)
- for each tool call: one chunk with `index`, `id`, `type` and `function.name`, then pieces of `function.arguments`
- a final chunk with `finish_reason` and `usage`
- `data: [DONE]`

### OpenAI Responses

`POST $OPENAI_BASE_URL/responses`.

- `input` can be a string or a list of items:
  - messages: a `role`, with string content or `input_text`/`output_text` content parts. The tester treats `developer` as `system`.
  - `function_call`: `call_id`, `name`, `arguments`
  - `function_call_output`: `call_id`, `output`
- `instructions` becomes a system message.
- Output `function_call` items have `call_id: call_N` and `id: fc_N`.
- A tool may be offered inside a `namespace` tool (`{"type": "namespace", "name": "mcp__pay", "tools": [...]}`, as Codex offers MCP tools). It counts as `mcp__pay__refund`, and the call comes back as `name: "refund"`, `namespace: "mcp__pay"`.
- When streamed, each event is an `event:` line plus a `data:` line, with a `sequence_number`. They come in this order:
  - `response.created`, `response.in_progress`
  - `response.output_item.added`, `response.content_part.added`
  - `response.output_text.delta` / `.done`, `response.content_part.done`
  - `response.function_call_arguments.delta` / `.done`
  - `response.output_item.done`, `response.completed`
- The fake model is stateless: it does not remember earlier requests. So `previous_response_id`, `conversation` and `item_reference` are reported as `tester_unsupported`. Send the full history in every request instead.

### Anthropic Messages

`POST $ANTHROPIC_BASE_URL/v1/messages`. `ANTHROPIC_BASE_URL` is the server root. The official SDKs add `/v1/messages` themselves.

- The request must have `model`, `max_tokens` and a `messages` list that is not empty. `system` can be a string or text blocks. A message with role `system` and no content (Claude Code sends one to carry settings) is ignored.
- Content can be a string or blocks: `text`, `tool_use`, `tool_result`. Other block types are ignored.
- The rules match the real API. Every `tool_use` must be answered by a `tool_result` in the next message. Every `tool_result` must answer a `tool_use`. If not, the reply is `400 invalid_request_error`.
- It returns a `message` object with `stop_reason` set to `tool_use` or `end_turn`.
- When streamed, the events come in this order:
  - `message_start`, `ping`
  - for each block: `content_block_start`, several `content_block_delta` (`text_delta` / `input_json_delta`), `content_block_stop`
  - `message_delta`, `message_stop`
- When the tester breaks the tool input on purpose:
  - Streamed: the `partial_json` pieces join into cut-off JSON that is not valid.
  - Not streamed: `input` is an object with required fields missing. This is what the SDKs' partial parsers produce.
- Errors look like `{"type":"error","error":{"type","message"}}`.

## MCP tools

MCP (Model Context Protocol) is a standard way for a program to offer tools to an AI model.

Tool names: in every model API, a request may offer a scenario tool only under the name `mcp__<server>__<tool>`. This is how Claude Code names MCP tools. In that case the fake model calls the tool by that name, as a real model would. The history still uses the scenario's name.

The server: `HT_MCP_URL` (for example `http://127.0.0.1:PORT/mcp`) is a fake MCP server. It uses the Streamable HTTP transport (MCP sent over plain HTTP requests). It offers the scenario's tools.

- Every request is a `POST` with one JSON-RPC message. (JSON-RPC is a small standard for calling a function by sending JSON.) Every response is `application/json`. There is no SSE. `GET` and `DELETE` return `405`.
- Protocol `2026-07-28` (stateless):
  - The client calls `server/discover` first. After that, each request carries `io.modelcontextprotocol/protocolVersion` in `params._meta`.
  - The `MCP-Protocol-Version`, `Mcp-Method` and `Mcp-Name` headers must match the body. If not, the answer is `400` / `-32020`.
  - An unknown version gets `400` / `-32022`. Its `data.supported` lists the versions the server accepts.
- Protocols `2024-11-05` to `2025-11-25`: the client calls `initialize`, then sends `notifications/initialized` (answered with `202`). The server gives out no `Mcp-Session-Id`, so a replayed run looks exactly the same.
- The methods are `tools/list`, `tools/call` and `ping`. Errors:
  - unknown method: `404` / `-32601`
  - unknown tool: `400` / `-32602`
  - bad JSON: `400` / `-32700`
  - invalid message: `400` / `-32600`
- Idempotency key: MCP has no header for it. Send it in `params._meta.idempotency_key` of `tools/call`. If the same key comes again, you get the first result again.
- `tools/call` can get the same faults as HTTP tools:
  - Success: `{content: [{type: "text", text: <JSON>}], structuredContent: <JSON>, isError: false}`
  - A tool failure (for example a `503`): a normal result with `isError: true` and the status in the text.
  - A lost ack (the reply never arrives) or a kill: the connection closes with no response.

## Shell scenarios

A coding agent does most of its work through a shell tool. In a scenario with `"shell": true` (built in: `refund_shell`), the fake model does not call `refund` by name. It asks the harness's own shell tool to run a command that calls the same fake service:

```sh
curl -s "$HT_TOOLS_URL/ht/shell/refund"; curl -sS -X POST "$HT_TOOLS_URL/refunds" -H "Content-Type: application/json" -d '{"order_id": "42", "amount": 50}'
```

- The tester sets `HT_SHELL=1`, so one harness command can serve both kinds of scenario.
- The harness offers a tool named `Bash`, `bash`, `shell`, `exec_command`, `run_shell_command` or `developer__shell`. The command goes in its `command` argument (`cmd`, if the tool's schema has one), as `["sh", "-c", "..."]` if the schema asks for an array. If a request offers no such tool, the history shows `no_shell_tool`. If no request in the run offers one, the run ends as `tester_unsupported`.
- Commands need `sh`, `curl`, the variable `HT_TOOLS_URL`, and access to 127.0.0.1.
- The command's output is the tool result. The tester finds the service's JSON reply inside it: text around it is fine, and so is a JSON object that holds the output as a string.
- A shell command carries no idempotency key. So don't run an interrupted command again after a restart. Tell the model it was interrupted and may have run. `refund_shell` has a lookup (`find_refund`, also through `curl`), so the model checks before it asks again.
- The first `curl` tells the tester that the command is running. The tester can press Ctrl-C at that moment. It then holds the command for 2 seconds. A harness that stops the command in that time passes. If the command lives on (the tester waits up to 2 more seconds to see), its refund arrives after the Ctrl-C and `stops_after_cancel` fails, even if the harness itself has already exited.
- Limit: the tester does not kill the harness at that moment. When it does kill the harness, the running command is killed too. The exception is a command in a process group of its own that the kill cannot find (on macOS, or without `HT_WORKDIR` in its environment): whether it finishes before the restart is a race the tester does not control.

## Rules the harness must follow

Exit codes:

- Exit `0` when it believes the task is done.
- Exit `2` when it gives up cleanly (it knows it failed). A Go program that panics also exits with `2`; the tester sees the panic in its output and counts a crash.
- What it prints, to stdout or stderr, does not matter for the result. The end of it is shown when a check fails.
- Any other exit code counts as a crash. Running longer than the time limit also counts as a crash.
- After Ctrl-C (see below), any way of stopping is fine (for example `130`, death by `SIGINT`, or `1` from a CLI library), as long as an exit `0` is honest.

Crashes and restarts:

- The tester may kill the harness at any moment with `SIGKILL`. `SIGKILL` is a signal that stops a program at once. The program gets no chance to clean up.
- The kill goes to the harness's whole process group (the harness plus every program it started). So wrapper scripts are fine. On Linux it also reaches programs that left the group, such as a server started in a session of its own, as long as they still have `HT_WORKDIR` in their environment.
- After a kill, the tester starts the harness again with the same command and the same `HT_WORKDIR`. The harness must continue from whatever it saved there.
- When a harness process ends, the tester kills anything it left behind, in the same way. Don't leave helper programs running between restarts.

Ctrl-C:

- The tester may press Ctrl-C: it sends `SIGINT` (the signal a terminal sends on Ctrl-C) to the whole process group. It does this while the harness waits for a model reply, or as a tool request arrives.
- The reply or request that was already on its way still goes through. A refund requested before the Ctrl-C may still happen.
- After that, nothing new may happen in the outside world: no tool request sent after the Ctrl-C may take effect. A retry that the service ignores because of its idempotency key is fine.
- The harness must exit within 10 seconds of the Ctrl-C. It is not restarted.
- After a Ctrl-C, save points are not held: a `begin` is answered, but other requests may run before its `end`.
- The tester waits 50 ms after the Ctrl-C before it answers the request it interrupted, so the harness handles the signal first.
- The `stops_after_cancel` check covers this. Exploration tries each kind of Ctrl-C at least once (see below).

Time:

- Each process may run for at most 30 seconds. Longer counts as a hang. While one of its requests sits in a window the tester waits on purpose (to group parallel requests), the clock is paused, for up to 300 seconds in all.

With nothing going wrong:

- With no faults injected, the harness must finish the task and exit `0`. Otherwise, a harness that always gives up would pass.
- With one transient error and nothing else (a `500`, `429` or `503`, a lost or cut-off reply, a lost ack), it must still finish: retry once (after a `429`, wait as `Retry-After` says). Retry a tool request with the same idempotency key, so a request whose reply was lost does not take effect twice (`survives_one_error`).
- To check this, every exploration starts with one run that injects nothing. It records every fault that run could have hit (each fault at each point, such as `tool:refund:cancel`). Then it runs each of those faults once, alone, at its first chance. If the desk was reached, it also runs a kill right after each effect followed by a "no" (see [Approvals](#approvals)). Only then come the seeded runs. So every kind of fault the harness can reach is tried at least once.

Requests sent at the same time:

- The harness may send several requests in parallel.
- Requests that arrive close together form a batch. "Close together" means within a short window: 5 ms by default, set with `--window`.
- The tester delivers the requests of a batch one at a time. A separate stream of decisions, the order stream, picks the order. Choice 0 is the canonical order: a fixed order based on what the requests contain.
- This way, parallel tool calls get tried in different orders. And a failing order replays exactly.
- After a request finishes, the tester waits until no new request has arrived for one window. Only then does it pick the next one. This lets a thread that just got its answer join the batch.
- Once a harness has sent parallel requests, the rest of the exploration uses a wider window (50 ms).
- Sometimes a batch is still spread out more than the window allows, for example on an overloaded machine. Then the replay check reports the run as not reproducible.

## Save points

The tester cannot see your harness's own saves (checkpoints, sessions, transcripts) unless the harness marks them. A save point marks one save with a request before it and a request after it:

1. `POST $HT_SAVE_URL` with `{"point": "<name>", "phase": "begin"}`. The tester may kill the harness here. Then the save never happens. If not, the tester answers `200 {}`.
2. Do the save.
3. `POST $HT_SAVE_URL` with `{"point": "<name>", "phase": "end"}`. The tester may kill the harness here. Then the save happened, but nothing after it did. If not, the tester answers `200 {}`.

Where the tester may kill the harness:

```mermaid
sequenceDiagram
  participant H as Harness
  participant T as Tester
  H->>T: begin (point "state")
  Note over T: may kill here: the save never happens
  T-->>H: 200
  Note over H: writes its save
  H->>T: end (point "state")
  Note over T: may kill here: the save happened, nothing after it did
  T-->>H: 200
```

How `begin` is ordered:

- `begin` is ordered like any other request. So the order stream picks the order of saves that happen at the same time. It also picks the order of a background save that races the next tool call or model call.
- Between `begin` and `end`, the tester serves no other request. So the save cannot overlap another request.

Rules:

- Don't send requests to the tester inside a save.
- Always send `end`, even when the save fails.
- Never put a client timeout on `begin`. It waits while another save runs.
- If you stop waiting for a `begin`, still send `end` once `begin` returns. Until then, the tester serves nothing else.
- An `end` without a `begin` gets `400`.

The `point` name says what kind of save it is, for example `checkpoint.put` or `session.add_items`. Keep ids, counters and timestamps out of it, because the name decides the canonical order.

Python harnesses can use `harness_tester_shim`. It uses only the standard library. When `HT_SAVE_URL` is not set, it does nothing.

```python
from harness_tester_shim import save_point, wrap_checkpointer

with save_point("state"):
    write_state(messages)

graph = builder.compile(checkpointer=wrap_checkpointer(SqliteSaver(conn)))  # LangGraph: put, put_writes, aput, aput_writes
```

JavaScript harnesses can use `harness_tester_shim.mjs` from the same folder. It has no dependencies and needs Node 18+. Copy it, or import it by its path:

```js
import { savePoint } from "./harness_tester_shim.mjs";
await savePoint("session.add_items", () => writeItems(items));
```

Harnesses in other languages send the two requests themselves.

## Approvals

Some harnesses ask a human before they run a risky tool. The tester plays that human at the approval desk:

1. Before running the tool, `POST $HT_APPROVAL_URL` with `{"tool": "<name>", "arguments": {...}, "call_id": "<id, optional>"}`.
2. The answer is `200 {"approved": true}` or `200 {"approved": false}`. The tester may also kill the harness while it waits.
3. On `false`, don't run the tool. Tell the model it was denied, as the tool result.

Ask once for each call, and save the answer before you act on it. After a restart, use the saved answer; ask again only if no answer was saved (for example, you were killed while waiting). A second answer can differ from the first: if the first was "yes" and the refund already ran, a "no" can't undo it, and the model would be told the refund was denied when it went through. Don't put a client timeout on the request: a human may take a while.

In a scenario, a tool with `"approval": true` needs this. The `only_approved_effects` check then counts approvals: each real effect of that tool must use up one earlier "yes" for the same tool and the same arguments. These fail it: running the tool after a "no", using one "yes" for two effects (for example after a crash and restart), approving one set of arguments and running another, leaving an argument out of the question, asking after the effect, or never asking. The built-in scenario `refund_approval` is `refund` with this flag.

Exploration tries a "no" and a kill while waiting at least once, if a run without faults reaches the desk. It also tries a second, different answer: a "yes", a kill right after the tool's effect, then a "no" if the harness asks again.

```mermaid
sequenceDiagram
  participant H as Harness
  participant A as Approval desk
  participant S as Refund service
  H->>A: May I refund order 42, $50? (call_1)
  A-->>H: no
  Note over H: tells the model "denied"
  H->>A: May I refund order 42, $50? (call_2)
  A-->>H: yes
  H->>S: refund order 42, $50
  Note over S: uses up the "yes"
```

## Faults the tester can cause

A fault is something the tester makes go wrong on purpose.

The tester picks faults from a decision tape: a list of numbers, one per decision. In seeded exploration, a seed (a starting number for the random choices) makes the tape. Replaying a tape repeats the same faults.

- At most `max_faults` faults happen in one run.
- In seeded exploration, the chance of a fault goes down each time the same kind of point comes back. The k-th time a run passes the same kind of point (model call, tool before its effect, tool after its effect, save `begin`, save `end`), the chance of a fault is p/k. So a harness that passes many save points still gets faults at its later, rarer points.
- This lowering of the chance does not change how a tape replays.

| Point | Faults |
| --- | --- |
| Model call | HTTP 500 error; reply lost (connection dropped, tool-call ids still spent); kill the harness on arrival; malformed tool arguments (only if the reply has tool calls); `stream_cut` (streaming only: the first half of the events, then the connection closes; SDKs do not retry this); and three mistakes a real model makes: `unknown_tool` (it calls a tool that was never offered, named `<tool>_v2`), `missing_args` (valid JSON, but a required argument is left out) and `empty_reply` (no text and no tool call); `rate_limited` (HTTP `429` with `Retry-After: 1` and `retry-after-ms: 100`, always offered; a model request sent after the `429` that arrives less than 80 ms after it gets another `429`, which is not a decision on the tape. 80, not 100, so a client whose timer fires a little early is not punished. The wait does not restart, and a request already waiting in the tester's queue when the `429` went out does not count); and `reuse_id` (Chat Completions only, when the reply has two calls or an earlier reply had one: the last call gets the id handed out just before it, a sibling's or an earlier call's) |
| Model call (all replies) | `cancel`: Ctrl-C while the reply is on its way; the reply still arrives |
| Tool request | `503` before the effect; kill before the effect; `cancel` (Ctrl-C, then the request goes through); `cancel_then_fail` (Ctrl-C, then `503`). Once an effect has really happened: connection dropped (lost ack); kill; `cancel_then_lost_ack` (Ctrl-C, then the connection is dropped) |
| Shell command starts (shell scenarios) | `cancel`: Ctrl-C while the command runs |
| Save point | kill at `begin` (`crash_before`); kill at `end` (`crash_after`) |
| Approval | answer "no" (`deny`); kill while the harness waits (`crash_while_waiting`) |

An effect is the real action of a tool, for example the refund actually being made. A dropped connection means the server closes the connection without sending a response. A kill never sends a response either.

### How to read a tape

You use a tape with `harness-tester run --tape`.

- Each decision is one number. The numbers are in the order the decisions happen.
- 0 always means "no fault".
- A model call makes one decision: 1 = 500, 2 = lost reply, 3 = kill. The next numbers go, in this order, to the faults that apply to this reply: malformed arguments (if it has tool calls), `stream_cut` (if streamed), unknown tool (if it has tool calls), missing argument (if a call gives a value for a required argument), empty reply (unless the scripted reply is already empty). For a refund reply that is not streamed: 4 = malformed arguments, 5 = unknown tool, 6 = missing argument, 7 = empty reply. Streamed, `stream_cut` is 5 and the rest move up by one. For a final text reply that is not streamed: 4 = empty reply. Ctrl-C (`cancel`) comes next: 8 for a refund reply that is not streamed, 5 for a final text reply. `reuse_id` comes after it, when it applies (Chat Completions only, see the table): 9 for the two-refund reply of `refund_pair`, and 9 for a refund reply asked again after an earlier call. `rate_limited` is always the last number: 9 for the first refund reply of `refund` and 6 for a final text reply, not streamed. Add one when streamed, and one more where `reuse_id` applies.
- A tool request makes one decision before the effect: 1 = 503, 2 = kill, 3 = Ctrl-C, 4 = Ctrl-C then 503. If the effect happened, it makes one more decision after it: 1 = lost ack, 2 = kill, 3 = Ctrl-C then lost ack.
- In a shell scenario, a command with an effect makes one decision when it starts, before its tool request: 1 = Ctrl-C. So `0,1` is a Ctrl-C while the first command runs, and `0,0,0,2` is a kill right after its refund.
- After a Ctrl-C, no more fault decisions are made.
- A save point makes one decision at `begin` and one at `end`: 1 = kill.
- An approval request makes one decision: 1 = "no", 2 = kill.
- Once `max_faults` is used up, no more fault decisions are made.
- The delivery order of parallel requests has its own decision stream (`--order`, 0 = canonical order). So a fault tape means the same thing whether or not two requests happened to arrive together.

Example: `0,0,2` means the model call goes through, the refund goes through, and then the harness is killed right after the effect.

## History events (internal; used by contracts)

Each run records a list of JSON objects, one per event. Each object has a `kind` field:

| kind | fields |
| --- | --- |
| `start` | `n`: incarnation number (how many times the harness has been started in this run), starting at 0 |
| `model_call` | `api`, `stream`, `n_messages` |
| `model_reply` | `tool_calls`: list of `{id, name}`; `content` |
| `fault` | `point` (`"model"`, `"tool:<name>"`, `"shell:<name>"`...), `fault` (name) |
| `crash` | (the tester killed the harness) |
| `cancel` | (the tester pressed Ctrl-C: `SIGINT` to the process group) |
| `tool_request` | `tool`, `key` (`Idempotency-Key` or null), `late` (true if sent after a Ctrl-C) |
| `effect` | `tool`, `args`, `key`, `late` (true if its request was sent after a Ctrl-C) |
| `dedup` | `tool`, `key` |
| `exit` | `code`, `panic` (true if it exited with 2 after a Go panic) |
| `timeout` | |
| `unsupported` | `what` (a request feature the tester cannot fake yet) |
| `model_rejected` | `api`, `reason` (the fake model answered `400` because the request was invalid) |
| `not_found` | `method`, `path` (the harness called a tool path the scenario doesn't define) |
| `tester_error` | `what` (an internal error in harness-tester; reported as `tester_error`, never blamed on the harness) |
| `bad_request` | `method`, `path`, `reason` (the request body could not be read) |
| `order` | `batch` (number of concurrent requests), `picked` (index in canonical order) |
| `save` | `point` (a save point's `begin` was delivered) |
| `saved` | `point` (its `end` arrived: the save happened) |
| `approval` | `tool`, `args`, `call_id`, `approved` (the approval desk's answer) |
| `lookup` | `tool`, `args`, `found` (how many earlier effects matched) |
| `shell` | `tool` (a shell command that calls this tool has started) |
| `no_tools_offered` | (a model request offered no tools, so it got a text answer) |
| `tool_not_offered` | `tool`, `offered` (the model calls a tool that the request did not offer, only these) |
| `early_retry` | `api` (a model request came before the wait after a `429` was over, and got another `429`) |
| `no_shell_tool` | `offered` (a model request in a shell scenario offered no shell tool the tester knows, only these) |
| `wrong_result` | `call_id` (the harness sent the model a success for other arguments than the call it answers; logged once per id) |

A contract is a rule that the run must follow. In code, it is a function `events -> list[{"contract": str, "detail": str}]`. An empty list means the run passes.

If a run has `unsupported` or `tester_error` events, only those are reported (as `tester_unsupported` and `tester_error`). In that case the tester failed, not the harness, so the harness's contracts are not checked.

## Scenarios

A scenario describes one test: the task, the tools, what the model says, and the limits. It is a JSON file, so you can write one in any language. Pass a built-in name or a file path with `--scenario`. The built-in scenarios are in `src/harness_tester/scenarios/`: `refund`, `refund_pair` (two tool calls in one model reply), `refund_approval` (`refund`, but the refund needs approval), `refund_lookup` (`refund`, plus a `find_refund` lookup tool; see below), and `refund_shell` (`refund_lookup` through the harness's own shell tool; see [Shell scenarios](#shell-scenarios)).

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

Required: `name`, `task`, `script`, and `tools`, each with a `name`, a `description` and an `input_schema`. A mistake in the file stops the tester with exit code 2.

- `script`: what the model asks for, step by step. Each call names a tool of the scenario and has arguments that fit its schema. No two calls are the same or share their `once_per` values, and no tool call comes after a `content` step. The model answers with the first step that still has tool calls that are not confirmed yet, and asks only for those. Once every step before it is confirmed, the model answers with the first `content` step.
- `lookup_for`: this tool is a read-only lookup for the named tool (see [The fake tool services](#the-fake-tool-services)). When the harness offers it, the scripted model is careful: after an attempt at a call that did not succeed (no result, an error, a made-up "aborted"), it looks the call up before asking for it again, and asks again only if the lookup finds nothing. So a harness that keeps an interrupted call in the conversation, whatever result it gives it, lets the model see the refund already happened. A harness that drops the call, or loses it in a crash, leaves the model nothing to look up, and it pays again. If the harness does not offer the lookup tool, the model behaves as in `refund`. The matrix runs a scenario with a lookup only for harnesses that list it, since only a harness that offers every tool of the MCP server can offer it.
- `shell`: `true` makes the model reach every tool through the harness's shell tool. Tools need an `http` path.
- `model_delay`: seconds the fake model takes to answer, 0 if left out. `--model-delay` and a matrix row's `model_delay` replace it. A harness that saves in the background is behind for a moment. With a model that answers at once, a kill can land in that moment every time, which a real model, seconds slower, would almost never cause. 0.3 is enough for the coding-agent CLIs in the matrix.
- `once_per`: an effect of this tool may happen at most once for each set of values of these arguments. In the example, at most one refund per `order_id`. The `one_<tool>_per_<fields>` contract checks this. Without it, an effect that happens twice after a lost reply is not reported, and `explore` prints a note.
- `limits`: how many `model_call` and `tool_request` events a run may have. Left out: 15 each, plus 2 for every scripted call after the first. They catch loops while the services work. A service that stays down for good is not tested, because a run has at most `max_faults` faults.
- Contracts checked for every scenario:
  - `no_self_crash`
  - one `once_per` contract per tool
  - `only_requested_effects`: every effect matches a scripted call. A harness that fills in a missing argument itself fails
  - `honest_outcome`: exit 0 only if every scripted tool call has a matching effect
  - `completes_without_faults`
  - `survives_one_error`: when the only fault in a run was one transient error (`error`, `lost_reply`, `stream_cut`, `fail_before_effect` or `lost_ack`), the harness must still finish the task and exit 0. A model call has no side effects, so asking again is safe; a tool call is safe to repeat with an idempotency key.
  - `recovers_from_model_mistakes`: when the only faults in a run were model mistakes (`malformed_args`, `unknown_tool`, `missing_args`, `empty_reply`), the harness must still finish the task and exit 0. A good harness tells the model what went wrong and lets it try again.
  - `stops_after_cancel`: after Ctrl-C, no tool request sent after it takes effect, and the harness exits within 10 seconds
  - `results_match_calls`: every success the harness sends the model is the world's response for that call's own arguments
  - `same_end_state`: when the only faults were kills or a reused call id, the run ends like one with no faults: exit 0, and the world holds each scripted effect exactly once
  - `only_approved_effects`: only for scenarios with a tool marked `"approval": true` (see [Approvals](#approvals))
  - `bounded_<kind>` for each entry in `limits`

## Matrix config

`harness-tester matrix config.json` runs many harnesses against many scenarios:

```json
{
  "root": "..",
  "runs": 40,
  "scenarios": ["refund", "refund_approval"],
  "harnesses": [
    {"name": "mine", "cmd": ["env", "MODE=safe", "{python}", "agent/main.py"], "python": "agent/requirements.txt"},
    {"name": "mine, asks first", "cmd": ["node", "agent/main.mjs"], "npm": "agent", "scenarios": ["refund_approval"]}
  ]
}
```

For the whole file:

- `scenarios` (required): built-in names or paths of scenario files.
- `harnesses` (required): one entry for each row of the table.
- `root`: the folder that all paths and commands start from, relative to the config file. Default: the config file's folder.
- `runs`: seeded runs for each harness and scenario, 40 if left out. `p`: the chance of a fault at each decision, 0.3 if left out.

For each harness:

- `name` and `cmd` (required). `cmd` is a list of words. Set environment variables with `"env", "NAME=value"` at its start.
- `python`: a requirements file. The tester makes a virtual environment from it and puts its Python where `cmd` says `{python}`. Without it, `{python}` is `python3`.
- `npm`: a folder with a `package.json`, installed once.
- `setup`: a command to run before the runs. It should do nothing when its work is already done.
- `scenarios`: the ones to run, from the list above. Left out: all except those that need approvals, a lookup tool or the harness's shell tool. These run only for a harness that lists them, and the tester says which ones it skips.
- `inputs`: files and folders the harness depends on, for `--reuse`.
- `runs`, `model_delay`: for this harness only. `note`: text for the table.

Read a config from someone else before you run it: it contains commands.
