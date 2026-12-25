# harness-tester

[![CI](https://github.com/MrKuros/harness-tester/actions/workflows/ci.yml/badge.svg)](https://github.com/MrKuros/harness-tester/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/MrKuros/harness-tester)](https://github.com/MrKuros/harness-tester/releases)
[![License: Apache-2.0](https://img.shields.io/badge/license-Apache--2.0-blue)](LICENSE)
![Python 3.12+](https://img.shields.io/badge/python-3.12%2B-blue)

Crash-tests the program around an AI model: the part that calls the model, runs tools and saves progress, often called a harness. The tester starts your program against a fake model and fake services, makes things go wrong (errors, lost replies, kills), and checks what really happened. Each failure becomes a file you can replay. No API keys, any language that speaks HTTP.

```mermaid
flowchart LR
  H["Your program<br/>(any language)"]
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

**[Documentation](https://mrkuros.github.io/harness-tester/docs/)** · **[Showdown: Claude Code, Codex, opencode and Goose](https://mrkuros.github.io/harness-tester/)**

## Quick start

Needs [uv](https://docs.astral.sh/uv/). Tested on Linux; on Windows, use WSL.

```sh
uv tool install git+https://github.com/MrKuros/harness-tester@v0.19.0
harness-tester explore -- python3 my_program.py
```

Your program has to take its task and addresses from the tester: [Test your program](https://mrkuros.github.io/harness-tester/docs/test-your-program/). Using a coding agent? Run `harness-tester skill` in your project, then ask it to test your program.

To see a failure first, run an example with a bug. It is killed right after a refund, starts again, and pays a second time:

```sh
git clone https://github.com/MrKuros/harness-tester && cd harness-tester
uv run harness-tester explore -- env TOY_BUGS=no_idempotency python3 examples/toy_harness/harness.py
uv run harness-tester replay repro.json
```

With `--html report.html` you get the result as a web page:

![A run in the report: the program is killed right after a refund, starts again, and the refund happens a second time](docs/report.png)

## On GitHub

One step tests your program on every pull request:

```yaml
- uses: MrKuros/harness-tester@v0.19.0
  with:
    command: python3 my_program.py
```

The command and what your program prints end up in the uploaded report, so pass secrets through the step's `env:`. More: [Many programs and CI](https://mrkuros.github.io/harness-tester/docs/many-programs-and-ci/).

## Showdown

Four coding agents do the same task with the same fake model: **[mrkuros.github.io/harness-tester](https://mrkuros.github.io/harness-tester/)**. Killed right after a refund, or when its reply is lost, all four pay it again. With a tool to look refunds up, Claude Code, Codex and opencode stop paying twice after a kill, because they show the model the interrupted call and our scripted model checks first. Goose drops that call and pays again ([goose#13739](https://github.com/aaif-goose/goose/issues/13739)).

## Findings

[All results](conformance/results/MATRIX.md), each failure with a file to replay. An idempotency key is a label on a request, so that sending it twice acts like once.

**Paid twice**

- **Killed after a refund is paid.** After the restart the model asks again, with a new call id. The OpenAI Agents SDK (Python and JS), the Vercel AI SDK (saving in `onStepEnd`) and LangGraph with the default `durability="async"` save the tool request too late ([langgraph#9240](https://github.com/langchain-ai/langgraph/issues/9240), [#8039](https://github.com/langchain-ai/langgraph/issues/8039)). The Claude Agent SDK saves it in time since CLI 2.1.349, but a key made from the call id still changes when the model asks again.
- **The reply is lost.** LangGraph's `RetryPolicy()` ([#9622](https://github.com/langchain-ai/langgraph/issues/9622)) and the default tool-error handling of the OpenAI Agents SDK ([#5573](https://github.com/openai/openai-agents-python/issues/5573), closed in 0.25.0 by rewording the error text) pay again. No kill needed.
- **Two answers to one approval.** After a kill right after an approved refund, LangGraph still shows the question as open, so the usual loop asks again. If the answer is now "no", the model is told so, tries again, and the order is refunded twice, even with a key. Save the answer yourself under the interrupt id.
- **A repeated call id, Vercel AI SDK.** On Chat Completions, two calls with one id go back to the model as two copies of the first (`convertLanguageModelContent` finds calls by id), so the second refund is paid again.

**Says done, but isn't**

- **An empty model reply counts as the answer** in LangGraph, the OpenAI Agents SDK (Python and JS), the Vercel AI SDK and Codex. The Claude Agent SDK, Claude Code, Goose and opencode ask the model again.
- **opencode 2.6.7 exits 0 on an empty reply marked as a tool call.** Fixed within an hour of our report ([opencode#76164](https://github.com/anomalyco/opencode/issues/76164)).
- **LangGraph's `tools_condition` ignores `invalid_tool_calls`** and ends the run as if it succeeded.
- **A key made from the call id alone.** Some providers repeat ids ([example](https://community.openai.com/t/chatgpt-occasionally-reuses-tool-ids-in-the-same-session/577207)). The service then answers the second refund with the first one's result. Hits LangGraph keyed by `tool_call_id`, and the Vercel AI SDK. Build the key from the task (`refund:<order>:<amount>`).

**Stops, or doesn't**

- **Ctrl-C doesn't stop a sync tool that is already running** in the OpenAI Agents SDK (Python) and in the Claude Agent SDK's in-process MCP tools. A retry inside the tool pays after the Ctrl-C. Use async tools, or check for cancellation in the tool.
- **One 503 from a tool ends a LangGraph run.** `ToolNode` raises every tool error again except bad arguments (langgraph-prebuilt 1.1.3). `RetryPolicy()` plus a key fixes this and the lost reply.
- **A call to an unknown tool ends an OpenAI Agents SDK run**, unless you set `tool_not_found_behavior="return_error_to_model"` ([#3459](https://github.com/openai/openai-agents-python/issues/3459)).
- **opencode ends with an error** when the model repeats a call id. Nothing is paid twice.
- **`@openai/agents` (JS) saves the session only when `run()` finishes**, so a crash starts the task over.
- **OpenAI Node and `@openai/agents` throw an unexpected error type** when a stream is cut off. The Anthropic SDKs did too, before Python 2.17.0 and Node 1.17.0.

Never paid twice after a kill or a lost reply: LangGraph with `durability="sync"` and a key that stays the same, and the Claude Agent SDK with key `refund:<order>:<amount>`.

## Examples

Start with [minimal](examples/minimal): the smallest programs that pass, in Python and JavaScript. The same refund agent on other stacks: [toy_harness](examples/toy_harness) (with bugs you can switch on), [openai_sdk](examples/openai_sdk), [openai_agents_js](examples/openai_agents_js), [anthropic_sdk](examples/anthropic_sdk), [mcp_harness](examples/mcp_harness), [langgraph](examples/langgraph), [vercel_ai](examples/vercel_ai), [claude_agent_sdk](examples/claude_agent_sdk). Coding agents: [claude_code_cli](examples/claude_code_cli), [codex_cli](examples/codex_cli), [opencode](examples/opencode), [goose](examples/goose).

## Related work

- [agent-crashtest](https://github.com/trailofblocks/agent-crashtest): makes MCP tool calls fail for your agent, and kills its own demo agents. It does not shorten failures.
- [mcpfault](https://github.com/susmitbanerjee/mcpfault): sits between your agent and its MCP servers, makes calls fail and checks what happened on the server. Uses the real model.
- [faultline-agent](https://github.com/ankitgoelcmu/faultline-agent): adds lost replies, errors and old data to the τ²-bench benchmark, to measure how models cope.
- [Resume Means Resume](https://arxiv.org/abs/2608.03836): a study that crashes five workflow frameworks. The `same_end_state` check and the second-approval run come from its ideas.
- [Permission to Retry](https://arxiv.org/abs/2610.31916) and [Idempotency Is Not Recovery](https://arxiv.org/abs/2611.23353): when a retry may reuse an approval, and why removing duplicates is not enough.

More: [Why it exists](https://mrkuros.github.io/harness-tester/docs/why/).

## Project

Early: any version before 1.0 may break things. [Changes](CHANGELOG.md) · [Contributing](CONTRIBUTING.md) · [Security](SECURITY.md) · [Apache-2.0](LICENSE)
