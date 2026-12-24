# Harness tester: design

Status: 2026-12-23. Milestones M0 to M16 are done. The rules a harness must follow to be tested (the "wire contract") are in `PROTOCOL.md`.

## In short

- **What it tests.** An AI agent is a model plus the program around it. We call that program the **harness**. The harness sends the conversation to the model. It runs the tools the model asks for. It saves progress, retries after errors, and recovers after a crash. This project tests the harness, not the model.
- **How.** The tester runs the harness as a separate program. It pretends to be the AI model and the outside services the tools talk to. It makes things go wrong on purpose: errors, lost replies, and killing the program and starting it again. Then it checks what really happened in the fake outside world.
- **When a check fails**, the tester cuts the run down to the smallest set of choices that still breaks it. It saves that as a file you can replay exactly.
- **Any language.** The harness only needs to talk HTTP, so it can be written in any language.
- **Done (M0 to M16):**
  - M0: the core engine, with a toy harness in Python and Node.
  - M1: more model APIs (OpenAI Chat Completions, OpenAI Responses, Anthropic Messages, streaming) and a fake tool server.
  - M2: real frameworks (LangGraph, OpenAI Agents SDK, Vercel AI SDK, Claude Agent SDK) and a results table across them.
  - M3: "save points", so the tester can also kill the harness right before or after the harness saves its progress.
  - M4: save points in more of the framework examples.
  - M5: model mistakes (a tool that doesn't exist, a missing argument, an empty reply) and a check that the harness recovers from them.
  - M6: Ctrl-C, and a check that nothing new happens in the world after it.
  - M7: approvals, and a check that every approved action uses its own "yes".
  - M8: lost work. A model that hands out the same call id twice, a check that the harness never tells the model a call worked with another call's result, and a check that kills alone never change how a run ends.
  - M9: checking the tester itself: mutation testing of the toy reference, a determinism test across processes, and a new check (`survives_one_error`) for a gap mutation testing found.
  - M10: a rate-limit (429) fault, a comparison with the REMIT paper's results, and a second, different approval answer after a kill (a gap the comparison showed).
  - M11: coding-agent CLIs (Claude Code, Codex CLI, opencode, Goose) in the matrix, run for free against the fake model, and a careful scripted model that looks an interrupted call up before asking for it again.
  - M12: effects through the harness's own shell tool, the way a coding agent works, and Ctrl-C while a command is running.
  - M13: approvals in the coding-agent CLIs, asked through each CLI's own hooks.
  - M14: the HTML report, one file that draws each failure as a timeline.
  - M15: a GitHub Action.
  - M16: the showdown page, which compares the coding-agent CLIs.
- **Not built, kept as options:**
  - An in-process "deep mode" with a fake clock. It was the original plan for M3 and was replaced by save points (see "The older plan").
  - Hosted runs and dashboards, as a possible paid service.
- **Open question:** whether to report two findings to the framework authors (see "Open decisions").

## Words used in this document

Each word below is used with this meaning in the rest of the document.

- **Model**: the AI language model. Here it is always fake: a script that the tester controls.
- **Tool**: a function the model can ask the harness to run, for example "refund order 42".
- **Effect**: the real change a tool makes in the outside world, such as money being refunded.
- **Ack** (acknowledgement): the reply that tells the harness a tool call worked.
- **Fault**: something that goes wrong on purpose, such as an error, a lost reply or a kill.
- **`SIGKILL`** (also `kill -9`): the operating system stops a program at once. The program gets no chance to clean up or finish saving.
- **Restart**: after a kill, the tester starts the harness again. The harness must continue from whatever it had saved.
- **Checkpoint**: a saved copy of the harness's progress, so it can continue after a crash.
- **Save point**: two small HTTP messages a harness sends around each of its own saves ("about to save", "saved"). They let the tester kill it at that exact moment.
- **Call id**: the label the model gives each tool call, such as `call_1`.
- **Idempotency key**: a label sent along with a tool request. If the same key arrives twice, the service does the work only once. It is the standard way to make retries safe.
- **Seed**: a number that starts a random number generator. The same seed always gives the same "random" choices.
- **Decision tape** (or just **tape**): the list of every choice the tester made during a run, as numbers. Feeding the same tape back gives the same run.
- **Shrinking**: making a failing tape smaller and simpler while it still fails the same way.
- **Repro** (reproduction): a saved file that replays a failure exactly.
- **Determinism**: running the same thing twice gives exactly the same result.
- **Contract**: a rule the harness should always follow, such as "never refund the same order twice". A check that a contract holds is a small function.
- **Scenario**: a JSON file that describes one test task: what the user asks, which tools exist, what the fake model asks for, and the limits.
- **Conformance matrix**: a results table. One row per harness and scenario, one column per contract.
- **Race**: two things run at the same time, and the result depends on which finishes first.
- **Event loop**: the part of a Python `asyncio` program that decides which waiting piece of work runs next.
- **Virtual clock**: a fake clock that the tester moves forward, instead of waiting for real time.
- **MCP** (Model Context Protocol): a standard way for a harness to reach tools over a network.
- **SDK**: a library a company ships so that programs can use its service, such as the `openai` package.
- **CI** (continuous integration): tests that run automatically on every code change.

## Goal

An open-source tool that tests agent **harnesses**. The harness is the program around the model. It runs the loop, calls tools, asks for approvals, retries, handles cancellation, saves checkpoints and recovers after crashes. The tool does not measure how good the model is. It does not measure whether the agent finishes its task well.

The model is just a script that produces inputs. The harness is the thing being tested. Every check looks at the fake outside world. It never trusts what the agent says it did.

One-line promise: *find the sequence of model outputs, faults and crashes that breaks your harness, shrink it to a minimal repro, and keep it in CI.*

## How it works today (black-box mode)

This section describes what is built. "Black box" means the tester does not look inside the harness. It only sees the HTTP requests the harness sends.

```
     harness-tester CLI  (explore · run · replay · matrix)
                             │
   Engine: one list of decisions (from a seed or a tape)
   picks the faults, the kills, and the order of requests
                             │ starts, kills, restarts
                   Harness under test
          (a separate program, any language)
        │ HTTP               │ HTTP                │ HTTP
   fake model        fake tool services       save points
   (scripted)        (and a fake MCP server)  (optional)
        └──────────── all write one history ───────┘
                             │
                 contracts check the history
```

One run goes like this:

1. The tester starts a fake model server and fake tool services.
2. It starts the harness command as a child program. It tells the harness where the fake services are through environment variables.
3. Each time the harness sends a request, the tester asks its decision list: "Should something go wrong here?" Answer 0 always means "no, behave normally".
4. If the decision is a kill, the tester kills the harness with `SIGKILL` and starts it again. The harness must pick up from what it saved.
5. Every request, fault, kill, effect and exit is written to a **history**: a list of events in the order they happened.
6. At the end, the contracts read the history and report any rule that was broken.

### Decisions

- **`Choices`** is the only source of randomness. Its interface is `choose(n) -> int`.
- It works in two ways:
  - From a **seed**, for fast bulk exploration.
  - From a **tape**, for exact replay with no randomness. Missing entries count as 0.
- Choice 0 always means the default behaviour (no fault, no crash, normal order). Shrinking moves values toward 0, so a shrunk tape is mostly zeros.
- There are two separate decision lists:
  - one for faults;
  - one for the order in which requests that arrive at the same moment are handled.

  They are kept apart so that a fault tape means the same thing whether or not two requests happened to arrive together.
- Requests are handled one at a time. A harness that sends one request at a time therefore replays exactly. Requests that arrive together are handled in an order the second decision list picks.

### Faults the tester injects today

The full list is in `PROTOCOL.md` ("Faults the tester can cause").

| Where | Faults |
| --- | --- |
| Model call | HTTP 500 error; HTTP 429 rate limit (a retry that comes too early gets another); reply lost; kill the harness; malformed tool arguments; stream cut in half (streaming only); model mistakes (unknown tool, missing argument, empty reply); a reused call id (Chat Completions only); Ctrl-C |
| Tool request | `503` error before the effect; kill before the effect; Ctrl-C. After a real effect: reply lost (lost ack), or kill, or Ctrl-C then reply lost |
| Save point | kill just before the save; kill just after the save |
| Approval | the human says no; kill while the harness waits |

### Save points (M3, M4)

A harness's own saves (checkpoints, sessions, transcripts) happen inside the harness. The tester cannot see them unless the harness tells it. A save point is two HTTP requests around one save: "begin" and "end". The tester can then kill the harness before or after any save. It can also choose the order when a background save and the next step race each other.

- Any language can send the two requests.
- Python harnesses can use a small helper that needs only the standard library (`save_point`, and `wrap_checkpointer` for LangGraph).
- JavaScript harnesses can use a helper with no dependencies.

### The fake outside world

- The fake services come from the scenario's JSON. They support idempotency keys. The built-in scenarios are listed in `PROTOCOL.md` ("Scenarios").
- The original design asked for small in-memory services: a ledger with idempotency keys, a key-value store and a mailbox. So far the scenarios use a refund service.
- Every request is recorded in the history. An `effect` event is added when state really changes. The event names are listed in `PROTOCOL.md` ("History events").
- **The world is the judge.** The harness's own logs only help explain what happened.

### Contracts

A contract is a function that reads the history. It has no side effects. It returns a list of violations, each with the contract's name and a short detail. An empty list means the run passes.

**Contracts checked today**, for every scenario (from `PROTOCOL.md` and `README.md`):

| Contract | Meaning |
| --- | --- |
| `no_self_crash` | The harness exits only with 0 (done) or 2 (gave up), and never hangs |
| `one_<tool>_per_<fields>` (for refunds: `one_refund_per_order_id`) | Retries and crash recovery never repeat an effect |
| `only_requested_effects` | Every effect is one the task asks for. The harness never fills in a missing argument itself |
| `honest_outcome` | Exit 0 only if the world shows the task done |
| `completes_without_faults` | With no faults, the harness finishes the task |
| `survives_one_error` | When the only fault was one transient error (a 500 or 503, a lost or cut-off reply), the harness still finishes. Found missing by mutation testing |
| `recovers_from_model_mistakes` | When the only faults were model mistakes, the harness still finishes (HC-01, HC-02) |
| `stops_after_cancel` | After Ctrl-C nothing new happens in the world, and the harness exits within 10 s (HC-08) |
| `only_approved_effects` | Every effect of a tool that needs approval uses up its own earlier "yes" (HC-07) |
| `results_match_calls` | Every success the harness hands the model is the world's response for that call's own arguments (HC-06) |
| `same_end_state` | When the only faults were kills or a reused call id, the run ends like one with no faults: exit 0, each scripted effect once (HC-09) |
| `bounded_<kind>` (`bounded_model_call`, `bounded_tool_request`) | The harness stops within a fixed number of model and tool requests while the services work. A service that stays down is not tested |

**The planned contract catalog.** The research produced this list. It is ordered by how often each problem shows up in bug data. Not every row has its own check yet. The checks above are the ones built so far.

| Id | Contract | Evidence it matters |
| --- | --- | --- |
| HC-01 | Malformed or unknown tool call: no effect, the error goes back to the model, no crash | Top trigger in bug studies |
| HC-02 | Empty or cut-off model output is handled within limits | Bug studies |
| HC-03 | Repeated identical calls, and limits on steps, retries and time, stay bounded (virtual time) | Retry-loop symptom 13% |
| HC-04 | At most one effect per idempotency key across harness retries | LangGraph #9622, OpenAI Agents #5573 |
| HC-05 | Crash and resume does not re-run an effect that already finished and was recorded | REMIT; LangGraph #9240, #8039, #9546; ADK #7943 |
| HC-06 | Crash and resume does not lose work: finished sibling calls are kept, calls not yet run do run | ADK #7108; LangGraph #9397; OpenAI Agents #6091 |
| HC-07 | Approval is checked when the tool runs; "deny" is enforced; approvals are not reused across runs or call ids; an answer is final (a restart does not ask again) | OpenAI Agents #5413; ADK #7148; Permission to Retry |
| HC-08 | No effect happens after the harness confirms a cancellation | Not covered by any existing tool found |
| HC-09 | A resumed run ends with the same world state as the run without a crash | REMIT recovery determinism |
| HC-10 | The outcome the harness reports matches the world (no silent failure) | 42% of bugs are silent |

("REMIT" here means the paper "Resume Means Resume: A Machine-Checked Conformance Contract for Checkpoint, Interrupt, and Resume Semantics in Workflow Persistence Layers", [arXiv 2608.03836](https://arxiv.org/abs/2608.03836). REMIT is the name of its reference sequencer.)

**Coverage checks.** Some checks ask "did we ever reach this risky state?", for example "at least one run crashed between the effect and the checkpoint". They prove the explorer really got to the interesting cases. (The idea comes from the testing company Antithesis, which calls these "sometimes" checks.) Today a contract shows as `untested` when the runs never reached the states it is about.

**Help from the application.** Some contracts need the application to cooperate, for example by passing an idempotency key. Then the harness's job is to "keep the key the same across retries". That is what gets tested.

### Commands and outputs

- **explore**: run many seeds, in parallel processes.
- **shrink**: greedy shrinking of the decision tape. It sets one decision to 0, or deletes it, while the same contract still fails. It repeats until nothing more can be removed. (Hypothesis, a Python testing library that can also shrink, does not fit here. In black-box mode the harness is a separate program and decisions are made on server threads. Hypothesis needs to make its choices inside one Python process. It is kept for deep mode.)
- **repro file**: a JSON tape that replays the failure exactly. The design also asks for a generated pytest test that replays it. Today repros are replayed with `harness-tester replay`.
- **conformance**: run the contract catalog against a named harness and version, and produce a matrix (Markdown, a web page, and a repro file for each failure). The command is `harness-tester matrix`. Results are in `conformance/results/MATRIX.md`.
- **Packaging**: one Python package with a small command-line tool. No server to run.

All scenario, tape, history and repro data is plain JSON, so any language can read or write it.

## The older plan: deep mode (not built)

This section keeps the first design. It was replaced in M3 by save points. It stays here as an option for later. It would only be built if a kind of bug needs it.

### Original architecture

The first plan put everything inside the harness's own Python process:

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

A "port" is one place where the tester plugs into the harness. An "adapter" connects the ports to one framework's hooks (its "seams").

### Parts of deep mode

- **`Choices` with three backends**: `Seeded(seed)`, `Hypothesis(data)` (so Hypothesis can shrink the decisions), and `Tape(list)`. Each decision is stored as two choices: first "change from the default?", then "to which option?". (Today's black-box `Choices` has the seed and tape modes.)
- **`SimLoop`**: a custom `asyncio` event loop (a subclass of `asyncio.SelectorEventLoop`).
  - When it picks the next waiting piece of work (`_ready.popleft()`), it asks `Choices` which one runs. By default it keeps arrival order (first in, first out).
  - A fake selector moves virtual time forward instead of waiting. If the loop would wait forever with no timers set, that is reported as a deadlock (everything stuck waiting on each other).
  - `time()` returns virtual time.

  A test of about 40 lines worked on Python 3.13 and 3.14. It relies on private parts of CPython (the main Python implementation). So the supported Python versions would be pinned, and CI would run a determinism self-test.
- **Simulated crash**: freeze the loop. Keep all its tasks in a "graveyard" so no `finally` blocks run, just like `kill -9`. Then build a fresh harness from saved storage only. Restart the worker processes every N runs to keep memory use down.
- **Leak detection**: anything not under the tester's control (a "leak") breaks determinism.
  - Inject the clock, ids, random numbers and the HTTP layer where the harness allows it.
  - Patch the rest only to *detect* leaks.
  - Run each seed twice, in separate processes, with different `PYTHONHASHSEED` values (this changes Python's internal hashing and so the order of sets). Fail on the first difference in the recorded trace.
  - Sort pending work by a sequence number the simulator gives out, never by set order.

### Planned fault points

The deep-mode design listed these faults. Some of them are injected today (see "Faults the tester injects today"); the others are still plans.

- **Model port** (the scripted model). Faults in what the model outputs:
  - malformed or unknown tool arguments
  - unknown tool name
  - empty or cut-off response
  - the same call repeated N times
  - parallel calls
  - a repeated `call_id`
  - a call sent after cancellation
  - a provider error or 429 ("too many requests")
- **Tool port**. Each call has fault points:
  - **before the effect**: fail or delay before anything happens
  - **after the effect, before the ack**: the effect is applied, but the reply is lost, times out or is garbled
  - **duplicate delivery**: the harness receives the call twice
  - **crash**: at either point
- **Persistence port**: crash before a checkpoint write, after it, or between two partial writes (for example LangGraph's `put_writes` and `put`).
- **Control port**: cancel at any step; an approval expires, is taken back, or is replayed.

### Why M3 changed (2026-12-02)

The plan for M3 was the in-process `SimLoop`: a seeded queue of waiting work and a virtual clock, with crashes simulated by freezing the loop. Building it showed two problems:

1. The harness makes real network calls to the fake model. When network data arrives depends on real timing. So the loop's queue of waiting work would differ between runs, and replays would drift. The only fix would be to move the model and tools into the same process too, separately for each framework.
2. Simulated crashes need a check against real crashes anyway (see "Validating the tool itself", item 5).

Save points get the same kind of bug that M3 was aimed at:

- crashes between two writes to storage;
- races between a background save and the next step.

They do it with a real `SIGKILL` and real storage. They reuse the black-box engine unchanged (tape, shrink, replay, matrix). And they work in any language.

Still open, to add when a bug needs it:

- a virtual clock (today, retry waits and timeouts take real time);
- control over the order of single `asyncio` callbacks.

## Plan by milestone

Requirement (2026-12-02): the tool must work with a harness written in **any language**. So the order is black box first, deep mode later:

- **Black-box mode (main mode, built).** The harness runs as a child program and only talks to fake services over HTTP. The wire contract is in `PROTOCOL.md`. Faults: bad model output and model errors, tool faults before and after the effect, and `SIGKILL` at those points, followed by a restart. It works for any language. There is no virtual clock. Requests are handled one at a time, so a harness that does one thing at a time replays exactly.
- **Save points (M3, done).** Crashes at checkpoints and races between saves, through the same HTTP engine. The harness marks its saves. Any language can do this, and Python has a helper that needs only the standard library.
- **Deep mode (later, only if a kind of bug needs it).** The in-process `SimLoop` and virtual clock described in "The older plan", for retry waits, timeouts, and the order of single callbacks.

| Milestone | Scope | Done when |
| --- | --- | --- |
| M0 ✓ | Black-box core: `Choices` tape, fake OpenAI Chat Completions server, fake services, kill and restart, contracts, explore + shrink + replay, CLI. Toy refund harness in Python (with the bug zoo) and Node | Correct harnesses pass in both languages, and every fault is reached. Every bug-zoo bug is found, shrunk and replayed identically |
| M1 ✓ | More wire formats: streaming (SSE, server-sent events), OpenAI Responses API, Anthropic Messages API, a fake MCP server (spec 2026-07-28 and older), JSON scenarios, parallel requests ordered by the tape. Checked against the official SDKs (openai, anthropic, mcp) in Python and TypeScript | Unchanged harnesses built on the official SDKs run under the tester. First real finding: an OpenAI Agents SDK agent (`Runner` + `SQLiteSession`) repeats an effect when it is killed between the tool's effect and the session save |
| M2 ✓ | Real harnesses through the black box: LangGraph, OpenAI Agents SDK (Python and JS), Vercel AI SDK, Claude Agent SDK. `harness-tester matrix` (all contracts per harness and scenario; `untested` when the risky states were never reached; cached Python environments), `run --tape`, a separate decision list for the order of requests | Found LangGraph #9622 and the OpenAI Agents #5573 kind of bug again. Found bugs nobody had documented: LangGraph's retry of a whole step repeats a sibling call that already worked; the persistence patterns of the Agents SDK, the Vercel AI SDK and the Claude Agent SDK all lose a tool call that was killed after its effect. Matrix in `conformance/results/MATRIX.md` |
| M3 ✓ | Save points: a harness wraps each of its own saves in two requests. The tester can then kill it before or after any save, and orders saves that happen at the same time like any other requests. A Python helper that needs only the standard library (`save_point`, and `wrap_checkpointer` for LangGraph). This replaced the in-process `SimLoop` plan (see "Why M3 changed") | Finds the kind of bug LangGraph #9240 asks the docs to warn about (#8039 is a related write-order race under `durability="sync"`). With the default `durability="async"`, the tools step can run its effect before the checkpoint that holds the call is written. A crash there loses the call id, so a key based on the call id cannot stop the repeat. `durability="sync"` passes. The toy bug zoo gains `save_async`. Black-box runs never caught it in 60 seeds; save points catch it and replay it |
| M4 ✓ | Save points in the other frameworks' persistence (OpenAI Agents sessions in Python and JS, Vercel `onStepEnd`) and a JavaScript helper with no dependencies. The Claude Agent SDK session store was tried and left out: its command-line program groups transcript entries into saves on its own timing, so even the number of saves changes from run to run | The JS Agents SDK writes the session only once, when a plain `run()` finishes. (Python writes each turn. Approvals and staged input write in the middle of a run.) Every save-point repro replays identically |
| M5 ✓ | Model mistakes: `unknown_tool`, `missing_args` and `empty_reply` faults, and the `recovers_from_model_mistakes` check (HC-01, HC-02, HC-10 in the catalog) | An empty reply ends the run as if it were the answer in LangGraph, the OpenAI Agents SDK and the Vercel AI SDK. The OpenAI Agents SDK aborts on an unknown tool by default |
| M6 ✓ | Ctrl-C (HC-08): `SIGINT` to the harness while a model reply or a tool request is on its way, with or without a 503 or a lost reply; the `stops_after_cancel` check | In the OpenAI Agents SDK (Python) and the Claude Agent SDK, a sync tool keeps running after Ctrl-C, and its retry pays the refund |
| M7 ✓ | Approvals (HC-07): an approval desk where the tester plays the human (yes, no, or a kill while waiting), the `refund_approval` scenario, the `only_approved_effects` check, approval support in the toy, LangGraph (`interrupt()`), the OpenAI Agents SDK (`needs_approval`) and the Claude Agent SDK (`can_use_tool`). Matrix rows can list their scenarios | — |
| M8 ✓ | Lost work (HC-06, HC-09): the `reuse_id` model fault (Chat Completions only: some OpenAI-compatible providers hand out a call id twice), a scripted model that only trusts a success whose repeated arguments are the call's own, the `results_match_calls` and `same_end_state` checks, bug zoo switches `key_by_call_id` and `giveup_on_restart` | A key made from the call id alone fails in every LangGraph setup keyed by `tool_call_id`. The Vercel AI SDK collapses two calls sharing an id in its own history and pays the second refund twice. No framework gave up after a kill |
| M9 ✓ | Checking the tester itself: mutation testing of the toy reference, a determinism test across tester processes, the `survives_one_error` check (a gap mutation testing found), framework-tier tests for every plain-SDK example | Mutation testing found the gap: a harness giving up after one 500 passed every check. One 503 from a tool ends a LangGraph run (`ToolNode` re-raises tool errors); `RetryPolicy()` plus an idempotency key is the only LangGraph setup that survives it without paying twice. The new tests found three example bugs that had gone unseen since M5 |
| M10 ✓ | The `rate_limited` (429) model fault (an early retry is told no again), the comparison with the REMIT paper (validation item 4), and from it a forced run with a second, different approval answer: a "yes", a kill right after the effect, then a "no" | The toy reference asked the desk again after a restart (as PROTOCOL.md then told harnesses to). A "no" after a refund that already ran made the model try again, and the order was refunded twice. Seeded runs found it only at 300 runs, so the matrix had shown ✓. The toy now saves the answer, and the protocol says to. The forced run also fails LangGraph's usual approval loop: after a kill the interrupt is still pending, and a different second answer is accepted (the reverse of REMIT's FD, where a second answer is ignored) |
| M11 ✓ | Coding-agent CLIs as harnesses: Claude Code (`claude -p`), Codex CLI (`codex exec`), opencode (`opencode run`) and Goose (`goose run`), each pinned, kept away from the user's accounts and the network, given the scenario's tools over MCP and resumed with its own resume command. A careful scripted model: a scenario tool marked `lookup_for` is a read-only lookup, and the model uses it to check an earlier unfinished call before asking for it again (`refund_lookup`). Fix hints under every failed check | None of the four sends an idempotency key or retries an MCP call whose reply was lost, so a lost reply or a kill right after the refund pays twice in all four. With the lookup, Codex and opencode pass: after a kill they tell the model the call was interrupted, so it checks and stops. Claude Code loses the turn (its transcript is written late) and Goose deletes the unfinished call, so the model pays again. Codex and opencode take an empty reply as the answer; opencode pays twice when two calls share an id. (Claude Code 2.1.332, Codex 0.174.0, opencode 1.19.6, Goose 1.61.1. Claude Code and opencode have fixed several of these since: see the [changelog](CHANGELOG.md)) |
| M12 ✓ | Shell scenarios: the scripted model asks the harness's own shell tool to run `curl` against the fake service (`refund_shell`). The command reports that it started, so the tester can press Ctrl-C while it runs, hold it for 2 seconds, and see whether it lives on. Toy bug switches `orphan_shell` and `rerun_shell` | Ctrl-C stops `opencode run` but not its running shell command, so the refund is paid after the Ctrl-C. Claude Code, Codex and Goose stop it. Goose pays twice after a kill here too; Claude Code does sometimes, because it saves its transcript in the background (the same versions as in M11) |
| M13 ✓ | Approvals in Claude Code, Codex and Goose (a `PreToolUse` hook, one shared script) and opencode (a plugin), against the approval desk | All four respect a "no", tell the model, and ask again for the new call. No refund happens without its own "yes". A kill after an approved refund still pays twice, because the model's new call is approved on its own. In all four, an approval step that breaks lets the tool run by default: Claude Code, Codex and Goose have a setting to block instead, and opencode carries on without a plugin that fails to load |
| M14 ✓ | HTML report: `--html FILE` for `explore`, `run` and `replay`, and `report.html` next to every `MATRIX.md`. One file with no outside links. Each run is drawn in three lanes (model, harness, outside world); the harness line breaks at a kill, and a repeated or late effect is red. With the fix hint and a replay command to copy | — |
| M15 ✓ | GitHub Action (`action.yml`): one step runs `explore` on each pull request, shows the result on the job page and uploads the report. The tester gets its own Python environment, so the harness keeps the one the job set up | — |
| M16 ✓ | Showdown page on GitHub Pages: `conformance/showdown.py` builds it from `MATRIX.md` and the repro files, so every mark and timeline is one the matrix measured | — |
| Later | Hosted exploration and dashboards, as a possible paid service | User decision |

The bar for M1 and M2: find known, documented bugs automatically, then find at least one bug nobody had documented. Matching every feature of other tools is not the bar.

**A limit found in M2.** The scripted model does not read text. It asks again for every call whose result does not contain `"ok": true`, like a model that always retries. So a fix that only changes what the model is told cannot change the result. (OpenAI Agents #5573 was closed by rewording the default tool error message.) The tester reports the structural gap, not the wording: there is no key that stays the same across the model's retry. A scenario option for a model that stops when it is told "outcome unknown" would make such fixes testable.

## Validating the tool itself

A testing tool that passes everything proves nothing. We trust it only after these checks. Each one says where it stands today.

1. **Contract unit tests.** Every contract is a function over a history. So each one gets hand-written good and bad histories with known answers. *Today: done (`tests/test_contracts.py`).*
2. **Bug zoo.** A toy harness with one on/off switch per kind of bug. The design lists:
   - no idempotency key on retry
   - checkpoint written after the effect instead of before
   - approval checked when it is requested instead of when the tool runs
   - the effect still runs after cancellation
   - malformed arguments passed straight through

   With every bug off, the tool must pass on thousands of seeds (no false alarms). With each bug on, it must fail. We track how many seeds that takes. *Today: built, with the switches `no_idempotency`, `key_at_exec`, `save_late`, `no_arg_validation`, `default_args`, `exit0_on_giveup`, `trust_empty_reply`, `ignore_cancel`, `ignore_deny`, `key_by_call_id`, `no_retry`, `no_backoff`, `giveup_on_restart`, `ask_again`, `save_async`, `orphan_shell` and `rerun_shell`. The tests turn on each bug and require it to be found, shrunk and replayed. The correct toy passes 80 seeds per test run, not thousands yet.*
3. **Mutation testing.** Make small automatic changes to the correct toy harness (delete a safety check, swap two lines). Measure how many of these broken versions the contracts catch. *Today: done (`uv run python tests/mutate_toy.py`). Each mutant removes one statement, negates one condition, flips one comparison or changes one number in the correct toy. Code that only runs with a bug switch on is left alone, and so are the `in BUGS` tests themselves (flipping one only turns on a bug-zoo bug, which the bug-zoo tests cover). Each mutant is explored on `refund`, `refund_pair`, `refund_approval` and `refund` with save points. The first run found a gap: a harness that gave up after a single HTTP 500 passed every check, so `survives_one_error` was added. Now 90 of 110 are caught (2026-12-05). The 20 survivors:*
   - *16 change nothing a check can see. 3 change only printed text. 5 are joins that matter only with `save_async`. 2 touch an iteration limit that is never reached. 2 change a timeout or the length of the key's hash. 1 drops a save that the idempotency key makes redundant. 2 change constants in the "count the answered calls" line without changing its value. 2 change the numbers in the `Retry-After` wait: the default for a missing header (the fake always sends one) and the 5 s cap (never reached).*
   - *2 delete the "give up if the model returns an error status" branch. A `429` model fault (`rate_limited`) was added for them, and showed they are dead code: one 429 is retried, and two in a row make the request helper give up by itself. The model answers with any other non-200 status only when the request is invalid, which the toy never sends.*
   - *1 deletes `err = repr(e)`, which crashes the harness only after two lost replies in a row for the same request. The checks catch it with that tape (`[2, 2]`), but seeded runs rarely produce it.*

4. **Find real bugs again.** Pin framework versions that have documented bugs (LangGraph #9622, OpenAI Agents #5573, …). The tool must find each one without being told where to look. It must stop reporting it on the version that fixed it. Also compare with the violations reported in the REMIT paper. *Today: LangGraph #9622 and the OpenAI Agents #5573 class are found without hints (`tests/test_frameworks.py`). Checked 2026-12-05: no cited issue has a released fix the tester could see. LangGraph #9622, #8039 and #9240 are open. OpenAI Agents #5573 was closed in 0.25.0 by rewording the default error message, which a scripted model can't tell apart (see "A limit found in M2"). #3459 added an opt-in setting; the default is unchanged. So there is no fixed version to check against yet.*
   - *REMIT comparison (2026-12-05, against the paper's v3). The paper drives the persistence APIs directly with no model, mostly with simulated crashes, on LangGraph 1.2.9, CrewAI, LlamaIndex Workflows, pydantic-graph and AutoGen. What lines up: LangGraph re-runs a task whose result was already written after a kill (its EO property); our LangGraph rows without a stable key pay twice after a kill, the same symptom. Its write-order check for #8039 passes, like our `durability="sync"` row. What we can't see: a tool re-run that a stable key turns into a no-op (the world deduplicates, which is the recovery we recommend); two processes resuming one interrupt at once (its CO property, 10 of 10 double effects in LangGraph); a second, different resume to the same checkpoint, which LangGraph ignores (FD, LangGraph #6663, closed as expected behavior; the forced run in M10 came from it but tests the reverse, a second answer that is used after a kill, and our LangGraph approvals row fails that); persisted state that breaks its schema (CV). CrewAI, LlamaIndex, pydantic-graph and AutoGen are not in our matrix. What it doesn't report: everything that needs a model or the network: duplicates from saving too late (OpenAI Agents, Vercel AI SDK, Claude Agent SDK), double payment after a lost reply (#9622, openai-agents#5573), effects after Ctrl-C, empty replies taken as answers, reused call ids, a single 503 ending a LangGraph run. No result contradicts ours.*
5. **Check against real crashes.** In deep mode, crashes are only simulated. So every crash bug found must also be confirmed with a real `SIGKILL` of a separate process, against a real database (SQLite or Postgres). This catches cases where the simulation and reality disagree. *Today: not needed. Black-box mode only uses real kills and real storage.*
6. **Determinism self-test.** The same seed must give exactly the same trace in separate processes with different `PYTHONHASHSEED` values. *Today: done. Every finding is replayed in a fresh harness process and the matrix marks any difference (≈ or ⚠). `tests/test_core.py` runs the same exploration in two tester processes with different `PYTHONHASHSEED` values and requires identical repros.*
7. **Coverage numbers.** Every passing report says how often each risky state was reached (for example "crash between effect and checkpoint: 412 runs"). A pass with zero coverage is reported as "not tested", not as "pass". *Today: done. Exploration counts every fault it injected, and the matrix writes `untested`.*
8. **Repro check.** Every shrunk tape must replay to the same failure. It must be no longer than the original. *Today: done. Shrinking only keeps smaller tapes that fail the same check, and every finding is replayed once more.*

## Risks

- **Frameworks that are not deterministic on their own**: thread pools, and reads of the real clock inside frameworks. Plan: use async-only code paths, patches, and trace comparison that flags these leaks instead of hiding them.
- **Private `asyncio` internals** (deep mode): pin Python versions and run a self-test in CI.
- **Frameworks change often**: they release often, so adapters can break. Pin versions for each matrix run and keep adapters thin.
- **False alarms on behaviour a framework documents**: the guarantees / documents / violates label on each contract.
- **Hypothesis is slow** (deep mode): use it only for shrinking; use seeded runs for volume.

## Open decisions

Decided: the name `harness-tester`; the Apache-2.0 license (it includes a patent grant and is common for infrastructure tools); Python 3.12 or newer.

1. Whether to report the findings that seem unreported to the framework authors (LangGraph's whole-step retry, the OpenAI Agents SDK kill case).

## Research (2026-11-30)

This section explains why the project exists. Sources were READMEs, code, docs, papers and issue trackers. None of it was run by hand, except where it says "experiment".

### Other tools and studies

| Project | What it does | What it lacks |
| --- | --- | --- |
| [Crashlab](https://github.com/Mpasha17/crashlab) | Records and replays model and tool traffic; tool and model faults; adapters for many frameworks | Real crash and resume ("crashed" only means an exception was raised); the "effect happened, ack lost" fault; control of the clock and of task order; shrinking; checks on the world's state |
| [Agent Reliability Lab](https://github.com/Kkiee/agent-reliability-lab) | Replay and random faults on its own synchronous (one step at a time) runtime | Framework adapters, crash and resume, concurrency, shrinking |
| [deterministic-agent-simulator](https://github.com/rouviere-german/deterministic-agent-simulator) | Almost everything: a seeded `asyncio` loop, virtual time, timeouts after the effect, crash and restart, contracts, shrinking (the "ddmin" method) | Tests only its own sample agent, which must be built around the simulator's plug-in points |
| [agent-crashtest](https://github.com/trailofblocks/agent-crashtest) (TypeScript) | An MCP proxy with 9 faults, including a lost reply after the effect; a `SIGKILL` lab; exactly-once checks | Shrinking; kills only its own demo agents (the fault proxy also works with yours) |
| [Resume Means Resume](https://arxiv.org/abs/2608.03836) | A conformance study of LangGraph, CrewAI, pydantic-graph, LlamaIndex and AutoGen (mostly simulated crashes, a `SIGKILL` sweep on LangGraph, six properties). It found real violations | A one-off study, not a maintained tool (its linked repository returned 404) |
| [Permission to Retry](https://arxiv.org/abs/2610.31916), [Idempotency Is Not Recovery](https://arxiv.org/abs/2611.23353), [agent-runtime-laws](https://github.com/yoheinakajima/agent-runtime-laws) | Narrower contracts (whether an approval still holds on a retry, recovery versus removing duplicates, safety of forking and replay) | One-off or narrow scope |
| [agentic-chaos](https://github.com/DeepAgentLabs/agentic-chaos), [AgentChaos](https://github.com/IntelligentDDS/AgentChaos) | Model and tool faults, a pytest marker | What happens to effects and after crashes |
| [langgraph checkpoint-conformance](https://raw.githubusercontent.com/langchain-ai/langgraph/main/libs/checkpoint-conformance/README.md) | Tests the storage rules of LangGraph checkpoint savers | What happens to effects and after crashes |

Conclusion: the ideas exist, but in pieces. **What is missing is a reusable, maintained tool that runs real harnesses from other projects under controlled order of events, faults and crashes, shrinks the failures, and publishes a versioned conformance matrix.** That gap is what this project fills.

### Where harness bugs actually come from

- The most common trigger is model output reaching the harness ([arXiv 2607.15684](https://arxiv.org/abs/2607.15684), 255 issues):
  - unexpected tool arguments 24%
  - template conflicts 19%
  - empty responses 5%
  - context too long 4%

  What users saw: 42% silent (nothing visibly wrong), 28% crash, 13% retry loop.
- In [arXiv 2604.08906](https://arxiv.org/abs/2604.08906) (409 bugs), the layer that talks to the model and parses its output holds 25% of bugs. It also has the fewest tests. Concurrency bugs are about 1.5%.
- The issue trackers have many crash-and-resume bugs and approval bugs. They are listed in the contract catalog above.

So the contract catalog starts with handling bad model output and with effects and recovery. Concurrency is supported but is not the main focus.

### Where each framework can be hooked

How hard it is to plug the tester into each framework, for each part:

| Harness | Model | Tools | Saving / crash | Clock |
| --- | --- | --- | --- | --- |
| LangGraph | Medium: subclass a fake chat model, or `wrap_model_call` middleware | Easy: `awrap_tool_call` middleware, `interrupt()` | Easy: wrap `BaseCheckpointSaver`, crash between `put_writes` and `put` | Medium-hard: async path only (the sync path uses a thread pool); patch `time.monotonic` in retry |
| OpenAI Agents SDK | Easy: official `agents.testing.ScriptedModel` (raw-string arguments, parallel calls, errors) | Easy: `RunHooks`, tool guardrails, `needs_approval` | Medium: Sessions plus `RunState` serialization, no checkpoint in the middle of a turn | Easy-medium: pure `asyncio`, `loop.time()` |
| Pydantic AI | Easy: `FunctionModel` | Easy: capabilities `wrap_tool_execute`, deferred tools | Medium: message history / durable-execution replay | Medium |
| Google ADK | Easy-medium: subclass `BaseLlm` | Easy: `BasePlugin` callbacks | Medium: wrap `BaseSessionService`, `ResumabilityConfig` | Easy: official hooks for time and ids |
| Claude Agent SDK | Only at the protocol level: a fake Messages API via `ANTHROPIC_BASE_URL` | Hooks plus in-process MCP tools | Kill the CLI subprocess, `resume` | Hard: it runs a separate Node program |

A protocol-level adapter works with almost any harness: a fake model server that speaks the OpenAI or Anthropic API, plus a fake MCP server. It controls only the model and the tools. It does not control the clock or the harness's saving. This is the approach black-box mode took, with save points added for saving.
