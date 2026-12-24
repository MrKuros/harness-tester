# Harness on the official OpenAI SDKs

This example is the refund agent from `examples/toy_harness`, with its model calls made through
OpenAI's official `openai` SDK for Python and Node. The SDKs retry server errors on their own, but a
reply stream that is cut off raises an error that some harnesses will not catch. A second file,
`agents_harness.py`, builds the same agent on the OpenAI Agents SDK for Python. That version refunds
the customer twice in two cases: when it is killed right after a refund, and when a lost reply is
reported to the model as an error.

## How it is built

An SDK (software development kit) is the code library a company publishes so programs can call its
service. Both SDKs read `OPENAI_BASE_URL` (where to send requests) and `OPENAI_API_KEY` from the
environment. So they run with no changes against the tester's fake model.

## Run

```sh
# Python: any interpreter with `openai` installed. `uv run --with openai` works but is slow per spawn.
uv venv /tmp/oai && uv pip install -p /tmp/oai/bin/python openai
uv run harness-tester explore --runs 60 -- /tmp/oai/bin/python examples/openai_sdk/harness.py

# Node 22+
(cd examples/openai_sdk && npm install)
uv run harness-tester explore --runs 60 -- node examples/openai_sdk/harness.mjs
```

## Retries

Both harnesses keep the SDK defaults: `max_retries=2`, waiting from 0.5 s up to 8 s before each new
try. When the tester answers a model call with a server error (500), the SDK retries it by itself.
Usually the harness never notices. If three tries in a row fail, the SDK stops trying and the harness
exits 2 ("I gave up, and I know the task failed"). Each SDK retry shows up in the tester as its own
`model_call` event.

## Choosing the API

Two environment variables pick how the model is called, for both harnesses:

- `OAI_API=chat` (the default) or `OAI_API=responses` (the Responses API, `POST /v1/responses`).
- `OAI_STREAM=1` turns on streaming. Streaming means the model's reply arrives in small pieces as it
  is written. This adds the `model:stream_cut` fault: the stream stops halfway, often in the middle
  of the tool's arguments. The SDKs do not retry a stream that breaks after the headers (the first
  part of a reply, which says the reply is on its way). So the harness sees the error:
  - Python raises `APIConnectionError`.
  - Node's stream helpers throw a bare `OpenAIError("terminated")`. It is not an `APIError`. So a
    harness that catches only `APIError` crashes.

```sh
uv run harness-tester explore --runs 40 -- env OAI_API=responses OAI_STREAM=1 node examples/openai_sdk/harness.mjs
```

## OpenAI Agents SDK

`agents_harness.py` does the same task on the `openai-agents` framework. It uses a `Runner` (which
runs the agent loop), a function tool, and an `SQLiteSession` in `$HT_WORKDIR`. A session is the saved
history of one conversation, here kept in a SQLite database file. `AGENTS_STREAM=1` uses
`Runner.run_streamed`.

```sh
uv pip install -p /tmp/oai/bin/python openai-agents
uv run harness-tester explore --runs 40 -- /tmp/oai/bin/python examples/openai_sdk/agents_harness.py
```

A few words used below:

- **Idempotency key:** a label sent with the refund request. If the payment service sees the same
  label twice, it does the refund only once. Here the key is the call id (the name the model
  gives each tool request) plus a short hash of the arguments, because some providers give two
  requests the same id.
- **Tape:** the list of choices the tester makes, one number per moment where something could go
  wrong. 0 means nothing goes wrong. For a model call, 1 = server error, 2 = lost reply, 3 = kill,
  4 = broken tool arguments. For a tool request, before it takes effect, 1 = "service unavailable" and
  2 = kill. After it took effect, 1 = the reply is lost and 2 = kill. For a save point, 1 = kill. The
  minimal tape is the shortest tape that shows a problem.
- **`one_refund_per_order_id`:** the rule that each order may be refunded at most once.

### Kill right after the refund

The customer is refunded twice. It fails `one_refund_per_order_id` with the minimal tape `[0, 0, 2]`:
the model answers, the refund goes through, and then the harness is killed. The session saves a
turn's items only after that turn's tools have run. So the restarted process does not know about the
call. The model asks again with a new call id. The idempotency key is different, so the refund happens
twice.

### Save points

A save point is a pair of messages the harness sends right before and right after a save, so the
tester can kill it at those moments. `AGENTS_SAVE_POINTS=1` makes `add_items`, `pop_item` and
`clear_session` of the `SQLiteSession` into [save points](../../docs/reference/rules.md#save-points)
(`harness_tester_shim.wrap_methods`). They show the order of the writes:

1. the input, before the first model call,
2. then each turn (the call and its result together), after its tools ran.

A crash just before a turn's write refunds twice (`[0, 0, 0, 0, 0, 1]`). A crash just after it lets
the restart resume without repeating the refund (`[0, 0, 0, 0, 0, 0, 1]`).

### Tool errors sent to the model (upstream issue #5573)

`AGENTS_TOOL_ERRORS=default` is the setup of upstream issue
[#5573](https://github.com/openai/openai-agents-python/issues/5573). The tool tries once. On a 5xx
server error or a network error it raises an exception. The SDK's default `failure_error_function`
turns that exception into the tool's result, which the model reads.

The customer is refunded twice, with no kill at all. It fails `one_refund_per_order_id` with the
minimal tape `[0, 0, 1]`. The refund happens, its reply is lost, the model gets the error text, and it
calls the tool again with a new id. `AGENTS_KEY=0` (no Idempotency-Key) fails the same way. So the
per-call key does not help here.

Upstream closed #5573 by changing the default text. It went from "An error occurred while running the
tool. Please try again." to "An error occurred while running the tool." (in 0.25.0). The tester's
scripted model does not read error text. It asks again for every call whose result lacks `"ok": true`,
like a model that retries on its own. So the tester gives the same result before and after the fix.
The new wording makes a live model less likely to repeat the refund. But the SDK still tells the model
only that the call failed, not that it may have taken effect. And it gives the retry no stable key.

```sh
uv run harness-tester explore --runs 40 -- env AGENTS_TOOL_ERRORS=default /tmp/oai/bin/python examples/openai_sdk/agents_harness.py
```

The JavaScript SDK version is in [examples/openai_agents_js](../openai_agents_js).

### Model mistakes (Agents SDK)

- **Unknown tool** (tape `[5]`): `ModelBehaviorError('Tool refund_v2 not found in agent refunds')` ends the run, because `RunConfig.tool_not_found_behavior` defaults to `"raise_error"`. With `AGENTS_TOOL_NOT_FOUND=return_error_to_model` the model is told and the run finishes. Upstream: [#3459](https://github.com/openai/openai-agents-python/issues/3459) added the option.
- **Empty reply** (`[7]`): the run ends with an empty final output, like a real answer, and the harness exits 0 with no refund (`honest_outcome`). The plain `openai` loops in `harness.py` and `harness.mjs` behave the same way.

### Approvals (Agents SDK)

`AGENTS_APPROVALS=1` sets `needs_approval=True` on the tool. Each interruption goes to the tester's approval desk, and the run state is approved or rejected and resumed. A "no" and a kill while waiting both pass. The SDK asks for approval before it checks the tool's arguments, so the harness is asked about a call with broken JSON (tape `[4]`). This example rejects such a call without asking, and the model tries again.

