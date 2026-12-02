# Harness on the official Anthropic SDKs

The same refund agent as `examples/toy_harness`, but the model call goes through the official
Anthropic SDK (`anthropic` for Python, `@anthropic-ai/sdk` for Node), unmodified. Both SDKs read
`ANTHROPIC_BASE_URL` (the tester's server root; the SDK appends `/v1/messages`) and
`ANTHROPIC_API_KEY` from the environment. `HT_STREAM=1` switches to streaming.

```sh
# Python: any interpreter with `anthropic` installed.
uv venv /tmp/anth && uv pip install -p /tmp/anth/bin/python anthropic
uv run harness-tester explore --runs 40 -- /tmp/anth/bin/python examples/anthropic_sdk/harness.py
HT_STREAM=1 uv run harness-tester explore --runs 40 -- /tmp/anth/bin/python examples/anthropic_sdk/harness.py

# Node 22+
(cd examples/anthropic_sdk && npm install)
uv run harness-tester explore --runs 40 -- node examples/anthropic_sdk/harness.mjs
HT_STREAM=1 uv run harness-tester explore --runs 40 -- node examples/anthropic_sdk/harness.mjs
```

What the SDKs do under faults:

- Injected 500s and lost replies are retried inside the SDK (`max_retries=2`, 0.5s to 8s backoff).
  Each retry is its own `model_call` event. Three in a row exhaust the retries and the harness exits 2.
- A stream cut after the headers is not retried by either SDK. Python raises a raw
  `httpx2.RemoteProtocolError`, which is not an `anthropic.APIError`. Node raises a plain
  `AnthropicError("terminated")`, which is not an `APIError`. A harness that catches only
  `APIError` crashes on a cut stream.
- Truncated tool input in a stream does not raise. Both SDKs partial-parse `input_json_delta` and
  return an object that is missing fields (`{}` here), so the harness has to validate `input` itself.
  Here the payments API rejects it with 400 and the model is asked again.
