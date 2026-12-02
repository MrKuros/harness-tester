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
