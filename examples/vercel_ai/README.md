# Harness on the Vercel AI SDK

The same refund agent as `examples/toy_harness`, built the current AI SDK (`ai` 7) way: a
`ToolLoopAgent` (the docs' recommended agent class; its `generate()`/`stream()` run `generateText`/
`streamText`) with `stopWhen: isStepCount(10)` and one `tool()` whose `execute` POSTs to
`$HT_TOOLS_URL/refunds`. The provider is `createOpenAI({ baseURL: OPENAI_BASE_URL, apiKey })`.

```sh
# Node 22+
(cd examples/vercel_ai && npm install)
uv run harness-tester explore --runs 40 -- node examples/vercel_ai/harness.mjs
uv run harness-tester explore --runs 40 -- env VERCEL_PERSIST=1 VERCEL_API=chat VERCEL_STREAM=1 node examples/vercel_ai/harness.mjs
```

Env vars:

- `VERCEL_API=responses` (default) or `VERCEL_API=chat`: `openai.responses("sim")` or `openai.chat("sim")`.
  The bare `openai("sim")` is the Responses model in `@ai-sdk/openai` 4.
- `VERCEL_STREAM=1`: `agent.stream()` instead of `agent.generate()`. The harness reads `fullStream` and
  treats an `error` part as fatal.
- `VERCEL_PERSIST=1`: save messages after every step and resume from them (see below).
- `VERCEL_SAVE_POINTS=1` (with `VERCEL_PERSIST=1`): each save is a
  [save point](../../PROTOCOL.md#save-points), through `src/harness_tester/shim/harness_tester_shim.mjs`.

The harness keeps the SDK defaults: model calls get `maxRetries: 2`, and `execute` errors become a
`tool-error` result that is sent back to the model. `execute` tries the POST twice with
`Idempotency-Key: toolCallId`, then throws. The process exits 0 when the agent stops with
`finishReason: "stop"`, and 2 on any `AISDKError` (`AI_RetryError`, `AI_APICallError`, …) or another
finish reason.

Faults that pass in every variant:

- Model 500 and lost reply: retried inside the SDK.
- Malformed tool arguments: the SDK's input validation turns them into a tool error, and the model
  asks again.
- Tool 503: retried once with the same key. If that also fails, the model gets a tool error and asks
  again with a new call id. No effect happened, so this is safe.
- Lost ack: the retry with the same key is deduplicated.
- `stream_cut`: `AI_APICallError: Failed to process successful response` arrives as an `error` part,
  and the harness exits 2. `streamRetries` does not cover it, because it only retries provider error
  events.

## Persistence

The AI SDK has no durable runs. The default variant keeps nothing, so a restart begins from the
task, which is what a typical app does. It fails `one_refund_per_order` with the minimal tape
`[0, 0, 2]`: the process is killed right after the refund succeeds. On restart the model asks again
with a new call id, so the idempotency key differs, and the refund happens twice.

`VERCEL_PERSIST=1` follows the docs' message persistence pattern. It saves the whole `ModelMessage`
list, like the chat store's `saveChat`. Messages are appended per step from `onStepEnd`'s
`step.response.messages`, the same way Loop Control rebuilds the history
(`steps.flatMap(step => step.response.messages)`). The list is written to
`$HT_WORKDIR/messages.json` with write-then-rename, and the next run passes it as `messages`.
Resuming works. A kill during a later model call restarts from the saved tool result and does not
repeat the refund.

It still fails `one_refund_per_order` with the same tape, `[0, 0, 2]`, in all four API/stream
combinations, and also with `--scenario refund_pair`. A step's response messages exist only after
all of its tools have run. In `generateText`, `executeTools` (`src/generate-text/generate-text.ts`,
around line 1545) runs before `toResponseMessages` (around line 1650) and `onStepEnd` (around
line 1712), and `streamText` does the same. So nothing durable records the tool call before its
effect. A kill between the effect and `onStepEnd` loses the call, and the restarted run issues a new
call with a new key. Making it safe needs a write-ahead record of the call, for example in
`onToolExecutionStart`, plus a way to resume a pending call with its original `toolCallId`. The SDK
offers neither out of the box. `WorkflowAgent` (`@ai-sdk/workflow`) is the durable option, but it
needs the Workflow runtime and is not tested here.

With save points the same holds at save granularity: a crash just before `onStepEnd`'s write
refunds twice (`[0, 0, 0, 1]`), just after it the restart resumes from the saved tool result
(`[0, 0, 0, 0, 1]`).
