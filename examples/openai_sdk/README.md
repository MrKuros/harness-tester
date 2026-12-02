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
