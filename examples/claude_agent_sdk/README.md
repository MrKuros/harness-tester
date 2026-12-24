# Harness on the Claude Agent SDK

This example builds the refund agent on Anthropic's Claude Agent SDK for Python. The SDK starts the
Claude Code command-line program, and that program does almost all of the work. The tester found
that a kill right after a refund goes through makes the restarted agent refund the customer a
second time. None of the SDK's save options fix this. A key built from the refund itself (the order
id and the amount) does fix it.

## How it is built

The example uses `claude-agent-sdk` 0.2.204. The SDK runs the Claude Code CLI that comes bundled with
it (version 2.1.357). A CLI is a command-line program. The SDK runs it as a subprocess: a separate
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
  with the task, under a new id, because the CLI can refuse the old one ("already in use").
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
| `CAS_APPROVALS=1` | The refund needs approval. The CLI asks the SDK's `can_use_tool` callback, which asks the tester's [approval desk](../../docs/reference/rules.md#approvals). `permission_mode` is then `default`, and the refund is not in `allowed_tools`. Use it with `--scenario refund_approval`. |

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
uv run harness-tester explore --model-delay 0.3 --runs 30 -- /tmp/cas/bin/python examples/claude_agent_sdk/harness.py
uv run harness-tester explore --model-delay 0.3 --runs 30 -- env CAS_MCP=1 /tmp/cas/bin/python examples/claude_agent_sdk/harness.py
uv run harness-tester explore --model-delay 0.3 --runs 100 -- env CAS_KEY=args /tmp/cas/bin/python examples/claude_agent_sdk/harness.py
uv run harness-tester explore --model-delay 0.3 --runs 40 -- env CAS_STORE=eager /tmp/cas/bin/python examples/claude_agent_sdk/harness.py
```

`--model-delay 0.3` makes the fake model take 0.3 s to answer. The CLI saves in the background, so with a
model that answers at once a kill can come before anything is saved. A real model is never that fast.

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
- **Kill and resume.** This is where refunds happen twice. Since CLI version 2.1.349 the transcript
  gets a `call-started` line before a tool runs, and so does a `SessionStore` with
  `session_store_flush="eager"`. After a kill right after the refund (tape `[0, 0, 2]`) the restart
  resumes (`n_messages=7`). The CLI does not run the interrupted call again. It closes it with a note
  that the call was interrupted and its outcome is unknown. (A tape is the list of choices the tester
  makes, one number per moment where something could go wrong. 0 means nothing goes wrong.) The
  scripted model cannot check what happened, so it asks again. The new request has a new tool_use id,
  so also a new key, and the refund happens twice.

  A kill at the next model call (tape `[0, 0, 0, 3]`), when the tool's result is already known, resumes
  and finishes without a second refund.

  Before 2.1.349 the call was saved only after the tool had started, and most restarts began again
  from nothing.
- **MCP `tools/call` with a dropped connection.** The CLI does not retry it. It reports the error to
  the model.

## Results

`one_refund_per_order_id` is the tester's rule that each order may be refunded at most once. FAIL
means the tester found a run where the customer was refunded twice. The minimal tape is the
shortest list of choices that shows the problem.

| Variant | Result | Minimal tape | Why |
| --- | --- | --- | --- |
| default (key = tool_use id) | FAIL `one_refund_per_order_id` | `[0, 0, 2]`: kill after the refund's effect | The restart resumes and the model asks again under a new tool_use id. So the key is new, and the refund happens twice. The SDK offers no way to keep the old call's key. |
| `CAS_STORE=eager` | FAIL `one_refund_per_order_id` | `[0, 0, 2]` | The same: the store has the interrupted call, the model asks again with a new id. |
| `CAS_STORE=batched` | FAIL `one_refund_per_order_id` | `[0, 0, 2]` | The store is saved once per turn, at the result. So it is empty after any kill in the middle of a turn, and the restart starts over. |
| `CAS_MCP=1` | FAIL `one_refund_per_order_id` | `[0, 0, 1]`: lost ack | The refund goes through, but its reply (the ack) is lost. The CLI sends no idempotency key that the tester knows of, and it does not retry a dropped `tools/call`. The model asks again, and the refund happens twice. |
| `CAS_KEY=args` | PASS | | The key names the refund itself. So every retry is recognized as the same refund and done only once, whether it comes from the tool, the model or a restart. |

`stops_after_cancel` also fails in every variant with the in-process tool (tape `[0, 4]`): after a Ctrl-C
the tool's own retry still pays the refund. The tool runs in a worker thread, and Python waits for it.

What this means: the SDK now knows after a kill that a call was cut off, and says so. But it never runs
that call again with its old id, so no setting fixes a key taken from the tool_use id. A real model may
heed the "outcome is unknown" note, but without a tool to look the refund up it cannot check. So the
reliable fix is a key that names the business operation, here the refund of a given amount for a given
order.

## Model mistakes

The Claude Code CLI handles all four: after an empty reply (tape `[8]`, the replies are streamed) it asks the model again, and an unknown tool, a missing argument or broken JSON goes back to the model as an error. All pass.
