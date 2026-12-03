# Harness tester: design

Status: 2026-12-03. M0 to M4 are done (black box, wire formats and MCP, real frameworks and the conformance matrix, save points, save points in the framework examples). The wire contract for harnesses is in `PROTOCOL.md`.

## Goal

An open-source tool that tests agent **harnesses**: the runtime around the model (loop, tool dispatch, approvals, retries, cancellation, checkpoints, crash recovery). It does not measure model quality or agent task success.

The model is a scripted input generator. The harness is the system under test. Every check is made against the simulated external world, never against what the agent claims.

One-line promise: *find the sequence of model outputs, faults and crashes that breaks your harness, shrink it to a minimal repro, and keep it in CI.*

## Research summary (2026-11-30)

Sources were READMEs, code, docs, papers and issue trackers. Nothing below was run hands-on except where marked as an experiment.

### Prior art

| Project | What it does | What it lacks |
| --- | --- | --- |
| [Crashlab](https://github.com/Mpasha17/crashlab) | Record/replay cassettes; tool and LLM faults; adapters for many frameworks | Real crash/resume ("crashed" = raised exception); "effect committed, ack lost" fault; clock/scheduler control; shrinking; world-state checks |
| [Agent Reliability Lab](https://github.com/Kkiee/agent-reliability-lab) | Replay and chaos on its own sync runtime | Framework adapters, crash/resume, concurrency, shrinking |
| [deterministic-agent-simulator](https://github.com/rouviere-german/deterministic-agent-simulator) | Nearly the full stack: seeded asyncio loop, virtual time, post-commit timeouts, crash/restart, invariants, ddmin shrinking | Tests only its own reference agent, which must be built around injected ports |
| [agent-crashtest](https://github.com/trailofblocks/agent-crashtest) (TypeScript) | MCP proxy with 9 faults including lost response after effect, SIGKILL lab, exactly-once checks | Shrinking; only scripted demo agents |
| [Resume Means Resume](https://arxiv.org/abs/2608.03836) | Conformance campaign on LangGraph, CrewAI, pydantic-graph, LlamaIndex and AutoGen (SIGKILL at every persistence op, six properties); found real violations | A one-off study, not a maintained tool (linked repo returned 404) |
| [Permission to Retry](https://arxiv.org/abs/2610.31916), [Idempotency Is Not Recovery](https://arxiv.org/abs/2611.23353), [agent-runtime-laws](https://github.com/yoheinakajima/agent-runtime-laws) | Narrower contracts (authority on retry, recovery vs dedup, fork/replay safety) | One-off or narrow scope |
| [agentic-chaos](https://github.com/DeepAgentLabs/agentic-chaos), [AgentChaos](https://github.com/IntelligentDDS/AgentChaos) | LLM and tool fault injection, pytest marker | Side-effect and crash semantics |
| [langgraph checkpoint-conformance](https://raw.githubusercontent.com/langchain-ai/langgraph/main/libs/checkpoint-conformance/README.md) | Storage contract of checkpointers | Crash and effect semantics |

Conclusion: the ideas exist in pieces. **What is missing is a reusable, maintained tool that puts real third-party harnesses under controlled scheduling, faults and crashes, shrinks the failures, and publishes a versioned conformance matrix.** That gap is the product.

### Where harness bugs actually come from

- Model output hitting the harness is the top trigger ([arXiv 2607.15684](https://arxiv.org/abs/2607.15684), 255 issues): unexpected tool arguments 24%, template conflicts 19%, empty responses 5%, context overflow 4%. Symptoms: 42% silent, 28% crash, 13% retry loop.
- In [arXiv 2604.08906](https://arxiv.org/abs/2604.08906) (409 bugs), the model-adapter and parsing layer is 25% of bugs and has the lowest test coverage. Concurrency bugs are about 1.5%.
- The issue trackers have many crash/resume and approval bugs, listed under "Seed scenarios".

So the contract catalog leads with model-output robustness and effect/recovery semantics. Concurrency is supported but is not the headline.

### Integration seams per harness

| Harness | Model | Tools | Persistence / crash | Clock |
| --- | --- | --- | --- | --- |
| LangGraph | Medium: fake chat model subclass or `wrap_model_call` middleware | Easy: `awrap_tool_call` middleware, `interrupt()` | Easy: wrap `BaseCheckpointSaver`, crash between `put_writes` and `put` | Medium-hard: async path only (sync uses a thread pool); patch `time.monotonic` in retry |
| OpenAI Agents SDK | Easy: official `agents.testing.ScriptedModel` (raw-string args, parallel calls, errors) | Easy: `RunHooks`, tool guardrails, `needs_approval` | Medium: Sessions plus `RunState` serialization, no mid-turn checkpoint | Easy-medium: pure asyncio, `loop.time()` |
| Pydantic AI | Easy: `FunctionModel` | Easy: capabilities `wrap_tool_execute`, deferred tools | Medium: message history / durable-exec replay | Medium |
| Google ADK | Easy-medium: `BaseLlm` subclass | Easy: `BasePlugin` callbacks | Medium: wrap `BaseSessionService`, `ResumabilityConfig` | Easy: official time and id provider hooks |
| Claude Agent SDK | Protocol only: fake Messages API via `ANTHROPIC_BASE_URL` | Hooks plus in-process MCP tools | Kill the CLI subprocess, `resume` | Hard: Node subprocess |

A protocol-level adapter (fake OpenAI/Anthropic-compatible model server plus a fake MCP server) works with almost any harness. It controls only the model and tool boundaries, not the clock or persistence.

## Architecture

```
            pytest plugin / CLI  (explore · shrink · replay · conformance)
                               │
   ┌───────────────────────────┴───────────────────────────┐
   │ Simulator core                                         │
   │   Choices (seeded | hypothesis | tape)                 │
   │   SimLoop: seeded ready-queue, virtual clock, deadlock │
   │   Crash: freeze & bury, restart from storage only      │
   │   Leak detection: same seed twice, diff traces         │
   └──────┬──────────────┬──────────────┬──────────────┬────┘
          │              │              │              │
     Model port     Tool port     Persistence port  Control port
   (scripted model, (fault points  (crash around     (cancel, approval
    output faults)   around effect) checkpoint write)  expiry/revoke)
          │              │              │              │
   ┌──────┴──────────────┴──────────────┴──────────────┴────┐
   │ Adapter: maps ports onto one harness's seams            │
   │   native: langgraph, openai-agents, ...                 │
   │   protocol: fake model server + fake MCP server         │
   └─────────────────────────┬──────────────────────────────┘
                             │
                    Harness under test
                             │ tool effects
   ┌─────────────────────────┴──────────────────────────────┐
   │ Simulated world: ledger, kv, mailbox                    │
   │   records the history: invoke / ok / fail / info / effect│
   └─────────────────────────┬──────────────────────────────┘
                             │
              Contracts: pure functions over history + world
```

### 1. Simulator core

- **`Choices`**: the only source of nondeterminism. Its single interface is `choose(n) -> int`. It has three backends:
  - `Seeded(seed)` for fast bulk exploration.
  - `Hypothesis(data)` so Hypothesis can shrink the decision sequence.
  - `Tape(list)` for exact replay with no randomness.

  Choice 0 always means the default behaviour (FIFO, no fault, no crash), because shrinking moves values toward 0. Encode each decision as a "deviate?" choice followed by a "which?" choice.
- **`SimLoop`**: a subclass of `asyncio.SelectorEventLoop`.
  - `_ready.popleft()` asks `Choices` which callback runs next.
  - A fake selector advances virtual time instead of blocking. A blocking select with no timers is reported as a deadlock.
  - `time()` returns virtual time.

  This works in an experiment of about 40 lines on Python 3.13 and 3.14. It relies on private CPython internals, so pin the supported versions and run a determinism self-test in CI.
- **Crash**: freeze the loop, keep tasks referenced in a graveyard (so no `finally` blocks run, matching `kill -9`), then build a fresh harness from persisted storage only. Recycle worker processes every N runs to bound memory.
- **Leak detection**: inject the clock, ids, random and HTTP transport where the harness allows it. Patch the rest only to *detect* leaks. Run each seed twice in separate processes with different `PYTHONHASHSEED` and fail on the first divergence in the canonical trace. Sort futures by a sequence number the simulator assigns, never by set order.

### 2. Ports and fault points

- **Model port** (scripted model). Model-output faults:
  - malformed or unknown tool args
  - unknown tool name
  - empty or truncated response
  - the same call repeated N times
  - parallel calls
  - duplicate `call_id`
  - a call emitted after cancellation
  - a provider error or 429
- **Tool port**. Each call has fault points:
  - **pre-effect**: fail or delay before anything happens
  - **post-effect, pre-ack**: the effect is applied but the response is lost, timed out or garbled
  - **duplicate delivery**: the harness receives the call twice
  - **crash**: at either point
- **Persistence port**: crash before a checkpoint write, after it, or between partial writes (for example LangGraph `put_writes` and `put`).
- **Control port**: cancel at any step; approval expires, is revoked or is replayed.

### 3. Simulated world

- Small in-memory services: a ledger with idempotency keys, a key-value store and a mailbox.
- Each one appends to a Jepsen-style history: `invoke`, then `ok`, `fail` or `info` (indeterminate), plus `effect` when state actually changes.
- The world is the oracle. Harness logs are only for explanation.

### 4. Contracts

Contracts are pure functions over the history and final world state. Each has an id, and each result says whether the harness **guarantees** the property, **documents** weaker semantics (for example LangGraph documents at-least-once re-execution of interrupted nodes), or **violates** its own documentation. That distinction keeps the conformance matrix fair and avoids false accusations.

Initial catalog, ordered by bug data:

| Id | Contract | Evidence it matters |
| --- | --- | --- |
| HC-01 | Malformed or unknown tool call: no effect, error goes back to the model, no crash | Top trigger in bug studies |
| HC-02 | Empty or truncated model output is handled within limits | Bug studies |
| HC-03 | Repeated identical calls and step/retry/time budgets stay bounded (virtual time) | Retry-loop symptom 13% |
| HC-04 | At most one effect per idempotency key across harness retries | LangGraph #9622, OpenAI Agents #5573 |
| HC-05 | Crash and resume does not re-run an effect that already completed and was recorded | REMIT; LangGraph #9240, #8039, #9546; ADK #7943 |
| HC-06 | Crash and resume does not lose work: completed sibling calls are kept, unexecuted ones run | ADK #7108; LangGraph #9397; OpenAI Agents #6091 |
| HC-07 | Approval is checked at execution time; deny is enforced; approvals are not reused across runs or call ids | OpenAI Agents #5413; ADK #7148; Permission to Retry |
| HC-08 | No effect after cancellation is acknowledged | Not covered by any existing tool found |
| HC-09 | A resumed run reaches the same final world state as the crash-free reference run | REMIT recovery determinism |
| HC-10 | The harness's reported outcome matches the world (no silent failure) | 42% of bugs are silent |

There are also **coverage assertions** in the style of Antithesis "sometimes" checks, for example "at least one run crashed between effect and checkpoint". These prove that the explorer actually reached the interesting states.

Some contracts depend on cooperation from the application, such as passing an idempotency key. The harness's role is then "provides a stable key across retries", and that is what gets tested.

### 5. Runners and outputs

- **explore**: N seeds with the `Seeded` backend, run in parallel processes.
- **shrink**: greedy shrinking of the decision tape. It zeroes or deletes one decision at a time while the same contract still fails. Black-box runs are child processes, and decisions are made on server threads, which doesn't suit Hypothesis's in-process `data.draw`. Hypothesis is kept for deep mode.
- **repro artifact**: a JSON tape plus a generated pytest test that replays it exactly.
- **conformance**: the contract catalog against a named harness and version, producing a matrix (Markdown/JSON).
- Packaging: one Python package with a pytest plugin and a small CLI. No service.

## Plan

Requirement (2026-12-02): the tool must work with a harness written in **any language**. So the order is black box first, then deep mode:

- **Black-box mode (primary).** The harness runs as a child process and only talks to fake services over HTTP. The wire contract is in `PROTOCOL.md`. Faults: model output and model errors, tool faults before and after the effect, `SIGKILL` at those points, then restart. Works for any language. No virtual clock; runs are serialized, so a sequential harness replays exactly.
- **Save points (M3, done).** Checkpoint-level crashes and save races through the same HTTP engine: the harness brackets its saves, any language can, and Python has a stdlib shim.
- **Deep mode (later, only if a bug class needs it).** The in-process `SimLoop` and virtual clock described above, for retry backoff, timeouts and single-callback interleavings.

All scenario, tape, history and repro data is plain JSON, so any language can produce or consume it.

| Milestone | Scope | Done when |
| --- | --- | --- |
| M0 ✓ | Black-box core: `Choices` tape, fake OpenAI Chat Completions server, fake services, kill and restart, contracts, explore + shrink + replay, CLI. Toy refund harness in Python (with the bug zoo) and Node | Correct harnesses pass in both languages with coverage of every fault; every bug-zoo bug is found, shrunk and replayed identically |
| M1 ✓ | Wire breadth: streaming (SSE), OpenAI Responses API, Anthropic Messages API, a fake MCP server (spec 2026-07-28 and older), JSON scenarios, parallel requests ordered by the tape. Verified against official SDKs (openai, anthropic, mcp) in Python and TypeScript | Unmodified official-SDK harnesses run under the tester. First real finding: an OpenAI Agents SDK agent (`Runner` + `SQLiteSession`) duplicates an effect when killed between the tool's effect and the session save |
| M2 ✓ | Real harnesses through the black box: LangGraph, OpenAI Agents SDK (Python and JS), Vercel AI SDK, Claude Agent SDK. `harness-tester matrix` (all contracts per harness and scenario, `untested` when the risky states were never reached, cached venvs), `run --tape`, a separate decision stream for delivery order | Rediscovered LangGraph #9622 and the OpenAI Agents #5573 class; found undocumented ones (LangGraph's whole-node retry repeats a sibling call that already succeeded; the Agents SDK, Vercel AI SDK and Claude Agent SDK persistence patterns all lose a tool call killed after its effect). Matrix in `conformance/results/MATRIX.md` |
| M3 ✓ | Save points: a harness brackets each of its own saves with two requests, so the tester can kill it before or after any save and orders concurrent saves like any other requests. A stdlib Python shim (`save_point`, `wrap_checkpointer` for LangGraph). Revised from the in-process `SimLoop` plan, see below | Rediscovers the LangGraph #8039/#9240 class: with the default `durability="async"`, the tools node can run its effect before the checkpoint holding the call is written, so a crash there loses the call id and a call-id key cannot dedup; `durability="sync"` passes. Toy bug zoo gains `save_async`, which black-box runs never caught in 60 seeds and save points catch and replay |
| M4 ✓ | Save points in the other frameworks' persistence (OpenAI Agents sessions in Python and JS, Vercel `onStepEnd`) and a dependency-free JavaScript helper. The Claude Agent SDK session store was tried and left out: the CLI groups transcript entries into appends by its own timing, so even the number of saves varies | The JS Agents SDK writes the session once, when a plain `run()` completes (Python writes each turn; approvals and staged input write mid-run); every save-point repro replays identically |
| Later | Hosted exploration and dashboards as a possible SaaS | User decision |

Validation bar for M1 and M2: find known, documented bugs automatically, then find at least one undocumented one. Feature parity with competitors is not the bar.

Why M3 changed (2026-12-02). The plan was an in-process `SimLoop` (seeded ready queue, virtual clock) with crashes simulated by freezing the loop. Building it showed two problems. A harness under test makes real network calls to the fake model, and I/O readiness would make the loop's ready queue differ between runs, so replays would drift unless the model and tools were also moved in-process, per framework. And simulated crashes need a real-crash cross-check anyway (see "Validating the tool itself", item 5). Save points get the bug class M3 targeted (crashes between persistence writes, races between background saves and the next step) with real `SIGKILL` and real storage, reuse the black-box engine unchanged (tape, shrink, replay, matrix), and work in any language. Still open, to add when a bug needs it: a virtual clock (retry backoff and timeouts take real time) and interleaving at the level of single asyncio callbacks.

Limit found in M2: the scripted model does not read text. It re-issues every call whose result lacks `"ok": true`, like a model that always retries. So a fix that only changes what the model is told (OpenAI Agents #5573 was closed by rewording the default tool error) cannot change the verdict. The tester reports the structural gap (no stable key across the model's retry), not the wording. A scenario option for a model that stops when told the outcome is unknown would make such fixes testable.

## Validating the tool itself

A testing tool that passes everything proves nothing. It is trusted only after these checks:

1. **Contract unit tests.** Every contract is a pure function over a history, so each one gets hand-written good and bad histories with known verdicts.
2. **Bug zoo.** A toy harness with one switch per bug class:
   - no idempotency key on retry
   - checkpoint written after the effect instead of before
   - approval checked at request time instead of at execution time
   - effect still runs after cancellation
   - malformed arguments passed straight through

   With every bug off, the tool must pass on thousands of seeds (zero false positives). With each bug on, it must fail, and we track how many seeds that takes.
3. **Mutation testing.** Automatically mutate the correct toy harness (delete a guard, swap two statements) and measure how many mutants the contracts catch.
4. **Rediscover real bugs.** Pin framework versions that have documented bugs (LangGraph #9622, OpenAI Agents #5573, …). The tool must find each one without being told, and must stop reporting it on the version that fixed it. Also cross-check against the violations reported in the REMIT paper.
5. **Real-crash cross-check.** In-process crashes are simulated, so every crash bug found is also confirmed with a real subprocess `SIGKILL` against a real database (SQLite/Postgres). This catches cases where the simulation and reality disagree.
6. **Determinism self-test.** The same seed must give an identical trace across separate processes with different `PYTHONHASHSEED` values.
7. **Coverage assertions.** Every passing report states how often each risky state was reached (for example "crash between effect and checkpoint: 412 runs"). A pass with zero coverage is reported as "not tested", not as "pass".
8. **Repro check.** Every shrunk tape must replay to the same failure, and must be no longer than the original.

## Risks

- **Framework nondeterminism**: thread pools and wall-clock reads inside frameworks. Mitigation: async-only paths, patches, and trace diffing that flags leaks instead of hiding them.
- **Private asyncio internals**: pinned Python versions and a CI self-test.
- **Adapter churn**: frameworks release often. Pin versions per matrix run and keep adapters thin.
- **False positives on documented semantics**: the guarantee/documented/violation labelling on each contract.
- **Hypothesis is slow**: use it only for shrinking; use seeded runs for volume.

## Open decisions

Decided: the name `harness-tester`, Apache-2.0 (patent grant, common in infrastructure tooling), Python 3.12+.

1. Whether to report the apparently unreported findings upstream (LangGraph's whole-node retry, the OpenAI Agents SDK kill case).
