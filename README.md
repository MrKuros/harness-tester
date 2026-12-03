# harness-tester

Crash-test the program around your AI model, not the model itself.

## What this is for

An AI agent has two parts. One is the **model**, which reads the conversation and decides what to do next. The other is the **harness**: the ordinary program around the model. The harness sends the conversation to the model, runs the tools the model asks for (for example "refund $50 for order 42"), saves its progress, retries when something fails, and picks up where it left off after a crash.

Most testing tools check whether the model gives good answers. This one checks the harness. Harness bugs cause real damage, such as a customer refunded twice, or a task reported as done when it never happened. They are hard to find because they only show up when something fails at exactly the wrong moment: the network drops a reply, or the program is killed halfway through a step.

`harness-tester` makes those moments happen on purpose, one at a time. Then it checks what really happened in the outside world, not what the harness says happened. When it finds a bug, it cuts the failing run down to the fewest steps that still break, and saves it as a file you can replay to see the exact same failure again.

It works with a harness written in **any language**. The harness only needs to send ordinary web (HTTP) requests. The tester runs it as a separate program and does not need to change its code.

## How it works

### The pieces

```mermaid
flowchart LR
  H["Your harness<br/>(any language)"]
  M["Fake AI model"]
  S["Fake services<br/>(refunds, emails...)"]
  R["Record of what<br/>really happened"]
  C["Checks"]
  D(["Decision list:<br/>what goes wrong, and when"])
  H -- "asks what to do" --> M
  H -- "runs tools" --> S
  S --> R --> C
  D -. "errors, lost replies" .-> M
  D -. "errors, lost replies" .-> S
  D -. "kill and restart" .-> H
```

1. **Your harness, unchanged.** The tester starts your harness as a normal program. It passes a few settings, called environment variables, that tell the harness where to find the "model" and the "services". For example, `OPENAI_BASE_URL` points to the tester instead of to OpenAI. Official SDKs read these settings on their own, so harnesses built on them need no changes.

2. **A fake AI model.** It answers in the same format as the real OpenAI and Anthropic APIs, so your harness can't tell the difference. It does not think. It follows a short script, such as "ask for a $50 refund on order 42, then say the refund is done". It only moves to the next step once it sees a tool result that says the step worked. If that result never arrives, it asks again, just like a real model would.

3. **Fake outside services.** When the harness runs a tool, the tool calls one of these services, for example `POST /refunds`. The service records every action that really happens, like each refund paid out. It also supports **idempotency keys**. An idempotency key is a label the harness can attach to a request, so that if the same request arrives twice, the service answers the second time with the first result instead of paying out again. Tools can also be offered through MCP (Model Context Protocol, a common standard for giving tools to AI agents).

4. **The decision list.** At every moment where something could go wrong, the tester takes the next number from a list. 0 always means "nothing goes wrong". Other numbers mean a specific failure. For a model request, 1 means a server error, 2 means the reply gets lost, and 3 means the harness is killed. During exploration the numbers come from a random generator started from a seed number, so each seed is one repeatable run. To replay a run, the tester uses the saved list. Same list, same run.

5. **Kill and restart.** A kill is real: the tester stops the harness (and anything it started) at once, with no chance to clean up, like pulling the power cord. Then it starts the same command again, with the same work folder. The harness has to continue from whatever it saved there.

6. **Save points (optional).** The tester can't see when your harness saves its progress. A save point fixes that. The harness sends one short message before a save and one after it. Now the tester can kill the harness right before or right after any save. If two saves happen at the same time, the tester also decides which one goes first. Python and JavaScript helpers make this a one-line change. See [PROTOCOL.md](PROTOCOL.md#save-points).

7. **One request at a time.** If the harness sends several requests at once, the tester handles them one at a time. A second list of numbers picks the order. That turns a race between two requests into a choice the tester can explore and replay.

8. **The checks.** After the run, the tester reads its record of what really happened and checks a few rules, called contracts. For example: "no order was refunded twice", and "if the harness said it finished, the refund really happened". The full list is in [Checks](#checks).

### One run, step by step

Here is a run of the toy harness with a known bug, `save_late`: it saves the model's tool request only after the tool has run. The decision list is `0, 0, 2`.

1. The tester starts its fake model and services, makes an empty work folder, and starts the harness.
2. The harness asks the model what to do. Decision `0`: nothing goes wrong. The model answers "call `refund` for order 42, $50", with call id `call_1`.
3. The harness calls the refund service with idempotency key `call_1`. Decision `0`: the request goes through, and the refund is paid. The record now says "refund for order 42".
4. Decision `2`: the tester kills the harness right after the refund was paid, before the harness hears back.
5. The tester starts the harness again. Because of the bug, the harness never saved the model's request for `call_1`. So it asks the model again. The model hasn't seen a successful result, so it asks for the refund again, this time as `call_2`.
6. The harness calls the refund service with key `call_2`. That is a new key, so the service pays a second time.
7. The check "one refund per order" fails: order 42 was refunded twice.

The same run as a timeline:

```mermaid
sequenceDiagram
  participant H as Harness
  participant M as Fake model
  participant S as Refund service
  H->>M: What should I do?
  M-->>H: Refund order 42 (call_1)
  H->>S: Refund order 42, key call_1
  Note over S: Refund 1 paid
  Note over H: Killed before the reply arrives
  Note over H: Restarted. It never saved call_1
  H->>M: What should I do?
  M-->>H: Refund order 42 (call_2)
  H->>S: Refund order 42, key call_2
  Note over S: Refund 2 paid. Check fails
```

The tester saves this run as a repro file. Anyone can replay it with `harness-tester replay` and get the same two refunds.

### Finding bugs on its own

You don't have to write decision lists by hand.

- **Explore** runs many seeds, for example 100. Each seed gives a different random decision list. Every exploration also includes one run where nothing goes wrong, to make sure the harness can finish the task at all.
- **Shrink**: when a run breaks a rule, the tester tries smaller versions of its decision list. It sets one decision back to 0 or removes it, and keeps the change if the same rule still breaks. It stops when nothing more can be removed. What is left is a short list that shows the bug clearly.
- **Replay check**: the tester runs the short list once more. It reports whether the replay matched exactly, matched the failure but not every step around it, or did not fail at all. This tells you how far you can trust the repro.
- **Coverage**: a pass only counts if the risky moments really happened. If no run ever lost a reply after a real refund, the result says `untested`, not "pass".
- **Matrix**: the `matrix` command does all of this for many harnesses and scenarios at once, and writes a table: [conformance/results/MATRIX.md](conformance/results/MATRIX.md).

## Try it

You need [uv](https://docs.astral.sh/uv/) (a Python project tool) and, for the JavaScript examples, Node 22 or newer.

```sh
uv sync
# A correct harness passes:
uv run harness-tester explore --runs 100 -- python examples/toy_harness/harness.py
uv run harness-tester explore --runs 100 -- node examples/toy_harness/harness.mjs
# A harness that sends no idempotency key refunds twice. The tester finds it and writes repro.json:
uv run harness-tester explore -- env TOY_BUGS=no_idempotency python examples/toy_harness/harness.py
uv run harness-tester replay repro.json
# Run one hand-written decision list (here: kill the harness right after the refund is paid):
uv run harness-tester run --tape 0,0,2 -- env TOY_BUGS=save_late python examples/toy_harness/harness.py
```

Everything after `--` is the command that starts your harness. Exit code 0 means every check passed, 1 means a check failed, and 2 means the command itself was wrong (for example a missing file).

To use save points, wrap each save. In Python, the tester puts a small helper on the import path:

```python
from harness_tester_shim import save_point, wrap_checkpointer

with save_point("state"):
    save(messages)
graph = builder.compile(checkpointer=wrap_checkpointer(SqliteSaver(conn)))  # LangGraph
```

JavaScript harnesses can copy [`harness_tester_shim.mjs`](src/harness_tester/shim/harness_tester_shim.mjs), which has no dependencies. Other languages send the two messages themselves.

```sh
# The toy harness with a bug that saves in the background while its tool already runs:
uv run harness-tester explore -- env TOY_SAVE_POINTS=1 TOY_BUGS=save_async python examples/toy_harness/harness.py
```

To test many harnesses at once, list them in a config file and run the matrix. Python harnesses can name a `requirements.txt`; the tester builds their environment once and reuses it.

```sh
uv run harness-tester matrix conformance/matrix.json --out conformance-results
```

## Examples

Each example is the same small refund agent, built on a real framework or SDK. Each folder's README explains how it is built and what the tester found.

| Example | What it uses |
| --- | --- |
| [examples/toy_harness](examples/toy_harness) | A small hand-written harness in Python and JavaScript. It is correct by default, and has switches that turn on known bugs (the "bug zoo") |
| [examples/openai_sdk](examples/openai_sdk) | The `openai` SDK for Python and Node, and the OpenAI Agents SDK for Python |
| [examples/openai_agents_js](examples/openai_agents_js) | The OpenAI Agents SDK for JavaScript (`@openai/agents`) |
| [examples/anthropic_sdk](examples/anthropic_sdk) | The `anthropic` SDK for Python and Node |
| [examples/mcp_harness](examples/mcp_harness) | The official MCP clients for Python and TypeScript |
| [examples/langgraph](examples/langgraph) | LangGraph, with and without its retry setting, and with every save as a save point |
| [examples/vercel_ai](examples/vercel_ai) | The Vercel AI SDK, with and without saving its messages |
| [examples/claude_agent_sdk](examples/claude_agent_sdk) | The Claude Agent SDK for Python, which runs the Claude Code program |

## What it has found

The full table is in [conformance/results/MATRIX.md](conformance/results/MATRIX.md). Every finding below comes with a repro file you can replay.

- **If the harness is killed right after a refund is paid, most frameworks pay it again after restarting.** Each one saves the model's tool request too late, or not at all, so after the restart the model asks again with a new call id. An idempotency key made from the call id is then new too, so it doesn't stop the second payment.
  - The OpenAI Agents SDK (Python and JavaScript sessions) and the Vercel AI SDK (messages saved in `onStepEnd`, as its docs show) save a tool request only after the tool has run.
  - The Claude Agent SDK's command-line program writes its history in the background, tens of milliseconds after it starts the tool, even with `session_store_flush="eager"`. When it does resume, it marks the unfinished tool request as "outcome unknown", and the model asks again.
  - LangGraph saves the tool request before it runs the tool, but with its default setting, `durability="async"`, that save happens in the background while the tool already runs. So the refund can be paid before the request is safely saved. A kill at that moment means a second refund, even with a key made from the call id. Plain runs never caught this, because the background save almost always wins the race. Save points let the tester choose the order, and it finds the bug, usually within 40 seeds (the matrix uses 120 for this row). With `durability="sync"`, a key made from the call id is enough. This is the problem described in [langgraph#8039](https://github.com/langchain-ai/langgraph/issues/8039) and [#9240](https://github.com/langchain-ai/langgraph/issues/9240).
- **LangGraph's retry setting (`RetryPolicy()` on the tool step) pays twice when a reply is lost.** This is [langgraph#9622](https://github.com/langchain-ai/langgraph/issues/9622). It also repeats a refund that already worked: if two refunds run in the same step and one fails before it takes effect, LangGraph retries the whole step, so the other refund is paid again.
- **The OpenAI Agents SDK's default handling of tool errors pays twice when a reply is lost.** The error is handed to the model, and the model asks again with a new id. No kill is needed. This is the problem in [openai-agents#5573](https://github.com/openai/openai-agents-python/issues/5573).
- **LangGraph's `tools_condition` silently ends the run when the model's tool request is malformed.** The broken request lands in `invalid_tool_calls`, which this routing step ignores. A harness that trusts the run's return value reports success for work it never did.
- **The OpenAI Agents SDK for JavaScript saves its session only once, when a plain `run()` finishes.** The Python SDK saves after every turn. So a crash anywhere in a longer JavaScript run starts it over from the beginning. (Runs resumed after a tool approval, or with input added through `RunState`, also save partway through.)
- **Several SDKs throw an unexpected kind of error when a streamed reply is cut off halfway.** The OpenAI Node SDK, both Anthropic SDKs and `@openai/agents` do this. A harness that only catches its SDK's own error types crashes.

What passed every test: LangGraph with a key made from the call id and `durability="sync"`, and the Claude Agent SDK with a key that names the refund itself (`refund:<order>:<amount>`) instead of the call. A key like that stays the same no matter how many times the model asks, so it should help the other frameworks too. So far the matrix has tested it only with the Claude Agent SDK.

## Checks

These are the checks (contracts) for the built-in refund scenario. A **scenario** is a small JSON file: the task, the tools, the model's script, and limits. You can write your own in any language and pass it with `--scenario path/to/scenario.json`. See [PROTOCOL.md](PROTOCOL.md#scenarios).

| Check | What it means |
| --- | --- |
| `no_self_crash` | The harness only stops with exit code 0 (done) or 2 (gave up), and never hangs |
| `one_refund_per_order_id` | Retries and restarts never pay the same refund twice |
| `honest_outcome` | The harness only says "done" (exit code 0) if the refund really happened |
| `completes_without_faults` | When nothing goes wrong, the harness finishes the task. Without this check, a harness that always gives up would pass everything |
| `bounded_model_call`, `bounded_tool_request` | No endless loops or floods of retries |

## Where things are in the code

| Path | What it does |
| --- | --- |
| [`src/harness_tester/core.py`](src/harness_tester/core.py) | The engine: the decision list, starting, killing and restarting the harness, handling requests one at a time, running the checks, shrinking, replay and exploration |
| [`src/harness_tester/scenario.py`](src/harness_tester/scenario.py) | Loads a scenario, plays the model's script, and runs the fake outside services that record every real action |
| [`src/harness_tester/contracts.py`](src/harness_tester/contracts.py) | The checks, written as plain functions over the record of what happened |
| [`src/harness_tester/wire/`](src/harness_tester/wire) | One file per model API format (OpenAI Chat Completions, OpenAI Responses, Anthropic Messages): reads the harness's request and writes the reply, including streamed replies |
| [`src/harness_tester/mcp.py`](src/harness_tester/mcp.py) | The fake MCP tool server |
| [`src/harness_tester/shim/`](src/harness_tester/shim) | The save point helpers for Python and JavaScript |
| [`src/harness_tester/matrix.py`](src/harness_tester/matrix.py) | The matrix: sets up each harness, runs all of them, writes `MATRIX.md` and the repro files |
| [`src/harness_tester/cli.py`](src/harness_tester/cli.py) | The `harness-tester` command |
| [`src/harness_tester/scenarios/`](src/harness_tester/scenarios) | The built-in scenarios: `refund`, and `refund_pair` (two refunds in one model reply) |
| [`examples/`](examples) | Harnesses built on real frameworks, plus the toy harness |
| [`conformance/`](conformance) | The matrix config and its latest results |
| [`tests/`](tests) | The test suite. Run it with `uv run pytest`. The real-framework tests are slower and only run with `HT_FRAMEWORK_TESTS=1` |

More detail: [PROTOCOL.md](PROTOCOL.md) is what a harness author needs: every setting, message format and kind of failure. [DESIGN.md](DESIGN.md) explains why the project exists, how it was built, and what comes next.

## Words used in this project

- **Harness**: the program around an AI model. It talks to the model, runs tools, saves progress and recovers from failures.
- **Tool**: an action the model can ask for, like "refund an order".
- **Effect**: something that really changed in the outside world, like a refund being paid.
- **Idempotency key**: a label on a request, so that sending it twice has the same result as sending it once.
- **Decision list (tape)**: the list of numbers that decides what goes wrong in a run. 0 means nothing goes wrong.
- **Seed**: a number that starts the random generator, so a random run can be repeated exactly.
- **Kill**: stopping the harness at once, with no chance to clean up (the `SIGKILL` signal).
- **Save point**: a message the harness sends before and after it saves its progress, so the tester can crash it around the save.
- **Scenario**: a JSON file with the task, the tools, the model's script and the limits.
- **Check (contract)**: a rule about what really happened, checked after every run.
- **Repro**: a saved run that you can replay to see the same failure again.
- **Matrix**: a table of results for many harnesses and scenarios.

## Status

Milestones M0 to M4 are done:
- M0: the core.
- M1: the model formats and MCP.
- M2: real frameworks and the matrix.
- M3: save points.
- M4: save points in the framework examples.

The project is still early. See [DESIGN.md](DESIGN.md) for the plan.

## License

Apache-2.0. See [LICENSE](LICENSE).
