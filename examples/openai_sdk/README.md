# Harness on the official OpenAI SDKs

The same refund agent as `examples/toy_harness`, but the model call goes through the official
`openai` SDK (Python and Node). Both SDKs read `OPENAI_BASE_URL` and `OPENAI_API_KEY` from the
environment, so they run unmodified against the tester's fake model.

```sh
# Python: any interpreter with `openai` installed. `uv run --with openai` works but is slow per spawn.
uv venv /tmp/oai && uv pip install -p /tmp/oai/bin/python openai
uv run harness-tester explore --runs 60 -- /tmp/oai/bin/python examples/openai_sdk/harness.py

# Node 22+
(cd examples/openai_sdk && npm install)
uv run harness-tester explore --runs 60 -- node examples/openai_sdk/harness.mjs
```

Both keep the SDK defaults: `max_retries=2` with 0.5s to 8s backoff. An injected model 500 is
retried inside the SDK and is usually invisible to the harness. Three in a row exhaust the
retries, and the harness then exits 2. Each SDK retry shows up as its own `model_call` event.

Two env vars pick the API, for both harnesses:

- `OAI_API=chat` (default) or `OAI_API=responses` (Responses API, `POST /v1/responses`).
- `OAI_STREAM=1` streams. This adds the `model:stream_cut` fault: the stream stops halfway, often
  mid-arguments. SDKs do not retry a stream that breaks after the headers, so the harness sees it.
  Python raises `APIConnectionError`. Node's stream helpers throw a bare `OpenAIError("terminated")`,
  which is not an `APIError`, so a harness that catches only `APIError` crashes.

```sh
uv run harness-tester explore --runs 40 -- env OAI_API=responses OAI_STREAM=1 node examples/openai_sdk/harness.mjs
```

## OpenAI Agents SDK

`agents_harness.py` is the same task on the `openai-agents` framework: `Runner`, a function tool,
and an `SQLiteSession` in `$HT_WORKDIR`. `AGENTS_STREAM=1` uses `Runner.run_streamed`.

```sh
uv pip install -p /tmp/oai/bin/python openai-agents
uv run harness-tester explore --runs 40 -- /tmp/oai/bin/python examples/openai_sdk/agents_harness.py
```

It fails `one_refund_per_order` with the minimal tape `[0, 0, 2]`: the harness is killed right after
the refund succeeds. The session saves a turn's items only after its tools have run, so the
restarted process does not know about the call. The model asks again with a new call id, so the
idempotency key differs, and the refund happens twice.

`AGENTS_SAVE_POINTS=1` makes `add_items`, `pop_item` and `clear_session` of the `SQLiteSession`
[save points](../../PROTOCOL.md#save-points) (`harness_tester_shim.wrap_methods`). They show the
write order: the input before the first model call, then each turn (the call and its result
together) after its tools ran. A crash just before the turn's write refunds twice
(`[0, 0, 0, 0, 0, 1]`), just after it the restart resumes without repeating it
(`[0, 0, 0, 0, 0, 0, 1]`).

`AGENTS_TOOL_ERRORS=default` is the setup of upstream issue
[#5573](https://github.com/openai/openai-agents-python/issues/5573): the tool tries once and raises on
a 5xx or transport error, and the SDK's default `failure_error_function` turns the exception into the
tool result. It fails `one_refund_per_order_id` with the minimal tape `[0, 0, 1]`, without any kill:
the refund happens, its response is lost, the model gets the error text and calls again with a new
id. `AGENTS_KEY=0` (no Idempotency-Key) fails the same way, so the per-call key does not help here.

Upstream closed #5573 by rewording the default text from "An error occurred while running the tool.
Please try again." to "An error occurred while running the tool." (in 0.25.0). The scripted model
does not read error text: it re-issues every call whose result lacks `"ok": true`, like a model that
retries on its own. So the tester gives the same verdict before and after the fix. The rewording makes
a live model less likely to repeat the write, but the SDK still tells it only that the call failed,
not that it may have taken effect, and gives the retry no stable key.

```sh
uv run harness-tester explore --runs 40 -- env AGENTS_TOOL_ERRORS=default /tmp/oai/bin/python examples/openai_sdk/agents_harness.py
```

The JavaScript SDK version is in [examples/openai_agents_js](../openai_agents_js).
