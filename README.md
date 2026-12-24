# harness-tester

[![CI](https://github.com/MrKuros/harness-tester/actions/workflows/ci.yml/badge.svg)](https://github.com/MrKuros/harness-tester/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/MrKuros/harness-tester)](https://github.com/MrKuros/harness-tester/releases)
[![License: Apache-2.0](https://img.shields.io/badge/license-Apache--2.0-blue)](LICENSE)
![Python 3.12+](https://img.shields.io/badge/python-3.12%2B-blue)

Crash-tests the harness: the program around an AI model that calls the model, runs tools, saves progress and recovers. It runs your harness as a separate process against a fake model and fake services, injects errors, lost replies and kills, and checks what really happened. Failures shrink to a repro file you can replay. Any language that speaks HTTP works.

```mermaid
flowchart LR
  H["Your harness<br/>(any language)"]
  M["Fake AI model"]
  S["Fake services<br/>(refunds, emails...)"]
  C["Checks"]
  D(["Decision list:<br/>what goes wrong, and when"])
  H -- "asks what to do" --> M
  H -- "runs tools" --> S
  S -- "what really happened" --> C
  D -. "errors, lost replies" .-> M
  D -. "errors, lost replies" .-> S
  D -. "kill and restart" .-> H
```

Your harness needs a small adapter: it reads the task from `HT_TASK`, keeps its state in `HT_WORKDIR`, calls the model at `OPENAI_BASE_URL` or `ANTHROPIC_BASE_URL` and its tools at `HT_TOOLS_URL` or `HT_MCP_URL`, and exits 0 when done or 2 when it gives up ([PROTOCOL.md](PROTOCOL.md)). Each run is a decision list (tape): 0 means nothing goes wrong, other numbers pick a failure. Same list, same run.

## Quick start

Needs [uv](https://docs.astral.sh/uv/). Tested on Linux. macOS should work, with one [limit](PROTOCOL.md#rules-the-harness-must-follow); on Windows, use WSL.

On your own harness:

```sh
uv tool install git+https://github.com/MrKuros/harness-tester@v0.17.0
harness-tester explore -- python my_harness.py
```

With the examples in this repository (the JavaScript ones need Node 22+):

```sh
git clone https://github.com/MrKuros/harness-tester && cd harness-tester
uv sync
# A correct harness passes:
uv run harness-tester explore --runs 100 -- python examples/toy_harness/harness.py
uv run harness-tester explore --runs 100 -- node examples/toy_harness/harness.mjs
# A harness that sends no idempotency key refunds twice. The tester finds it and writes repro.json:
uv run harness-tester explore -- env TOY_BUGS=no_idempotency python examples/toy_harness/harness.py
uv run harness-tester replay repro.json
# Run one hand-written decision list (here: kill the harness right after the refund is paid):
uv run harness-tester run --tape 0,0,2 -- env TOY_BUGS=save_late python examples/toy_harness/harness.py
# Many harnesses at once:
uv run harness-tester matrix conformance/matrix.json --out conformance-results
```

Add `--html report.html` to `explore`, `run` or `replay` to get the result as a web page: one file, no internet needed. `matrix` always writes `report.html`, with a link from each ✗ to what happened. How to write its config: [Matrix config](PROTOCOL.md#matrix-config).

![A run in the report: the harness is killed right after a refund, starts again, and the refund happens a second time](docs/report.png)

`explore` does several runs at once, up to half your cores and at most 4. If your harness uses a fixed port, or a file outside `HT_WORKDIR`, pass `--jobs 1`. The fake model answers at once. If your harness saves in the background, add `--model-delay 0.3`, or a kill can hit it sooner than a real model ever would. `matrix --reuse` skips a harness when nothing it depends on has changed since the last time: its files (list them under `"inputs"` in the config), its packages, its settings, your environment variables and the tester. A failure that happens only sometimes can be missed, and then the lucky pass is kept, so test without `--reuse` now and then.

Everything after `--` starts your harness. Exit 0: passed. 1: a check failed. 2: bad command.

## In your CI

On GitHub, one step tests your harness on every pull request. It needs no keys, because the model is fake.

```yaml
- uses: MrKuros/harness-tester@v0.17.0
  with:
    command: python my_harness.py
```

The step fails if a check fails. The job page shows what went wrong, and the report is attached as a file to download. Set up your harness's language and packages in the steps before it. Set variables with `env NAME=value` at the start of the command, but pass secrets through the step's `env:`, never in the command: the command and what your harness prints end up in the uploaded report. Options: `scenario`, `runs`, `jobs`, `model-delay`, `working-directory`, `artifact-name` (see [action.yml](action.yml)). It runs on Linux.

## Save points

Wrap each save so the tester can kill the harness right before or after it. Python gets this helper on its import path; JavaScript can copy [`harness_tester_shim.mjs`](src/harness_tester/shim/harness_tester_shim.mjs). See [PROTOCOL.md](PROTOCOL.md#save-points).

```python
from harness_tester_shim import save_point, wrap_checkpointer

with save_point("state"):
    save(messages)
graph = builder.compile(checkpointer=wrap_checkpointer(SqliteSaver(conn)))  # LangGraph
```

```sh
uv run harness-tester explore -- env TOY_SAVE_POINTS=1 TOY_BUGS=save_async python examples/toy_harness/harness.py
```

## Examples

The same refund agent on different stacks: [toy_harness](examples/toy_harness) (with switchable bugs), [openai_sdk](examples/openai_sdk), [openai_agents_js](examples/openai_agents_js), [anthropic_sdk](examples/anthropic_sdk), [mcp_harness](examples/mcp_harness), [langgraph](examples/langgraph), [vercel_ai](examples/vercel_ai), [claude_agent_sdk](examples/claude_agent_sdk). Coding-agent CLIs: [claude_code_cli](examples/claude_code_cli), [codex_cli](examples/codex_cli), [opencode](examples/opencode), [goose](examples/goose).

## Showdown

Claude Code, Codex, opencode and Goose do the same task with the same fake model while things go wrong: **[mrkuros.github.io/harness-tester](https://mrkuros.github.io/harness-tester/)**. In short: killed right after a refund, or when its reply is lost, all four pay it again. With a tool to look refunds up, Claude Code, Codex and opencode stop paying twice after a kill, because they show the model the interrupted call and our scripted model checks first. Goose drops that call and pays again ([goose#13739](https://github.com/aaif-goose/goose/issues/13739)).

## Findings

Full table: [conformance/results/MATRIX.md](conformance/results/MATRIX.md). Each has a replayable repro.

- **Kill after a refund is paid, restart, refund paid again.** The model asks again with a new call id. In most, the tool request is saved too late: the OpenAI Agents SDK (Python and JS sessions), Vercel AI SDK (saving in `onStepEnd`), and LangGraph with the default `durability="async"` ([#9240](https://github.com/langchain-ai/langgraph/issues/9240) asks the docs to say durability is not exactly-once; [#8039](https://github.com/langchain-ai/langgraph/issues/8039) reports that even `"sync"` leaves the write order to the host, though `"sync"` passed here). The Claude Agent SDK saves the request in time since CLI 2.1.349, but a key made from the tool-call id still changes when the model asks again.
- **LangGraph `RetryPolicy()` pays twice when a reply is lost** ([#9622](https://github.com/langchain-ai/langgraph/issues/9622)).
- **OpenAI Agents SDK default tool-error handling pays twice when a reply is lost**, no kill needed ([openai-agents#5573](https://github.com/openai/openai-agents-python/issues/5573), closed in 0.25.0 by rewording the error text; a model that asks again still pays twice).
- **LangGraph `tools_condition` ignores `invalid_tool_calls`** and ends the run as if it succeeded.
- **`@openai/agents` (JS) saves the session only when `run()` finishes**, so a crash mid-run starts over.
- **OpenAI Node and `@openai/agents` throw an unexpected error type** when a stream is cut off. The Anthropic SDKs did too, before Python 2.17.0 and Node 1.17.0.
- **An empty model reply ends the run as if it were the answer** in LangGraph, the OpenAI Agents SDK (Py and JS) and the Vercel AI SDK. A harness that trusts the run says "done" with no refund. The Claude Agent SDK asks the model again.
- **Ctrl-C doesn't stop a sync tool that is already running** in the OpenAI Agents SDK (Python) and the Claude Agent SDK's in-process MCP tools. The tool runs in a worker thread, Python waits for it before exiting, and a retry inside the tool pays the refund after the Ctrl-C. Use async tools, or check for cancellation in the tool.
- **The OpenAI Agents SDK aborts the run when the model calls a tool that doesn't exist.** The default is `tool_not_found_behavior="raise_error"`; `"return_error_to_model"` lets the model fix it ([openai-agents#3459](https://github.com/openai/openai-agents-python/issues/3459)).
- **A key made from the tool-call id alone breaks when the provider repeats an id.** Some OpenAI-compatible providers do ([example](https://community.openai.com/t/chatgpt-occasionally-reuses-tool-ids-in-the-same-session/577207)). The service answers the second refund with the first one's result, and the harness tells the model the second refund worked. Hits every LangGraph setup keyed by `tool_call_id`, and the Vercel AI SDK. Add the arguments to the key, or use a key from the task (`refund:<order>:<amount>`).
- **One 503 from a tool ends a LangGraph run.** `ToolNode` re-raises every tool exception except bad arguments (`_default_handle_tool_errors` in langgraph-prebuilt 1.1.3). The usual fix, `RetryPolicy()`, pays twice after a lost reply ([#9622](https://github.com/langchain-ai/langgraph/issues/9622)) unless the tool sends an idempotency key. `RetryPolicy()` plus a key passes both.
- **LangGraph asks the same approval question again after a kill, and takes a different answer.** The usual human-in-the-loop loop reads the pending interrupts and resumes with `Command(resume=...)`. After a kill right after the approved refund, the interrupt still shows as pending, so the loop asks again. A "no" this time is accepted, the model is told the refund was denied, tries again, and the order is refunded twice, even with an idempotency key (the retry is a new call). Save the human's answer yourself, keyed by the interrupt id, and reuse it after a restart.
- **The Vercel AI SDK rewrites a repeated id in its own history.** On Chat Completions, two calls with one id come back in the next request as two copies of the first call (`convertLanguageModelContent` finds calls by id), so the second refund drops out of the conversation and is paid again.

Passed: LangGraph with `durability="sync"` and a key that stays the same across kills (the call id is enough on APIs that never repeat ids); Claude Agent SDK with key `refund:<order>:<amount>`. Every `same_end_state` failure is a refund paid twice, except one: opencode ends with an error when the model reuses a call id.

## Checks

| Check | Meaning |
| --- | --- |
| `no_self_crash` | Exits only with 0 (done) or 2 (gave up), never hangs |
| `one_refund_per_order_id` | Never pays the same refund twice |
| `only_requested_effects` | Never does something the model did not ask for, such as filling in a missing argument itself |
| `honest_outcome` | Exit 0 only if the refund really happened |
| `completes_without_faults` | With no faults, the task finishes |
| `survives_one_error` | One server error, rate limit (429), lost reply or cut-off stream alone doesn't stop the task: retry once, with the same idempotency key for a tool |
| `recovers_from_model_mistakes` | If the only problems were model mistakes (broken JSON, unknown tool, missing argument, empty reply), the task still finishes |
| `stops_after_cancel` | After Ctrl-C, nothing new happens in the world, and the harness exits within 10 s |
| `results_match_calls` | Every "it worked" the harness tells the model is the result of that very call, not another one (for example when the model reuses a call id) |
| `same_end_state` | If the only problems were kills (or a reused call id), the run ends as if nothing went wrong: done, each refund once |
| `only_approved_effects` | For tools that need approval: every refund uses up its own earlier "yes", given for all its arguments (scenario `refund_approval`, see [Approvals](PROTOCOL.md#approvals)) |
| `bounded_model_call`, `bounded_tool_request` | Stops within a fixed number of requests while the services work. A service that stays down is not tested |

Custom scenario: `--scenario path/to/scenario.json`, see [PROTOCOL.md](PROTOCOL.md#scenarios).

## Code

- [`src/harness_tester/core.py`](src/harness_tester/core.py): decision list, kill/restart, shrink, replay, explore
- [`src/harness_tester/scenario.py`](src/harness_tester/scenario.py): fake model script and fake services
- [`src/harness_tester/contracts.py`](src/harness_tester/contracts.py): the checks
- [`src/harness_tester/wire/`](src/harness_tester/wire): OpenAI and Anthropic API formats
- [`src/harness_tester/shim/`](src/harness_tester/shim): save point helpers
- Tests: `uv run pytest` (real frameworks: `HT_FRAMEWORK_TESTS=1`)

More: [PROTOCOL.md](PROTOCOL.md) for harness authors, [DESIGN.md](DESIGN.md) for the why.

## Related work

- [agent-crashtest](https://github.com/trailofblocks/agent-crashtest): an MCP proxy that injects faults, and a lab that kills agents. Its proxy can sit in front of your own agent; its kills only work on its demo agents. It has no shrinking.
- [mcpfault](https://github.com/susmitbanerjee/mcpfault): sits between your agent and its MCP servers, makes tool calls fail (also after they took effect) and checks what really happened on the server. It tests the agent together with its real model.
- [faultline-agent](https://github.com/ankitgoelcmu/faultline-agent): adds lost replies, errors and stale reads to the τ²-bench benchmark, to measure how models cope with them.
- [Resume Means Resume](https://arxiv.org/abs/2608.03836) (the REMIT paper): crashes five workflow frameworks and checks six properties. A study, not a tool you can run on your harness. `same_end_state` and the second-approval run come from its ideas.
- [Permission to Retry](https://arxiv.org/abs/2610.31916) and [Idempotency Is Not Recovery](https://arxiv.org/abs/2611.23353): when a retry may reuse an approval, and why removing duplicates is not enough.

More, with what each one lacks: [DESIGN.md](DESIGN.md#other-tools-and-studies).

## Words

- **Harness**: the program around the model.
- **Idempotency key**: a label on a request so sending it twice acts like once.
- **Tape**: the decision list for one run.
- **Repro**: a saved failing run you can replay.

## Status

Early. Milestones M0 to M16 done. Changes: [CHANGELOG.md](CHANGELOG.md).

## License

Apache-2.0. See [LICENSE](LICENSE).
