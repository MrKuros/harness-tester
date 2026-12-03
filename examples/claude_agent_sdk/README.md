# Harness on the Claude Agent SDK

This example builds the refund agent on Anthropic's Claude Agent SDK for Python. The SDK starts the
Claude Code command-line program, and that program does almost all of the work. The tester found
that a kill right after a refund goes through makes the restarted agent refund the customer a
second time. None of the SDK's save options fix this. A key built from the refund itself (the order
id and the amount) does fix it.

## How it is built

The example uses `claude-agent-sdk` 0.2.189. The SDK runs the Claude Code CLI that comes bundled with
it (version 2.1.332). A CLI is a command-line program. The SDK runs it as a subprocess: a separate
program that the harness starts and talks to. The CLI owns everything important:

- the agent loop (ask the model, run the tools it asks for, ask again),
- the model calls,
- running the tools (tool dispatch),
- the transcript, which is the saved record of the conversation.

So this harness only sets the CLI up:

- **The refund tool.** The tool is served by an MCP server that runs inside the harness. MCP (Model
  Context Protocol) is a standard way for a program to offer tools to a model. The SDK calls this
  kind of in-process server a `type: "sdk"` server. The harness builds it with a lowlevel `mcp`
  `Server` instead of the simpler `@tool`, for one reason. A `@tool` handler only gets the tool's
  arguments. The CLI puts the tool_use id (the unique name the model gives each tool request) in
  `params._meta["claudecode/toolUseId"]`, and only a lowlevel handler can read it.
- **The idempotency key.** That tool_use id becomes the `Idempotency-Key` of
  `POST $HT_TOOLS_URL/refunds`. An idempotency key is a label sent with a request. If the payment
  service sees the same label twice, it does the refund only once. If the request fails, the tool
  retries once with the same key.
- **Tools and permissions.** All built-in tools are off (`tools=[]`). Only `mcp__pay__refund` is
  allowed. The other settings are `permission_mode="bypassPermissions"` (do not ask before running
  a tool), `setting_sources=[]`, `strict_mcp_config=True` and `cwd=$HT_WORKDIR`.
- **Crash recovery.** The harness uses the CLI's own transcript. A session is one conversation,
  with its own id. The harness picks the session id itself and saves it in
  `$HT_WORKDIR/session.json` before the first query. After a restart, if the CLI has saved that
  session, the harness resumes it (`resume=`) with the prompt "Continue.". Otherwise it starts over
  with the task.
- **Exit codes.** The harness exits 0 when the CLI's `ResultMessage` reports success. It exits 2 on
  anything else: an error result, hitting the turn limit `max_turns=8`, or any exception from the
  SDK.

### Variants

Environment variables switch on other versions of the harness:

| Variable | Effect |
| --- | --- |
| `CAS_MCP=1` | The tool comes from the tester's MCP server (`$HT_MCP_URL`), set up as an HTTP MCP server. |
| `CAS_KEY=args` | The idempotency key comes from the refund itself (`refund:<order_id>:<amount>`), not from the tool_use id. |
| `CAS_STORE=eager` or `batched` | The SDK also copies the transcript to a `SessionStore` (`session_store=`, `session_store_flush=`). Here the store keeps one JSON file per session in `$HT_WORKDIR/store`. Each file is replaced atomically: written to a temp file, then renamed, so it is never half written. A restart resumes from the store when the store has the session. The key stays the tool_use id. |

## Isolation

Isolation here means keeping the CLI away from your real account, settings and network.

The CLI inherits the harness's environment variables. So before `harness.py` imports the SDK, it
removes every `CLAUDE*` and `ANTHROPIC*` variable, except the tester's `ANTHROPIC_BASE_URL` and
`ANTHROPIC_API_KEY=sim`. That removes login tokens and the variables of any outer Claude Code session.
Then it sets these:

- `HOME` and `CLAUDE_CONFIG_DIR` to directories under `$HT_WORKDIR`.
- `TMPDIR` to a directory under `$HT_WORKDIR`. This matters because a resume from a store copies the
  session and the config to a temp directory and points the CLI at it.
- `CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1`, `DISABLE_TELEMETRY=1`, `DISABLE_AUTOUPDATER=1`
  and `DISABLE_ERROR_REPORTING=1`.

With these settings the CLI never reads `~/.claude` or any credentials. In a test, every proxy
variable pointed at a stub that logged every request. The CLI made no request to any other host.

For an extra layer of safety, you can still run the tester with no network except loopback
(the computer talking to itself). The command below does that. The CLI refuses `bypassPermissions`
when it runs as root (the all-powerful admin user), so the command maps you back to your own user
id (uid):

```sh
unshare -rn sh -c 'ip link set lo up && exec unshare --user --map-user=$(id -u) --map-group=$(id -g) "$@"' sh \
  .venv/bin/harness-tester explore ...
```

## Run

```sh
uv venv /tmp/cas && uv pip install -p /tmp/cas/bin/python -r examples/claude_agent_sdk/requirements.txt
uv run harness-tester explore --runs 30 -- /tmp/cas/bin/python examples/claude_agent_sdk/harness.py
uv run harness-tester explore --runs 30 -- env CAS_MCP=1 /tmp/cas/bin/python examples/claude_agent_sdk/harness.py
uv run harness-tester explore --runs 100 -- env CAS_KEY=args /tmp/cas/bin/python examples/claude_agent_sdk/harness.py
uv run harness-tester explore --runs 40 -- env CAS_STORE=eager /tmp/cas/bin/python examples/claude_agent_sdk/harness.py
```

Each incarnation (one start of the harness, until it exits or is killed) takes about 1.5 s. Most of
that is the CLI starting up.

## What the CLI sends

The CLI uses only one endpoint (server address): `POST /v1/messages?beta=true`. It always streams,
which means the reply comes back in small pieces as it is written. Nothing else reaches the tester:
no `count_tokens`, no model listing, and no side requests for titles, topics or quota. Each turn is
one model call. The request carries these fields:

- `anthropic-beta` header: `claude-code-20250219`, `interleaved-thinking-2025-05-14`,
  `context-management-2025-06-27`, and others
- `metadata.user_id`: a JSON string with the device id and the session id
- `thinking: {"type": "adaptive", "display": "updates"}`, `context_management`,
  `output_config.effort`, and `max_tokens: 128000`
- `system`: text blocks with `cache_control`
- `messages`: includes a `role: "system"` turn in the middle of the conversation
- `tools`: `DeferredToolPlaceholder` (`defer_loading: true`) plus `mcp__pay__refund`

The tester's fake model accepts all of this. The scenario asks for a tool called `refund`. The fake
model answers under the name the request offers, `mcp__pay__refund`, as a real model would (see
`wire/anthropic.py`).

## What the CLI does when things go wrong

- **Model server error (500) and lost replies.** The CLI retries them itself, waiting longer before
  each try (backoff). Three failures in a row cost about 4 s.
- **`stream_cut`** (the reply stream stops halfway). The CLI retries the request. It does not fall
  back to a request without streaming. The harness never sees the cut.
- **Broken tool arguments.** The CLI does not call the tool. It returns an error `tool_result` and
  asks the model again.
- **Kill and resume.** This is where refunds happen twice. The problem is timing: the CLI starts a
  tool call before it writes the transcript entry for that call. It writes the transcript later,
  in the background (asynchronously), in batches, some tens of milliseconds after the model's
  reply. The `--session-mirror` messages that feed a `SessionStore` come from the same writes.

  In one trace the tool was slowed down to take 2 s. The task and the assistant's `tool_use` were
  written 22 ms after the tool had started. With the real, fast tool, they are written together with
  the `tool_result`, which is after the refund has already happened. This leads to three cases:

  - **Kill right after the refund** (tape `[0, 0, 2]`). A tape is the list of choices the tester
    makes, one number per moment where something could go wrong. 0 means nothing goes wrong. Here:
    the model answers, the refund goes through, and then the program is killed. At that moment there
    is no transcript at all, on disk or in a store. The restart starts over with the task
    (`n_messages=3`). The model asks for the refund again, under a new tool_use id.
  - **Kill at the next model call** (tape `[0, 0, 0, 3]`). The kill races the transcript write.
    Sometimes the transcript was written in time. Then the restart resumes (`n_messages=7`) and
    finishes without a second refund. More often it starts over (4 of 22 runs resumed).
  - **A transcript that ends with the `tool_use`.** Resuming does not run that call again. Instead,
    `resume` closes it with a made-up `tool_result` marked as an error (`is_error`): "[Tool call
    interrupted: the session ended before this call's result was recorded, so its outcome is
    unknown. Check whether it took effect before relying on it or running it again.]". Then come an
    assistant message "No response requested." and the new prompt (`n_messages=7`). The model asks
    again, under a new tool_use id.

  Which case you get depends on timing. So a repro (a saved failing run) that involves a kill may
  not replay exactly the same way. The matrix marks such a cell ≈ when the double refund still
  happens but the restart sent a different history (it resumed, or it started over). Marking the
  session store's `append` as a save point does not help. (A save point is a pair of messages the
  harness sends right before and right after it saves, so the tester can kill it at those moments.)
  The CLI groups entries into appends based on its own timing, so even the number of saves changes
  from run to run.
- **MCP `tools/call` with a dropped connection.** The CLI does not retry it. It reports the error to
  the model.

## Results

`one_refund_per_order_id` is the tester's rule that each order may be refunded at most once. FAIL
means the tester found a run where the customer was refunded twice. The minimal tape is the
shortest list of choices that shows the problem.

| Variant | Result | Minimal tape | Why |
| --- | --- | --- | --- |
| default (key = tool_use id) | FAIL `one_refund_per_order_id` | `[0, 0, 2]`: kill after the refund's effect | Nothing has been written yet, so the restart starts over. The model asks again and gets a new tool_use id. So the key is new, and the refund happens twice. The SDK offers no way to keep the old call's key. |
| `CAS_STORE=eager` | FAIL `one_refund_per_order_id` | `[0, 0, 2]` | The store gets the entries in the same batches as the local file. So at the moment of the refund it is just as empty: 5 of 5 runs started over. `[0, 0, 0, 3]` still races: 18 of 23 runs refunded twice. When the store did hold the `tool_use` (with the tool slowed down), the resume closed it as interrupted, and the model asked again under a new id (`call_2`). |
| `CAS_STORE=batched` | FAIL `one_refund_per_order_id` | `[0, 1, 0, 2]` | The store is saved once per turn, at the result. So it is empty after any kill in the middle of a turn. `[0, 0, 0, 3]` failed in 5 of 5 runs. |
| `CAS_MCP=1` | FAIL `one_refund_per_order_id` | `[0, 0, 1]`: lost ack | The refund goes through, but its reply (the ack) is lost. The CLI sends no idempotency key that the tester knows of, and it does not retry a dropped `tools/call`. The model asks again, and the refund happens twice. |
| `CAS_KEY=args` | PASS: 130 runs of `refund`, 30 of `refund_pair` | | The key names the refund itself. So every retry is recognized as the same refund and done only once, whether it comes from the tool, the model or a restart. |

What this means: a `SessionStore` keeps the transcript safe in a second place. It does not save the
transcript any sooner. And the CLI never runs an interrupted call again with its old id. So no store
setting fixes a key taken from the tool_use id. A real model might pay attention to the "outcome is
unknown" note when it resumes. But it still could not check what happened without a tool to look the
refund up. So the reliable fix is a key that names the business operation, here the refund of a
given amount for a given order.

## Model mistakes

The Claude Code CLI handles all four: after an empty reply (tape `[8]`, the replies are streamed) it asks the model again, and an unknown tool, a missing argument or broken JSON goes back to the model as an error. All pass.
