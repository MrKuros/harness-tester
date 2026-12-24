# Harness on the OpenAI Agents SDK for JavaScript

This example builds the refund agent on the OpenAI Agents SDK for JavaScript (`@openai/agents`). The
tester found that a kill right after a refund goes through makes the restarted agent refund the
customer again. The reason is that the SDK saves the whole conversation only once, at the very end of
a run. The tester also found a double refund when a lost reply is reported to the model as an error,
and a stream error that the SDK does not wrap in its own error types.

## How it is built

This is the refund agent of `examples/openai_sdk/agents_harness.py`, written the usual way for
`@openai/agents` (the version is pinned in `package.json`). It has three parts:

- an `Agent`,
- `run()`, which runs the agent loop (it uses OpenAI's Responses API by default),
- a `tool()` whose parameters are described with zod, a library for describing the shape of data.

The SDK's default client is `new OpenAI()`. It reads `OPENAI_BASE_URL` and `OPENAI_API_KEY` from the
environment, so it talks to the tester's fake model without changes. The harness only sets the model
name and turns tracing off with `setTracingDisabled(true)`. Tracing would otherwise send records of
each run to api.openai.com.

**Saving progress.** A session is the saved history of one conversation. The JS SDK ships only
`MemorySession`, which lives in memory and is lost when the program stops. It also supports
server-side OpenAI sessions, but the fake model does not. So `harness.mjs` writes its own session. It
implements the documented `Session` interface (`getSessionId`, `getItems`, `addItems`, `popItem`,
`clearSession`) as a JSON file in `$HT_WORKDIR`, and passes it as `run(..., { session })`. It plays
the same role as `SQLiteSession` in the Python harness.

**The idempotency key.** The harness sends an `Idempotency-Key` with each refund request. This is a
label on the request. If the payment service sees the same label twice, it does the refund only once.
The key is the tool call id, `details.toolCall.callId`, which is the unique name the model gives each
tool request.

## Run

```sh
# Node 22+
(cd examples/openai_agents_js && npm install)
uv run harness-tester explore --runs 40 -- node examples/openai_agents_js/harness.mjs
```

Environment variables:

- `AGENTS_STREAM=1` runs with `{ stream: true }` and reads the stream to the end. Streaming means the
  model's reply arrives in small pieces as it is written.
- `AGENTS_TOOL_ERRORS=default`: the tool tries once. On a 5xx server error or a network error it
  throws. The SDK's default `errorFunction` then sends "An error occurred while running the tool." to
  the model. Without this setting, the tool retries once and then exits 2 ("I gave up, and I know the
  task failed").
- `AGENTS_SAVE_POINTS=1` makes each session write a [save point](../../docs/reference/rules.md#save-points). A save
  point is a pair of messages the harness sends right before and right after a save, so the tester can
  kill it at those moments. It uses the helper `src/harness_tester/shim/harness_tester_shim.mjs`, which
  needs no other packages.

## Findings

A tape is the list of choices the tester makes, one number per moment where something could go
wrong. 0 means nothing goes wrong. For a model call, 1 = server error, 2 = lost reply, 3 = kill,
4 = broken tool arguments. For a tool request, before it takes effect, 1 = "service unavailable" and
2 = kill. After it took effect, 1 = the reply is lost and 2 = kill. For a save point, 1 = kill. The
minimal tape is the shortest tape that shows a problem. `one_refund_per_order_id` is the rule that
each order may be refunded at most once.

### Kill right after the refund

The customer is refunded twice. The harness fails `one_refund_per_order_id` with the minimal tape
`[0, 0, 2]`, like the Python SDK: the model answers, the refund goes through, and the program is
killed. The restarted process has no record of the call. The model asks again with a new call id. So
the idempotency key is different, and the refund happens twice.

### When the session is saved

Save points show when the session is written in a plain `run(agent, input, { session })`. It is
written once, when `run()` completes, with or without streaming (0.23.1). The task, the model's tool
call, the tool result and the final answer all go in one `addItems` call after the last turn. In
`@openai/agents-core` `dist/run.mjs`, the runner hands `persistResult` to
`#runIndividualNonStream`, which calls it when the run completes and on error paths.

So when a run has several turns, a crash at any point makes the restart begin again from the task.
This is true for every crash, not only for a crash between a tool and the save of its turn.

Other code paths write in the middle of a run. They are not tested here:

- Resuming after a tool approval (`needsApproval`) writes right after the approved tool runs.
- Input staged with `RunState.addInput()` is written before the model call.
- An interrupted run is written when `run()` returns.

The Python SDK writes the input first and then each turn. Side by side, for the refund task:

| Moment in the run | Python SDK saves | JavaScript SDK saves |
| --- | --- | --- |
| Before the first model call | the task | nothing |
| After the refund tool ran | the tool call and its result | nothing |
| After the final answer | the final answer | everything, in one write |

This is pinned in `tests/test_frameworks.py`. A crash just before that one write refunds twice
(`[0, 0, 0, 0, 1]`). A crash just after it repeats nothing (`[0, 0, 0, 0, 0, 1]`).

### Tool errors sent to the model

With `AGENTS_TOOL_ERRORS=default` the customer is also refunded twice after a lost reply (the "ack"),
tape `[0, 0, 1]`. The refund happened, but the reply was lost, so the tool throws. The model gets the
error text and calls the tool again with a new id. The tester's scripted model asks again for any
call whose result lacks `"ok": true`. So the wording of the error does not change this result.

### Stream cut in the middle

With `AGENTS_STREAM=1`, the tester can cut the stream partway through the reply. The error that comes
out of `run()` is undici's raw `TypeError("terminated")`. It is neither an `AgentsError` nor an
`OpenAIError`. The SDK reads the raw `openai` `Stream` directly
(`@openai/agents-openai` `dist/openaiResponsesModel.mjs`) and does not wrap its errors. So a harness
that catches only the SDK's error classes crashes. This harness also catches `TypeError` and exits 2.

### Model mistakes

- **Unknown tool** (tape `[5]`): the run ends with `ModelBehaviorError: Tool refund_v2 not found in agent refunds.` The run option `toolNotFoundBehavior` defaults to `"raise_error"`. With `AGENTS_TOOL_NOT_FOUND=return_error_to_model` the error goes to the model and the run finishes.
- **Empty reply** (`[7]`): the run ends with an empty final output, like a real answer. The harness exits 0 with no refund (`honest_outcome`).
- **Missing argument** and **broken JSON**: the error goes to the model, which asks again. Both pass.
