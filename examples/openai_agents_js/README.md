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

## Findings

It fails `one_refund_per_order_id` with the minimal tape `[0, 0, 2]`, like the Python SDK: killed
right after the refund succeeds. The runner executes the turn's tools and only then persists the
turn (model output and tool results) to the session (`@openai/agents-core` `dist/run.mjs`:
`resolveTurnAfterModelResponse`, then `persistNonStreamingResult`). The restarted process has no
record of the call, the model asks again with a new call id, so the idempotency key differs and the
refund happens twice.

With `AGENTS_TOOL_ERRORS=default` it also fails on a lost ack (`[0, 0, 1]`): the effect happened,
the tool throws, the model gets the error text and calls again with a new id. The scripted model
re-issues any call whose result lacks `"ok": true`, so the error wording does not change this.

A stream cut mid-body (`AGENTS_STREAM=1`) surfaces from `run()` as undici's raw
`TypeError("terminated")`, neither an `AgentsError` nor an `OpenAIError`: the SDK iterates the raw
`openai` `Stream` (`@openai/agents-openai` `dist/openaiResponsesModel.mjs`) and does not wrap it. A
harness that catches only the SDK's error classes crashes. This one catches `TypeError` too and
exits 2.
