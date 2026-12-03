# harness-tester

Crash-test your AI agent harness — the runtime around the model — not the model.

`harness-tester` runs your harness as a child process, plays the model with a script, and puts fake external services in front of its tools. It then injects faults at the moments that break real harnesses:

- malformed tool arguments and model errors
- a tool that fails before its effect
- an effect that is applied but whose response is lost
- a model reply that is lost on the way back
- `SIGKILL` before or after an effect, followed by a restart
- `SIGKILL` before or after any of the harness's own saves (checkpoints, sessions), and races between a background save and the next step, once the harness marks its saves as [save points](PROTOCOL.md#save-points)

Afterwards it checks what actually happened in the world, not what the harness claims. When a check fails, it shrinks the run to the smallest sequence of decisions that still breaks it and writes a repro you can replay exactly.

It works with a harness in **any language**: the harness only needs to talk HTTP. See [PROTOCOL.md](PROTOCOL.md). It fakes three model APIs (OpenAI Chat Completions, OpenAI Responses and Anthropic Messages, each streaming and not) and an MCP tool server. Harnesses built on the official SDKs run unmodified:

| Example | What it uses |
| --- | --- |
| [examples/openai_sdk](examples/openai_sdk) | `openai` for Python and Node (chat or Responses, streaming or not), and the OpenAI Agents SDK |
| [examples/openai_agents_js](examples/openai_agents_js) | the OpenAI Agents SDK for JavaScript (`@openai/agents`) |
| [examples/anthropic_sdk](examples/anthropic_sdk) | `anthropic` for Python and Node |
| [examples/mcp_harness](examples/mcp_harness) | the official MCP clients for Python and TypeScript |
| [examples/langgraph](examples/langgraph) | LangGraph: `StateGraph` + `ToolNode` + `SqliteSaver`, with and without `RetryPolicy`, optionally with every checkpoint write as a save point |
| [examples/vercel_ai](examples/vercel_ai) | the Vercel AI SDK (`ai` 7, `ToolLoopAgent`), with and without saved messages |
| [examples/claude_agent_sdk](examples/claude_agent_sdk) | the Claude Agent SDK for Python, which drives the Claude Code CLI |

What it has found in real frameworks (full table: [conformance/results/MATRIX.md](conformance/results/MATRIX.md)):
- **A kill right after a tool's effect duplicates it in every framework's persistence pattern; LangGraph avoids it only with `durability="sync"`.**
  - The OpenAI Agents SDK (Python and JS sessions) and the Vercel AI SDK (messages saved in `onStepEnd`, as documented) store a tool call only after the tool has run.
  - The Claude Agent SDK's CLI writes its transcript asynchronously, tens of milliseconds after it starts the tool, even with `session_store_flush="eager"`. When it does resume, it closes the interrupted call with an "outcome unknown" error and the model asks again.
  - Either way, the restarted agent gets a new call id, so a key based on the call id doesn't help.
  - LangGraph saves the model's reply (with the call id) as a checkpoint write before the next step. With the default `durability="async"` that write runs in the background while the tools node already runs, so the effect can happen before the call id is durable; a crash there duplicates the refund even with a call-id key. With save points the tester controls that race and finds it, usually within 40 seeds (the matrix runs 120 for this row, because the race sits behind three ordering decisions); without them the background write usually wins, so plain black-box runs pass. With `durability="sync"` a call-id key is enough. This is the class of [langgraph#8039](https://github.com/langchain-ai/langgraph/issues/8039) and [#9240](https://github.com/langchain-ai/langgraph/issues/9240).
- **LangGraph `RetryPolicy()` on a `ToolNode`** repeats a refund whose ack was lost ([langgraph#9622](https://github.com/langchain-ai/langgraph/issues/9622)). It also repeats a refund that already *succeeded* when a sibling call in the same node fails with a `503` before any effect: the retry unit is the whole node.
- **OpenAI Agents SDK default tool errors** ([openai-agents#5573](https://github.com/openai/openai-agents-python/issues/5573) class): the error is handed to the model, the model calls again with a new id, and the refund happens twice. It needs no kill, only a lost ack.
- **LangGraph `tools_condition`** ends the graph silently when the model's tool arguments are malformed (they land in `invalid_tool_calls`). A harness that trusts `invoke()` returning reports success for work it never did.
- **The OpenAI Agents SDK for JavaScript writes its session once, when a plain `run()` completes** (the Python SDK writes each turn). A crash anywhere in a multi-turn run starts it over from the task. Seen through save points. Runs resumed after a tool approval, or with input staged through `RunState`, also write mid-run.
- Harnesses that catch only their SDK's error classes crash on a cut stream: the OpenAI Node SDK, both Anthropic SDKs and `@openai/agents` raise other error types for it.

What passed every fault: LangGraph with a call-id key and `durability="sync"` (also under save points), and the Claude Agent SDK with a key that names the effect rather than the call (`refund:<order>:<amount>`). A key like that is not tied to one call id, so it should help the other frameworks too; the matrix has only tested it with the Claude Agent SDK so far.

## Try it

```sh
uv sync
# A correct harness passes:
uv run harness-tester explore --runs 100 -- python examples/toy_harness/harness.py
uv run harness-tester explore --runs 100 -- node examples/toy_harness/harness.mjs
# A harness that forgets idempotency keys refunds twice:
uv run harness-tester explore -- env TOY_BUGS=no_idempotency python examples/toy_harness/harness.py
uv run harness-tester replay repro.json
# Run one hand-written decision tape (here: kill right after the refund takes effect):
uv run harness-tester run --tape 0,0,2 -- env TOY_BUGS=save_late python examples/toy_harness/harness.py
```

Exit code 1 means a contract was violated.

A harness's own saves are invisible to the tester until it marks them. A save point is two HTTP requests around the save ([PROTOCOL.md](PROTOCOL.md#save-points)). Python harnesses can use the bundled stdlib helper, which the tester puts on `PYTHONPATH`, and JavaScript harnesses the dependency-free `src/harness_tester/shim/harness_tester_shim.mjs`:

```python
from harness_tester_shim import save_point, wrap_checkpointer

with save_point("state"):
    save(messages)
graph = builder.compile(checkpointer=wrap_checkpointer(SqliteSaver(conn)))  # LangGraph
```

```sh
# The toy harness that saves the model's reply in the background, as LangGraph's async durability does:
uv run harness-tester explore -- env TOY_SAVE_POINTS=1 TOY_BUGS=save_async python examples/toy_harness/harness.py
```

To compare many harnesses at once, list them in a config and run the conformance matrix. It runs every harness against every scenario, writes `MATRIX.md` (a pass/fail table per contract), and saves a replayable repro for each failure. Python harnesses can name a `requirements.txt`; the tester builds the venv once and caches it.

```sh
uv run harness-tester matrix conformance/matrix.json --out conformance-results
```

A contract shows as `untested` when the runs never reached the states it is about (for example, no fault after a real effect), so a pass always means the risky case was exercised.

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

Early: M0 to M4 are done (black box, wire formats and MCP, real frameworks and the conformance matrix, save points, save points in the framework examples). See [DESIGN.md](DESIGN.md) for the architecture and roadmap.

Tests: `uv run pytest`. They include a "bug zoo": a toy harness with switchable, known harness bugs, each of which the tool must find and shrink.

## License

Apache-2.0. See [LICENSE](LICENSE).
