# Changelog

All notable changes to this project are listed here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow
[Semantic Versioning](https://semver.org/). Before 1.0, any minor version may
break things.

Each version matches one milestone from the [milestone table](docs/history.md#plan-by-milestone).
"Findings" are bugs the tester found in other projects, each with a repro.

## [Unreleased]

## [0.19.0] - 2026-12-25

### Changed

- `explore` and `matrix` always try one more combination: the model's reply is
  lost on every try (at most `max_faults`). A harness that crashed instead of
  giving up when the connection dropped twice in a row usually passed the default
  100 random runs. No verdict in the published matrix changed.

### Findings

- opencode 2.6.7 exits 0 when the model's reply is empty but marked as a tool
  call. Reported and fixed ([opencode#76164](https://github.com/anomalyco/opencode/issues/76164)).
- Reported: [claude-code#120483](https://github.com/anthropics/claude-code/issues/120483) and
  [codex#70723](https://github.com/openai/codex/issues/70723). In both, the model is not told that an
  interrupted tool call may have run.

## [0.18.1] - 2026-12-24

### Fixed

- `matrix` saves its results also without `--reuse`. Before, the first run with
  `--reuse` after a plain one tested everything again, and could later show an
  older pass although a plain run had found a failure.

## [0.18.0] - 2026-12-24

A documentation website, a guide for coding agents, and one more fault
combination.

### Added

- A documentation website: https://mrkuros.github.io/harness-tester/docs/. CI
  fails on a broken link.
- `harness-tester skill`: copies a guide into your project that teaches coding
  agents (Claude Code, Codex, opencode, Goose) to test your program.
- `examples/minimal`: the smallest programs that pass, in Python and JavaScript.

### Changed

- `explore` and `matrix` always try one more combination: the action happened,
  its reply is lost, and the retries fail too. A harness that then told the model
  "error" was asked again and did it twice, and 100 random runs often missed it.
  No verdict in the published matrix changed.
- A scenario with an unknown key, or an `http` path without `/`, is refused, also
  inside an old repro. A typo in a script step could make a broken harness pass.
- `matrix`: when a harness cannot be set up, its cells say `error` and the others
  still run. Scenario names that give the same repro file name are refused.
- `matrix` removes the repros of the last run for the harnesses it tests.
- An `http` path that ends in `/` works. It never matched before.
- PROTOCOL.md and DESIGN.md are split into short pages under `docs/`. The old
  files list where each section went.

## [0.17.0] - 2026-12-24

The coding-agent CLIs on their current versions, fairer kills, and fewer wrong
verdicts.

### Added

- `--model-delay SECONDS` for `explore` and `run`, `model_delay` in a scenario or
  a matrix row: how long the fake model takes to answer. It answered at once, so
  a kill could come before a harness that saves in the background had saved
  anything, which hardly ever happens with a real model. The matrix uses 0.3 for
  the CLIs and the Claude Agent SDK. The GitHub Action has it as `model-delay`.
- Check `only_requested_effects`: nothing happens that the model did not ask
  for. A harness that filled in a missing order id itself, and paid a refund for
  order "", passed before. Bug zoo switch `default_args`.
- PROTOCOL.md describes the matrix config, and the README how to install the
  tester for your own project.

### Changed

- A model request that offers no tools gets a text answer. Before, the fake
  model called a tool anyway: a harness that forgot to send its tools passed,
  and one that asked for a chat title was blamed.
- Because of this and the next point, a repro recorded before 0.17.0 can replay
  differently if the harness sends such requests.
- The fake model keeps to `parallel_tool_calls: false` and Anthropic's
  `disable_parallel_tool_use`. A request for JSON output that the scenario
  cannot answer is reported as `tester_unsupported`, not as the harness's fault.
- `only_approved_effects` fails when the human was not shown every argument.
- `matrix` refuses unknown keys, and exits with 2 when there is nothing to run.
  It names the scenarios it skips.
- A mistake in a scenario or repro file, or a bug in the tester, exits with 2
  and a message. It used to exit with 1, which means "a check failed", or to
  blame the harness.
- `explore` prints the end of the harness's output. Output to stdout is now kept
  too. `replay` prints the command before it runs it.
- The examples, the matrix and the showdown page test Claude Code 2.1.357 (was
  2.1.332), Codex 0.180.0 (0.174.0), Goose 1.64.0 (1.61.1), Claude Agent SDK
  0.2.204 (0.2.189) and opencode v2, `@opencode/cli` 2.6.7 (was v1, 1.19.6).
- The Anthropic SDK example uses `anthropic` 2.25.0 (was 2.16.0) and
  `@anthropic-ai/sdk` 1.25.0 (was 1.16.0).
- The action pins the actions it uses to full commit ids, so it also runs where
  that is required.

### Fixed

- With `HTTP_PROXY` set, requests to the fake services went to the proxy.
- A Go harness that panicked passed, because Go also exits with code 2.
- `SIGTERM` left the harness running, and Ctrl-C did not stop a `matrix` soon.
- A whole MCP result passed to the model did not count as a success.
- A comment at the end of the action's `command` broke its script.
- DESIGN.md no longer describes parts that were never built, and the example
  READMEs list every switch.
- Home paths could still show up in a repro's events and in MATRIX.md.
- A scenario with a lookup in its script, or with many calls and no `limits`,
  failed every harness.
- A kill now also reaches processes that left the harness's process group, such
  as the server that opencode v2 runs. They lived on for a moment, and what they
  did was put down to the restarted harness. Linux only.
- The Goose example kept an older Goose when its pinned version changed.
- The Claude Agent SDK example with `CAS_STORE=batched` could not start again
  after a kill: it reused a session id that the CLI refuses.

### Findings

- The Anthropic SDKs raise their normal connection error when a stream is cut
  off, since Python 2.17.0 and Node 1.17.0.
- Claude Code keeps an interrupted call since 2.1.349. With a lookup tool it no
  longer pays twice after a kill, also through its shell tool.
- opencode v2 stops a running shell command on Ctrl-C and no longer ends with
  exit 0 on an empty model reply. A reused tool-call id now ends the run with an
  error instead of a second refund.
- Goose still drops the interrupted call and pays again, reported in
  [goose#13739](https://github.com/aaif-goose/goose/issues/13739).

## [0.16.0] - 2026-12-23

Milestones M15 and M16: the GitHub Action and the showdown page.

### Added

- A GitHub Action, `MrKuros/harness-tester`: one step tests your harness on
  every pull request, shows the result on the job page and uploads the report.
- A [showdown page](https://mrkuros.github.io/harness-tester/): Claude Code,
  Codex, opencode and Goose on the same task with the same faults, built from
  the matrix results.

## [0.15.0] - 2026-12-23

Faster: several runs at once, and results kept between matrix runs.

### Added

- `explore --jobs N`: several runs at once, by default half the cores and at
  most 4. About twice as fast with 4. It finds the same first failure as one
  run at a time. A failure that does not come back when replayed alone is
  shown, and then all runs are redone one by one: the runs may have been in
  each other's way. Pass `--jobs 1` if your harness uses a fixed port or a
  shared file.
- `matrix --reuse` keeps the last result of a harness that lists the files it
  depends on under `"inputs"`, as long as those files, its settings and
  packages, the scenario, the tester, the environment variables, and the Python
  and Node versions are the same. Errors, and failures that did not come back
  in the replay, are always tested again. A pass is kept even
  if it was luck, so test without `--reuse` now and then.

### Fixed

- `matrix` installs a harness's npm packages again when its `package.json` or
  lock file changed. Before, it kept testing the old versions.

### Changed

- The opencode example runs about 40% faster: opencode no longer converts its
  built-in list of models on every start.

## [0.14.0] - 2026-12-23

Milestone M14: the HTML report.

### Added

- `--html FILE` for `explore`, `run` and `replay` writes the result as a web
  page: a timeline of the run with kills and repeated effects marked, what to
  do about each failed check, and a replay command to copy. One file, no
  outside links.
- `matrix` also writes `report.html`: the tables, with each ✗ linked to its
  timeline.

### Fixed

- `replay` finds a home folder written as `~` inside an argument such as
  `env CONFIG=~/x`, not only at its start.

## [0.13.0] - 2026-12-23

Milestone M13: approvals in the coding-agent CLIs.

### Added

- Matrix rows with approvals for Claude Code, Codex, Goose and opencode
  (`refund_approval`). Before each refund, a hook asks the tester's approval
  desk: one shared `PreToolUse` script (`examples/approval_hook.py`), and a
  plugin for opencode.

### Findings

- All four respect a "no" and never refund without a "yes". After a kill right
  after an approved refund, the model's new call is approved again and the
  refund is paid twice.
- In all four, the tool runs without approval when the approval step itself
  breaks. Codex and Goose have a setting to block instead (`onFailure`,
  `on_failure`). Claude Code blocks only when the hook exits with 2, so a crash
  or a timeout lets the tool run. opencode carries on without a plugin that
  fails to load.

## [0.12.0] - 2026-12-23

Milestone M12: effects through the harness's own shell tool.

### Added

- Shell scenarios (`"shell": true`, built in: `refund_shell`). The scripted
  model asks the harness's own shell tool to run `curl` against the fake
  service, the way a coding agent really works. The tester sets `HT_SHELL=1`.
- A Ctrl-C while a shell command is running. If the command outlives it,
  `stops_after_cancel` fails, even when the harness itself has exited.
- The toy harness gets a shell tool and two bug switches, `orphan_shell` and
  `rerun_shell`.
- `refund_shell` in the matrix for the toy, Claude Code, Codex, opencode and
  Goose.

### Findings

- Ctrl-C stops `opencode run` but not the shell command it is running: the
  refund is paid after the Ctrl-C. Claude Code, Codex and Goose stop it.
- After a kill right after a shell refund, Claude Code sometimes pays twice (1
  of 24 runs, 7 of 16 with two model mistakes first): it saves its transcript
  in the background. Goose always does. Codex and opencode check first.

## [0.11.0] - 2026-12-23

Milestone M11: testing coding-agent CLIs.

### Added

- A careful scripted model. A scenario tool can be a read-only lookup for
  another (`"lookup_for": "refund"`). When the harness offers it, the model
  looks an earlier attempt up before asking for it again. So the test can
  tell a harness that keeps an interrupted call (the model finds the refund
  and stops) from one that loses it (the model pays again). New scenario
  `refund_lookup`, opt-in in the matrix.
- Matrix rows for four coding-agent CLIs: Claude Code (`claude -p`), Codex
  CLI (`codex exec`), opencode (`opencode run`) and Goose (`goose run`).
  Each is pinned, kept away from the user's accounts and the network, given
  the scenario's tools over MCP, and resumed with its own resume command
  after a kill. All run for free against the fake model: no account or key.
- Fix hints: the CLI prints "what to do" under each failed check, and
  MATRIX.md ends with "What to do when a check fails".
- Matrix rows may give a `setup` command, run once before the runs (Goose's
  pinned binary download).

### Changed

- Fake Anthropic API: a `system` turn with no content (Claude Code
  `-p --bare` sends one) is ignored instead of rejected.
- Fake Responses API: a tool offered inside a `namespace` tool (how Codex
  offers MCP tools) is called with that `namespace`, as the real API does.
- The scripted model reads a tool result's JSON after a short text header
  (Codex puts `Wall time: ...` in front).

### Findings

- None of Claude Code, Codex, opencode and Goose sends an idempotency key
  with an MCP tool call or retries one whose reply was lost: a lost reply or
  a kill right after a refund pays it twice in all four.
- After a kill, Codex tells the model an interrupted call was "aborted"
  though it ran, and Goose deletes the call without telling the model.
- With a lookup tool, Codex and opencode stop paying twice: they keep the
  interrupted call, so the model checks first. Claude Code (which saves its
  transcript too late) and Goose still pay twice.
- Codex and opencode end the task with exit 0 on an empty model reply.
- opencode keys tool calls by call id, so two calls with one id pay twice.

## [0.10.0] - 2026-12-05

Milestone M10: rate limits, the REMIT comparison, and a second approval answer.

### Added

- Model fault `rate_limited`: HTTP 429 with `Retry-After: 1` and
  `retry-after-ms: 100`. It is always offered, and it is the last number on a
  model call's tape, so older tapes keep their meaning. It counts as a
  transient error for `survives_one_error`. A model request sent after the
  429 that arrives within 80 ms of it gets another 429, as a real API would
  answer it.
  Mutation testing found that a harness retrying at once passed every check.
- Bug zoo switch `no_backoff`: retries a 429 at once. Mutation testing: 90
  of 110 caught.
- A second, different approval answer: when a run reaches the approval desk,
  exploration also runs a "yes", a kill right after the effect, and a "no" if
  the harness asks again. Found by comparing with REMIT's "FD" property. Bug
  zoo switch `ask_again`. `Choices(force=...)` takes a list of faults.
- DESIGN.md compares the results with the paper "Resume Means Resume"
  (REMIT, arXiv 2608.03836): what lines up, what the tester can't see yet, and
  what the paper doesn't cover. Nothing contradicts.

### Changed

- PROTOCOL.md: save the approval desk's answer and keep it; after a restart,
  ask again only if no answer was saved. It used to say to ask again after
  every restart, which is how a second "no" could follow a refund that
  already ran.
- The toy and the MCP examples retry a 429 like a 5xx, after waiting as
  `Retry-After` asks (at most 5 s). So do the Anthropic and Responses test
  fixtures.

### Findings (M10)

- LangGraph's usual approval loop asks the same question again after a kill
  and accepts a different answer; with a "no" after a refund that already
  ran, the order is refunded twice. (Corrected in 0.17.0: REMIT's "FD" and
  langgraph#6663 are the opposite case, a second answer that is ignored.)

### Fixed

- The toy reference with approvals asked again after a restart. A "no" after
  a refund that had already run made the model try again, and the order was
  refunded twice. Seeded runs found it only at 300 runs, so the matrix showed
  ✓. It now saves the answer before acting on it.

## [0.9.0] - 2026-12-05

Milestone M9: checking the tester itself.

### Added

- Mutation testing of the toy reference (`tests/mutate_toy.py`): 79 of 97
  mutants caught. The other 18 are listed and explained in DESIGN.md: 14
  change nothing a check can see, 2 need a `429` model fault the tester
  doesn't have yet, 1 needs two lost replies in a row.
- Check `survives_one_error`: when the only fault in a run was one transient
  error (500, 503, lost or cut-off reply, lost ack), the harness must finish.
  Mutation testing showed that a harness giving up after one 500 passed every
  check.
- Bug zoo switch `no_retry`.
- A test that runs the same exploration in two tester processes with
  different `PYTHONHASHSEED` values and requires identical repros.
- Framework tests (`HT_FRAMEWORK_TESTS=1`) now also run every plain-SDK
  example (OpenAI Python and JS on Chat Completions and Responses, streamed
  or not; Anthropic Python and JS; MCP Python and JS) from their own venvs.
  Before, they ran only when the SDK happened to be installed.

### Findings (M9)

- One 503 from a tool ends a LangGraph run: `ToolNode` re-raises every tool
  exception except bad arguments (`_default_handle_tool_errors` in
  langgraph-prebuilt 1.1.3). `RetryPolicy()` survives it but pays twice after a
  lost reply (#9622) unless the tool sends an idempotency key; with a key it
  passes both. Every other framework in the matrix survives one error (the
  matrix rows don't stream, so a cut-off stream is tested only on the
  plain-SDK examples).

### Fixed

- Examples that the new tests caught, all broken since M5 without anyone
  seeing it: the OpenAI SDK examples (Python and JS) and the MCP Python
  example took an empty model reply as the final answer; the MCP Python
  example gave up when the model called an unknown tool.
- The Anthropic SDK and OpenAI SDK examples and two test fixtures gave up
  after one failed model call (a 500 or a cut-off stream); they now ask once
  more. The stdlib MCP fixture now retries a failed tool call once with the
  same key.
- While a request sits in a window the tester waits on purpose (to group
  parallel requests), the 30 s hang clock is paused, for up to 300 s in all.
  A harness with many queued requests could be reported as hung.
- DESIGN.md's fault table was missing the faults added since M5.
- The docs cited LangGraph #8039 for the `durability="async"` finding. #8039 is
  a related write-order race under `durability="sync"`; the citations now say so.

## [0.8.0] - 2026-12-05

Milestone M8: lost work.

### Added

- Model fault `reuse_id` (OpenAI Chat Completions only): the last tool call in
  a reply gets the id handed out just before it, a sibling's or an earlier
  call's. Some OpenAI-compatible providers do this. It comes after `cancel` on
  a tape, so older tapes keep their meaning.
- Check `results_match_calls` (HC-06): every success the harness sends the
  model is the world's response for that call's own arguments. A harness whose
  idempotency key is the call id alone fails it when an id is reused: the
  service answers the second refund with the first one's result.
- Check `same_end_state` (HC-09): when the only faults were kills or a reused
  call id, the run ends like one without faults: exit 0, and each scripted
  effect exactly once.
- Bug zoo switches `key_by_call_id` and `giveup_on_restart`.

### Findings (M8)

- A key made from the tool-call id alone breaks when the provider repeats an
  id: the service answers the second refund with the first one's result, and
  the harness tells the model it worked. Every LangGraph setup keyed by
  `tool_call_id` fails `results_match_calls` on `refund_pair`.
- The Vercel AI SDK (Chat Completions) sends two calls that share an id back
  as two copies of the first call (`convertLanguageModelContent` in `ai`
  7.0.176 finds calls by id). The second refund drops out of the conversation
  and is paid again.
- No framework gave up after a kill. Every `same_end_state` failure in the
  matrix is a refund paid twice, already reported by the one-refund check.

### Changed

- The scripted model counts a call as done only when the success it sees
  repeats that call's own arguments, so another call's result no longer fools
  it.
- The toy reference and the `openai_sdk` and `mcp_harness` examples build their
  idempotency key from the call id plus a hash of the arguments, and count
  results instead of matching ids to find calls still to run.
- Two calls that share an id may get one or two tool results; the fake model
  API accepts both.
- New matrix row: Vercel AI SDK on Chat Completions.

## [0.7.0] - 2026-12-03

Milestones M6 (Ctrl-C) and M7 (approvals).

### Added (M7: approvals)

- An approval desk (`HT_APPROVAL_URL`): the harness asks before a tool that
  needs approval, and the tester plays the human. It says yes, says no
  (`deny`), or kills the harness while it waits (`crash_while_waiting`).
- Tools can be marked `"approval": true`. New built-in scenario
  `refund_approval`, and a new check `only_approved_effects`: every effect of
  such a tool uses up its own earlier "yes" for the same tool and arguments.
- Approval support in the toy (`TOY_APPROVALS=1`, bug switch `ignore_deny`),
  LangGraph (`LG_APPROVALS=1`, `interrupt()`), the OpenAI Agents SDK
  (`AGENTS_APPROVALS=1`, `needs_approval`) and the Claude Agent SDK
  (`CAS_APPROVALS=1`, `can_use_tool`). All four pass a "no" and a kill while
  waiting.
- Matrix rows can list the scenarios they run. Without a list, a row runs every
  scenario whose tools need no approval.

### Findings (M7)

- LangGraph `interrupt()`, OpenAI Agents `needs_approval` and Claude Agent SDK
  `can_use_tool` all honor a "no" and ask again after a kill while waiting.
- The OpenAI Agents SDK asks for approval before it checks the tool call's
  arguments, so a human can be asked about a call with broken JSON. The matrix
  found it because the example crashed on such a call; the example now rejects
  it without asking.

### Changed

- Exploration starts with a run where nothing goes wrong, then forces every
  fault that run could have injected (each fault at each point) once, alone, at
  its first chance. Only
  then come the seeds. Coverage no longer depends on how the seeds fall (with
  the new faults, some "one refund per order" cells had become `untested`).
- Repro files replace the user's home folder with `~` and the working folder
  with `.` in the harness's error output.

### Added (M6: Ctrl-C)

### Added

- Ctrl-C faults: the tester sends `SIGINT` to the harness's process group while
  a model reply is on its way (`cancel`), or as a tool request arrives
  (`cancel`, `cancel_then_fail` with a 503, `cancel_then_lost_ack` after the
  effect). The request already on its way still goes through; there is no
  restart after a Ctrl-C. New options come last on a tape.
- New check `stops_after_cancel`: no tool request sent after the Ctrl-C may
  take effect, and the harness must exit within 10 seconds. `no_self_crash`
  accepts exit code 130 or death by `SIGINT` after a Ctrl-C.
- Every exploration adds one run with a Ctrl-C at the first model call.
- `tool_request` and `effect` events carry `late: true` when the request was
  sent after the Ctrl-C.
- Bug zoo switch `ignore_cancel`.
- Every exploration also adds a Ctrl-C at the first tool request and right
  after the first effect; `stops_after_cancel` counts as tested only with a
  Ctrl-C at both a model call and a tool request.
- After a Ctrl-C any exit code is accepted (click/typer CLIs exit 1), the 10 s
  grace counts from the Ctrl-C, save points are no longer held, and the tester
  waits 50 ms before answering the request it interrupted. Requests are numbered
  as their first line arrives, so one sent just before the Ctrl-C is not late.
- The Python save point helper sends `end` even when Ctrl-C interrupts it while
  it waits for `begin`.

### Findings

- In the OpenAI Agents SDK (Python) and the Claude Agent SDK, a sync tool runs
  in a worker thread. Ctrl-C does not stop it, Python waits for it at exit, and
  a retry inside the tool pays the refund after the Ctrl-C.

## [0.6.0] - 2026-12-03

Milestone M5: model mistakes.

### Added

- Three new model faults, the mistakes real models make: `unknown_tool` (calls a
  tool that was never offered), `missing_args` (valid JSON, a required argument
  left out) and `empty_reply` (no text, no tool call). They come after the old
  faults on a tape, so saved tapes keep their meaning.
- New check `recovers_from_model_mistakes`: if the only faults in a run were
  model mistakes, the harness must still finish the task. Every exploration now
  also runs each mistake once on its own, so this check is always exercised.
- Bug zoo switch `trust_empty_reply`.
- `AGENTS_TOOL_NOT_FOUND` in the OpenAI Agents examples (Py and JS).

### Fixed

- The toy harnesses, the MCP example and the Anthropic SDK examples ask the
  model again after an empty reply instead of treating it as the answer.
- Two test harnesses ran a refund for any tool name, so an unknown tool could
  pay twice. They now check the name.
- The fake Anthropic API rejects an empty message before the last one, as the
  real API does. A streamed empty Chat reply starts with `content: ""`.

### Findings

- An empty model reply ends the run as if it were the final answer in
  LangGraph, the OpenAI Agents SDK (Py and JS) and the Vercel AI SDK. The Claude
  Agent SDK asks again.
- The OpenAI Agents SDK aborts on an unknown tool name by default
  (`tool_not_found_behavior="raise_error"`); `"return_error_to_model"` recovers.

## [0.5.0] - 2026-12-03

Milestone M4: save points in more of the framework examples.

### Added

- `harness_tester_shim.mjs`: a save point helper for JavaScript with no
  dependencies. Nested saves count once, `end` is sent even on error, and it
  does nothing outside the tester.
- Python helper: generic `wrap_methods`. `wrap_checkpointer` now uses it.
- Save points in the examples: `AGENTS_SAVE_POINTS=1` (Python `SQLiteSession`,
  JS `FileSession`) and `VERCEL_SAVE_POINTS=1` (save in `onStepEnd`).
- Framework tests pin a crash just before and just after each save.
- Diagrams: save point kill moments, the LangGraph async save race, and when
  the Python and JS Agents SDKs save.

### Changed

- Each harness in a matrix config can set its own number of runs (`"runs"`),
  and the LangGraph save point rows use 120 seeds. The race needs three order choices and a crash at the right
  save, so 40 seeds found it only in some runs.
- All docs rewritten in short, plain sentences. New README for the toy harness.
  `MATRIX.md` starts with a guide to reading a cell.
- The Claude Agent SDK session store is left out of save points: the CLI
  decides on its own timing how entries are grouped into saves.

### Fixed

- The nested save guard (Python contextvar, JS `AsyncLocalStorage`) is cleared
  when the save ends. Before, a task started inside a save but saving after it
  ended was silently skipped.
- `wrap_methods` raises a clear `TypeError` when a plain `def` returns an
  awaitable, instead of ending the save point before the write runs.
- Vercel example: the SDK swallows `onStepEnd` errors, so a failed save now
  gives up on purpose.

### Findings

- `@openai/agents` (JS) 0.23.1 writes the session only once, when a plain
  `run()` finishes. Python writes the input and then each turn. A crash mid-run
  in JS starts over.

## [0.4.0] - 2026-12-03

Milestone M3: save points.

### Added

- Save points: a harness wraps each of its own saves in `POST $HT_SAVE_URL`
  `begin` and `end`. The tester can kill it at either end and orders saves that
  happen at the same time, using the same tape, shrink, replay and matrix.
- `harness_tester_shim` for Python (standard library only): `save_point`,
  `async_save_point` and `wrap_checkpointer` for LangGraph. It is on
  `PYTHONPATH` under the tester and does nothing outside it.
- Toy harness: `TOY_SAVE_POINTS=1` and the bug switch `save_async`.
- LangGraph example: `LG_SAVE_POINTS=1`.
- Every survey starts with one run without faults, so
  `completes_without_faults` is always checked.
- Matrix and explore mark a repro that fails the same way but with a different
  history (`≈`), apart from one that did not fail the same way (`⚠`).

### Changed

- Seeded faults use p/k on the k-th pass of the same kind of point. With save
  points a run passes many save decisions before the tool's effect, and a flat
  p spent the fault budget there. Old tapes replay the same.
- After each release the gate waits a quiet window before it picks, so a thread
  that just got its answer joins the batch on every replay. Wide window is now
  50 ms (was 20 ms).

### Fixed

- `async_save_point` sends `begin` and `end` on their own threads, not the
  default executor, which `begin` calls could fill up.
- A save cancelled while its `begin` waits still sends `end`. Before, the gate
  stayed held until the incarnation timed out.
- Every non-`begin` request to the save path skips the gate, so an `end` always
  reaches the gate its `begin` holds.
- `survey` runs every requested seed plus the run without faults, instead of
  dropping the last seed.

### Findings

- LangGraph with the default `durability="async"` (the
  [#8039](https://github.com/langchain-ai/langgraph/issues/8039) /
  [#9240](https://github.com/langchain-ai/langgraph/issues/9240) kind): the
  tools step can make its effect before the checkpoint that holds the call is
  written. A crash there loses the call id, so a key based on it cannot stop
  the repeat. `durability="sync"` passes. Black-box runs missed this in 60
  seeds.

## [0.3.0] - 2026-12-02

Milestone M2: real frameworks.

### Added

- `harness-tester matrix`: runs every contract per harness and scenario, marks
  a cell `untested` when the risky states were never reached, and caches Python
  environments per requirements file.
- `run --tape` for hand-written decision tapes.
- Order decisions get their own stream on the tape. Repro files record order,
  parallel and window.
- Examples: LangGraph (with a `RetryPolicy` variant), OpenAI Agents SDK JS,
  Vercel AI SDK, Claude Agent SDK (with MCP, key and `CAS_STORE` variants). The
  Python Agents example gets a default tool error variant.
- Opt-in framework tests (`HT_FRAMEWORK_TESTS=1`) and a guide to reading tapes.
- Example dependencies are pinned in requirements files.

### Changed

- MCP-style tool names (`mcp__<server>__<tool>`) are resolved in the core for
  every model API.
- Once a harness sends parallel requests, explore, survey, shrink and replay
  keep the wide window.

### Fixed

- Replay, shrink and repro use the window a run started with, not a later one.
  This caused false "does not replay identically" reports.
- Matrix: redo a setup that did not finish, `--out` is relative to the caller,
  a cell that errors shows as error instead of stopping the matrix, bad configs
  are rejected, and at-most-once counts as tested only after a lost ack and a
  kill after an effect of that tool.
- CLI rejects bad tapes, negative windows, `--runs < 1` and a missing `--out`
  directory. Old repros without an order stream get a warning.
- Harness stderr goes to a file and the process group is killed after every
  incarnation, so leftover child processes no longer hang the run.
- Bad model, MCP and tool requests count as the harness's fault, not
  `tester_error`. Runs with tester-side problems report only those.
- Scenario tool paths win over the model and MCP routes. Request bodies are
  capped at 16 MiB.

### Findings

- LangGraph `RetryPolicy()` pays twice when a reply is lost
  ([#9622](https://github.com/langchain-ai/langgraph/issues/9622)), and its
  retry of a whole step repeats a sibling call that already worked.
- OpenAI Agents SDK default tool error handling pays twice when a reply is lost
  ([openai-agents#5573](https://github.com/openai/openai-agents-python/issues/5573)).
- OpenAI Agents SDK (JS), Vercel AI SDK (saving in `onStepEnd`) and Claude
  Agent SDK (even with `session_store_flush="eager"`) lose a tool call killed
  after its effect, so the refund is paid again after restart.
- LangGraph `tools_condition` ignores `invalid_tool_calls` and ends the run as
  if it worked.
- `@openai/agents` (JS) throws a raw undici error when a stream is cut.

## [0.2.0] - 2026-12-02

Milestone M1: more model APIs, MCP and JSON scenarios.

### Added

- Model APIs as pluggable wire formats, one module each, found automatically.
- Streaming (SSE) and a `stream_cut` fault.
- OpenAI Chat Completions streaming, the OpenAI Responses API (plain and
  streaming), and the Anthropic Messages API (plain and streaming).
- A fake MCP server over Streamable HTTP, for both the 2026-07-28 stateless
  spec and the older `initialize` specs.
- Scenarios as JSON files, plus the `refund_pair` scenario (two tool calls in
  one model reply).
- Parallel requests are held, then delivered in an order picked from the tape.
  `--window` for slow machines.
- Examples on the official SDKs: `anthropic_sdk`, `mcp_harness`, and Responses
  and streaming modes for `openai_sdk`, plus an OpenAI Agents SDK harness.
- Model API features the fake does not support are reported as tester gaps.

### Changed

- One generic world serves every tool over HTTP and MCP, with idempotency keys
  and the same fault points. Contracts come from the scenario.
- Shrink ignores numbers in failure details.

### Fixed

- The scripted model confirms tool calls by the call id it gave, or by
  argument values (`50 == 50.0`). A refund with the wrong amount no longer
  counts as success.
- Errors inside the tester are reported as `tester_error`, not blamed on the
  harness.
- JSON Schema type lists such as `["string", "null"]` work.
- The OpenAI fakes reject unanswered or orphan tool calls, like the real APIs.
- Requests from a killed process no longer take order decisions, and a
  connection that arrives between a kill and the restart is dropped.
- Parallel requests are ordered by content, not by random JSON-RPC ids.
- Invalid model requests and unknown tool paths show up in the history.
- Streaming Chat Completions sends usage only when asked, like the real API.
- Repro files record `--window`, and replay uses it.

### Findings

- OpenAI Agents SDK (Python, `Runner` + `SQLiteSession`) pays a refund twice
  when killed between the tool's effect and the session save.
- The OpenAI Node SDK and both Anthropic SDKs throw an unexpected error type
  when a stream is cut.

## [0.1.0] - 2026-12-02

Milestone M0: the black-box core.

### Added

- Runs an agent harness in any language as a child process, against a fake
  OpenAI Chat Completions model and fake tool services.
- Faults: model errors, lost replies, malformed tool arguments, tool failures
  before and after the effect, and `SIGKILL` with restart.
- Contracts checked against the fake world, not against what the harness says.
- Failures shrink to a minimal decision tape and replay exactly.
- CLI with `explore` and `replay`.
- The `refund` scenario, a toy refund harness in Python (with a bug zoo) and
  Node, and harnesses on the official OpenAI SDKs.

### Findings

- Every bug in the toy bug zoo is found, shrunk and replayed.

## Tags

Each version is tagged at the last commit of its milestone. Before 0.5.0 the package
version in `pyproject.toml` was still `0.0.1`.

| Version | Tag | Commit | Last commit of the milestone |
| --- | --- | --- | --- |
| 0.19.0 | `v0.19.0` | (the commit that sets the version to 0.19.0) | A model reply that is lost on every try |
| 0.18.1 | `v0.18.1` | (the commit that sets the version to 0.18.1) | `matrix` saves results without `--reuse` too |
| 0.18.0 | `v0.18.0` | (the commit that sets the version to 0.18.0) | Documentation website, a guide for coding agents, one more fault combination |
| 0.17.0 | `v0.17.0` | (the commit that sets the version to 0.17.0) | Current CLI versions, fairer kills, fewer wrong verdicts |
| 0.16.0 | `v0.16.0` | (the commit that sets the version to 0.16.0) | M15 and M16: the GitHub Action, the showdown page |
| 0.15.0 | `v0.15.0` | (the commit that sets the version to 0.15.0) | Parallel runs in `explore`, `matrix --reuse` |
| 0.14.0 | `v0.14.0` | (the commit that sets the version to 0.14.0) | M14: the HTML report |
| 0.13.0 | `v0.13.0` | (the commit that sets the version to 0.13.0) | M13: approvals in the coding-agent CLIs |
| 0.12.0 | `v0.12.0` | (the commit that sets the version to 0.12.0) | M12: shell scenarios |
| 0.11.0 | `v0.11.0` | (the commit that sets the version to 0.11.0) | M11: coding-agent CLIs in the matrix |
| 0.10.0 | `v0.10.0` | (the commit that sets the version to 0.10.0) | Matrix results for M10 |
| 0.9.0 | `v0.9.0` | (the commit that sets the version to 0.9.0) | Matrix results for M9 |
| 0.8.0 | `v0.8.0` | (the commit that sets the version to 0.8.0) | Matrix results for M8 |
| 0.7.0 | `v0.7.0` | (the commit that sets the version to 0.7.0) | Matrix results for M6 and M7 |
| 0.6.0 | `v0.6.0` | (the commit that sets the version to 0.6.0) | Matrix results for M5 |
| 0.5.0 | `v0.5.0` | (the commit that adds this table) | Sets the package version to 0.5.0; the code is that of `6445422` |
| 0.4.0 | `v0.4.0` | `c251a27` | Ignore local handoff notes |
| 0.3.0 | `v0.3.0` | `404fd62` | Fix review findings: process cleanup, harness input errors, route priority, argument checks |
| 0.2.0 | `v0.2.0` | `0e2cbab` | Fix remaining known issues before M2 |
| 0.1.0 | `v0.1.0` | `3da5cab` | M0: black-box harness tester |

[Unreleased]: https://github.com/MrKuros/harness-tester/compare/v0.19.0...HEAD
[0.19.0]: https://github.com/MrKuros/harness-tester/compare/v0.18.1...v0.19.0
[0.18.1]: https://github.com/MrKuros/harness-tester/compare/v0.18.0...v0.18.1
[0.18.0]: https://github.com/MrKuros/harness-tester/compare/v0.17.0...v0.18.0
[0.17.0]: https://github.com/MrKuros/harness-tester/compare/v0.16.0...v0.17.0
[0.16.0]: https://github.com/MrKuros/harness-tester/compare/v0.15.0...v0.16.0
[0.15.0]: https://github.com/MrKuros/harness-tester/compare/v0.14.0...v0.15.0
[0.14.0]: https://github.com/MrKuros/harness-tester/compare/v0.13.0...v0.14.0
[0.13.0]: https://github.com/MrKuros/harness-tester/compare/v0.12.0...v0.13.0
[0.12.0]: https://github.com/MrKuros/harness-tester/compare/v0.11.0...v0.12.0
[0.11.0]: https://github.com/MrKuros/harness-tester/compare/v0.10.0...v0.11.0
[0.10.0]: https://github.com/MrKuros/harness-tester/compare/v0.9.0...v0.10.0
[0.9.0]: https://github.com/MrKuros/harness-tester/compare/v0.8.0...v0.9.0
[0.8.0]: https://github.com/MrKuros/harness-tester/compare/v0.7.0...v0.8.0
[0.7.0]: https://github.com/MrKuros/harness-tester/compare/v0.6.0...v0.7.0
[0.6.0]: https://github.com/MrKuros/harness-tester/compare/v0.5.0...v0.6.0
[0.5.0]: https://github.com/MrKuros/harness-tester/compare/v0.4.0...v0.5.0
[0.4.0]: https://github.com/MrKuros/harness-tester/compare/v0.3.0...v0.4.0
[0.3.0]: https://github.com/MrKuros/harness-tester/compare/v0.2.0...v0.3.0
[0.2.0]: https://github.com/MrKuros/harness-tester/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/MrKuros/harness-tester/releases/tag/v0.1.0
