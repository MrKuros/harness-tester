# harness-tester

Crash-test your AI agent harness — the runtime around the model — not the model.

`harness-tester` runs your harness as a child process, plays the model with a script, and puts fake external services in front of its tools. It then injects faults at the moments that break real harnesses:

- malformed tool arguments and model errors
- a tool that fails before its effect
- an effect that is applied but whose response is lost
- a model reply that is lost on the way back
- `SIGKILL` before or after an effect, followed by a restart

Afterwards it checks what actually happened in the world, not what the harness claims. When a check fails, it shrinks the run to the smallest sequence of decisions that still breaks it and writes a repro you can replay exactly.

It works with a harness in **any language**: the harness only needs to talk HTTP. See [PROTOCOL.md](PROTOCOL.md). Harnesses built on the official OpenAI SDKs run unmodified; see [examples/openai_sdk](examples/openai_sdk).

## Try it

```sh
uv sync
# A correct harness passes:
uv run harness-tester explore --runs 100 -- python examples/toy_harness/harness.py
uv run harness-tester explore --runs 100 -- node examples/toy_harness/harness.mjs
# A harness that forgets idempotency keys refunds twice:
uv run harness-tester explore -- env TOY_BUGS=no_idempotency python examples/toy_harness/harness.py
uv run harness-tester replay repro.json
```

Exit code 1 means a contract was violated.

## Contracts checked (refund scenario)

Scenarios are JSON files (task, tools, scripted model, limits), so you can write your own in any language. See [PROTOCOL.md](PROTOCOL.md#scenarios). Use one with `--scenario path/to/scenario.json`.


| Contract | Meaning |
| --- | --- |
| `no_self_crash` | The harness exits only with 0 (done) or 2 (gave up), and never hangs |
| `one_refund_per_order_id` | Retries and crash recovery never repeat an effect |
| `honest_outcome` | Exit 0 only if the world shows the task done |
| `completes_without_faults` | With no faults, the harness finishes the task (a harness that always gives up fails) |
| `bounded_model_call`, `bounded_tool_request` | No retry storms or endless loops |

## Status

Early (M0). See [DESIGN.md](DESIGN.md) for the architecture and roadmap.

Tests: `uv run pytest`. They include a "bug zoo": a toy harness with switchable, known harness bugs, each of which the tool must find and shrink.

## License

Apache-2.0. See [LICENSE](LICENSE).
