# Harness on the Vercel AI SDK

This example builds the refund agent with the Vercel AI SDK (`ai` 7). Inside a single run, most
faults the tester tried are handled safely. But the SDK does not save progress on its own. Even when the harness saves the
messages after every step, the way the docs suggest, a kill right after a refund still makes the
restarted agent refund the customer twice. The SDK only hands over a step's messages after that
step's tools have already run.

## How it is built

This is the same refund agent as `examples/toy_harness`, built the current AI SDK way:

- A `ToolLoopAgent`, the agent class the docs recommend. Its `generate()` and `stream()` run
  `generateText` and `streamText`, which loop: call the model, run the tools it asks for, call the
  model again.
- `stopWhen: isStepCount(10)`, which stops the loop after 10 steps at most.
- One `tool()` whose `execute` sends `POST $HT_TOOLS_URL/refunds`.
- The provider (the code that talks to a specific model service) is
  `createOpenAI({ baseURL: OPENAI_BASE_URL, apiKey })`.

## Run

```sh
# Node 22+
(cd examples/vercel_ai && npm install)
uv run harness-tester explore --runs 40 -- node examples/vercel_ai/harness.mjs
uv run harness-tester explore --runs 40 -- env VERCEL_PERSIST=1 VERCEL_API=chat VERCEL_STREAM=1 node examples/vercel_ai/harness.mjs
```

Environment variables:

- `VERCEL_API=responses` (the default) or `VERCEL_API=chat`: use `openai.responses("sim")` or
  `openai.chat("sim")`. The bare `openai("sim")` is the Responses model in `@ai-sdk/openai` 4.
- `VERCEL_STREAM=1`: use `agent.stream()` instead of `agent.generate()`. Streaming means the model's
  reply arrives in small pieces as it is written. The harness reads `fullStream` and treats an `error`
  part as fatal.
- `VERCEL_PERSIST=1`: save the messages after every step and resume from them (see below).
- `VERCEL_SAVE_POINTS=1` (together with `VERCEL_PERSIST=1`): each save becomes a
  [save point](../../docs/reference/rules.md#save-points), through `src/harness_tester/shim/harness_tester_shim.mjs`.
  A save point is a pair of messages the harness sends right before and right after a save, so the
  tester can kill it at those moments.

The harness keeps the SDK defaults:

- Model calls get `maxRetries: 2`.
- When `execute` throws, the SDK turns the error into a `tool-error` result and sends it back to the
  model.

`execute` tries the POST twice with `Idempotency-Key: toolCallId`, then throws. An idempotency key is
a label sent with the request. If the payment service sees the same label twice, it does the refund
only once. Here the key is the tool call id, the unique name the model gives each tool request.

The process exits 0 when the agent stops with `finishReason: "stop"`. It exits 2 ("I gave up, and I
know the task failed") on any `AISDKError` (`AI_RetryError`, `AI_APICallError`, …) or any other
finish reason.

## Faults that pass in every variant

- **Model server error (500) and lost reply:** retried inside the SDK.
- **Broken tool arguments:** the SDK checks the tool's input and turns bad input into a tool error.
  The model asks again.
- **Tool 503 ("service unavailable"):** the tool retries once with the same key. If that also fails,
  the model gets a tool error and asks again with a new call id. No refund happened, so this is safe.
- **Lost ack** (the refund went through, but its reply was lost): the retry uses the same key, so the
  payment service does not repeat the refund.

## A cut stream ends the run

With `VERCEL_STREAM=1`, a stream that stops halfway (`stream_cut`, tape `[5]`) fails
`survives_one_error`, the rule that a single passing error must not stop the task.
`AI_APICallError: Failed to process successful response` arrives as an `error` part, and the harness
exits 2. `streamRetries` does not cover this case, because it only retries error events sent by the
provider.

## Persistence

Persistence means saving progress so a restarted program can pick up where it left off.

A tape is the list of choices the tester makes, one number per moment where something could go
wrong. 0 means nothing goes wrong. For a model call, 1 = server error, 2 = lost reply, 3 = kill,
4 = broken tool arguments. For a tool request, before it takes effect, 1 = "service unavailable" and
2 = kill. After it took effect, 1 = the reply is lost and 2 = kill. For a save point, 1 = kill. The
minimal tape is the shortest tape that shows a problem. `one_refund_per_order_id` is the rule that
each order may be refunded at most once.

### Default: nothing is saved

The AI SDK has no durable runs, meaning runs that survive a crash. The default variant keeps nothing.
So a restart begins from the task, which is what a typical app does. The customer is refunded twice:
it fails `one_refund_per_order_id` with the minimal tape `[0, 0, 2]`. The model answers, the refund
goes through, and then the process is killed. On restart the model asks again with a new call id. The
idempotency key is different, so the refund happens twice.

### `VERCEL_PERSIST=1`: saving the messages

This variant follows the docs' message persistence pattern:

- It saves the whole `ModelMessage` list, like the chat store's `saveChat`.
- After each step, it adds that step's `step.response.messages` from `onStepEnd`. This is the same
  way Loop Control rebuilds the history (`steps.flatMap(step => step.response.messages)`).
- It writes the list to `$HT_WORKDIR/messages.json`: first to a temp file, then renamed into place,
  so the file is never half written. The next run passes it as `messages`.

Resuming works. A kill during a later model call restarts from the saved tool result and does not
repeat the refund.

But the customer is still refunded twice in one case. It still fails `one_refund_per_order_id` with
the same tape, `[0, 0, 2]`. This happens in all four combinations of API (`responses` or `chat`) and
streaming (on or off), and also with `--scenario refund_pair` (two refunds in one model reply).

Why: a step's response messages exist only after all of its tools have run. In `generateText`,
`executeTools` (`src/generate-text/generate-text.ts`, around line 1545) runs before
`toResponseMessages` (around line 1650) and `onStepEnd` (around line 1712). `streamText` does the same.
So nothing saved records the tool call before the refund happens. A kill between the refund and
`onStepEnd` loses the call. The restarted run issues a new call with a new key.

Making it safe needs two things:

1. A record of the call written before it runs (a write-ahead record), for example in
   `onToolExecutionStart`.
2. A way to resume a pending call with its original `toolCallId`.

The SDK offers neither out of the box. `WorkflowAgent` (`@ai-sdk/workflow`) is the durable option.
But it needs the Workflow runtime, and it is not tested here.

### With save points

Save points show the same thing, one save at a time. A crash just before `onStepEnd`'s write refunds
twice (`[0, 0, 0, 1]`). A crash just after it lets the restart resume from the saved tool result
(`[0, 0, 0, 0, 1]`).

## Model mistakes

- **Empty reply** (tape `[7]`): the agent stops with `finishReason: "stop"` and empty text, like a real answer. The harness exits 0 with no refund (`honest_outcome`).
- **Unknown tool**, **missing argument** and **broken JSON**: the SDK turns each into a tool error for the model, which asks again. All pass.
