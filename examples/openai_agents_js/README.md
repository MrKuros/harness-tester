# Harness on the OpenAI Agents SDK for JavaScript

The refund agent of `examples/openai_sdk/agents_harness.py`, written idiomatically on
`@openai/agents` (pinned in `package.json`): an `Agent`, `run()` (Responses API by default), and a
`tool()` with zod parameters. The SDK's default client is `new OpenAI()`, which reads
`OPENAI_BASE_URL` and `OPENAI_API_KEY` from the environment, so the harness only sets the model name
and turns tracing off (`setTracingDisabled(true)`; otherwise traces go to api.openai.com).

Persistence: the JS SDK ships only `MemorySession` (and server-side OpenAI sessions, which the fake
model does not support). `harness.mjs` implements the documented `Session` interface
(`getSessionId`, `getItems`, `addItems`, `popItem`, `clearSession`) as a JSON file in
`$HT_WORKDIR` and passes it as `run(..., { session })`, the same role as `SQLiteSession` in the
Python harness. The Idempotency-Key is the tool call id, `details.toolCall.callId`.

```sh
# Node 22+
(cd examples/openai_agents_js && npm install)
uv run harness-tester explore --runs 40 -- node examples/openai_agents_js/harness.mjs
```

Env vars:

- `AGENTS_STREAM=1` runs with `{ stream: true }` and drains the stream.
- `AGENTS_TOOL_ERRORS=default`: the tool tries once and throws on a 5xx or transport error, so the
  SDK's default `errorFunction` sends "An error occurred while running the tool." to the model.
  Without it the tool retries once and then exits 2.
- `AGENTS_SAVE_POINTS=1` makes each session write a [save point](../../PROTOCOL.md#save-points),
  through the dependency-free helper `src/harness_tester/shim/harness_tester_shim.mjs`.

## Findings

It fails `one_refund_per_order_id` with the minimal tape `[0, 0, 2]`, like the Python SDK: killed
right after the refund succeeds. The restarted process has no record of the call, the model asks
again with a new call id, so the idempotency key differs and the refund happens twice.

Save points show when the session is written in a plain `run(agent, input, { session })`: once,
when `run()` completes, streamed or not (0.23.1). The task, the model's tool call, the tool result and the final answer all go in one
`addItems` call after the last turn (`@openai/agents-core` `dist/run.mjs`: the runner hands
`persistResult` to `#runIndividualNonStream`, which calls it on completion and on error paths). So a
crash anywhere in a multi-turn run restarts it from the task, not only a crash between a tool and its
turn's save. Other paths write mid-run and are not tested here: resuming after a tool approval
(`needsApproval`) writes right after the approved tool runs, input staged with `RunState.addInput()`
is written before the model call, and an interrupted run is written when `run()` returns. The Python SDK writes the input first and then each turn. Pinned in
`tests/test_frameworks.py`: a crash just before that one write refunds twice (`[0, 0, 0, 0, 1]`), just
after it nothing repeats (`[0, 0, 0, 0, 0, 1]`).

With `AGENTS_TOOL_ERRORS=default` it also fails on a lost ack (`[0, 0, 1]`): the effect happened,
the tool throws, the model gets the error text and calls again with a new id. The scripted model
re-issues any call whose result lacks `"ok": true`, so the error wording does not change this.

A stream cut mid-body (`AGENTS_STREAM=1`) surfaces from `run()` as undici's raw
`TypeError("terminated")`, neither an `AgentsError` nor an `OpenAIError`: the SDK iterates the raw
`openai` `Stream` (`@openai/agents-openai` `dist/openaiResponsesModel.mjs`) and does not wrap it. A
harness that catches only the SDK's error classes crashes. This one catches `TypeError` too and
exits 2.
