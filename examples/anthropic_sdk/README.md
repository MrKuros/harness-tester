# Harness on the official Anthropic SDKs

This example is the refund agent from `examples/toy_harness`, but it talks to the model through
Anthropic's official SDKs for Python and Node. The SDKs retry most errors on their own. The tester
found two traps. When a streamed reply is cut off, the SDKs do not retry it, and older versions throw
an error type that a harness may not expect. When the tool input in a stream is cut off, the SDKs
return an incomplete object and raise no error at all.

## How it is built

An SDK (software development kit) is the code library a company publishes so programs can call its
service. This example uses `anthropic` 2.25.0 for Python and `@anthropic-ai/sdk` 1.25.0 for Node, with
no changes.

Both SDKs read two settings from the environment:

- `ANTHROPIC_BASE_URL`: where to send requests. The tester sets it to the root address of its fake
  model server. The SDK adds `/v1/messages` to it.
- `ANTHROPIC_API_KEY`: the key the SDK sends with each request.

`HT_STREAM=1` turns on streaming. Streaming means the model's reply arrives in small pieces while it
is being written, instead of all at once at the end.

## Run

```sh
uv venv /tmp/anth && uv pip install -p /tmp/anth/bin/python -r examples/anthropic_sdk/requirements.txt
uv run harness-tester explore --runs 40 -- /tmp/anth/bin/python examples/anthropic_sdk/harness.py
HT_STREAM=1 uv run harness-tester explore --runs 40 -- /tmp/anth/bin/python examples/anthropic_sdk/harness.py

# Node 22+
(cd examples/anthropic_sdk && npm install)
uv run harness-tester explore --runs 40 -- node examples/anthropic_sdk/harness.mjs
HT_STREAM=1 uv run harness-tester explore --runs 40 -- node examples/anthropic_sdk/harness.mjs
```

## What the SDKs do when things go wrong

- **Server errors and lost replies.** The tester can answer a model call with a server error (HTTP
  500), or drop the connection so the reply never arrives. The SDK retries both by itself. It tries
  up to 2 more times (`max_retries=2`). Before each new try it waits a little longer, from 0.5 s up
  to 8 s. This is called backoff. Each retry shows up in the tester as its own `model_call` event.
  If three tries in a row fail, the SDK stops trying and raises an error. The harness then asks once
  more. If that fails too, it exits with code 2. Code 2 means "I gave up, and I know the task failed."
- **A stream cut off in the middle.** Here the reply starts normally, with its headers (the first
  part of a reply, which says the reply is on its way). Then the connection closes halfway through.
  Neither SDK retries this. Both raise `APIConnectionError`, which is an `APIError`, so the harness
  asks once more itself.

  Older versions raised an error that is not an `APIError`. A harness that catches only `APIError`
  crashes there when a stream is cut:
  - Python before 2.17.0 raises a raw `httpx2.RemoteProtocolError`.
  - Node before 1.17.0 raises a plain `AnthropicError("terminated")`.
- **Tool input cut off in a stream.** In a stream, the tool's input (its arguments, such as the
  order id and the amount) also arrives in pieces (`input_json_delta`). When those pieces are cut
  off, neither SDK raises an error. Both SDKs read whatever part arrived and return an object with
  fields missing (`{}` here). So the harness has to check `input` itself. In this example the
  payments API rejects the incomplete input with a 400 error ("bad request"), and the harness asks
  the model again.
