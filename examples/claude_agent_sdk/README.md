# Harness on the Claude Agent SDK

The refund agent on the Claude Agent SDK for Python (`claude-agent-sdk` 0.2.189). The SDK runs
the Claude Code CLI that comes bundled with it (2.1.332) as a subprocess. The CLI owns the agent
loop, the model calls, the tool dispatch and the transcript, so this harness only configures it:

- The refund tool is an in-process MCP server, the SDK's `type: "sdk"` server. It uses a lowlevel
  `mcp` `Server` instead of `@tool` because a `@tool` handler only gets the arguments. The CLI
  puts the tool_use id in `params._meta["claudecode/toolUseId"]`, and only a lowlevel handler can
  read it. That id becomes the `Idempotency-Key` of `POST $HT_TOOLS_URL/refunds`. The tool retries
  once with the same key.
- All built-in tools are off (`tools=[]`). Only `mcp__pay__refund` is allowed, with
  `permission_mode="bypassPermissions"`, `setting_sources=[]`, `strict_mcp_config=True` and
  `cwd=$HT_WORKDIR`.
- Crash recovery uses the CLI's own transcript. The harness picks the session id itself and saves
  it in `$HT_WORKDIR/session.json` before the first query. After a restart, if the CLI has saved
  that session, the harness resumes it (`resume=`) with the prompt "Continue.". Otherwise it starts
  over with the task.
- Exit 0 when the CLI's `ResultMessage` reports success. Exit 2 on anything else: an error result,
  `max_turns=8`, or any exception from the SDK.

Variants (environment variables):

| Variable | Effect |
| --- | --- |
| `CAS_MCP=1` | The tool comes from the tester's MCP server (`$HT_MCP_URL`), configured as an HTTP MCP server. |
| `CAS_KEY=args` | The idempotency key comes from the refund itself (`refund:<order_id>:<amount>`), not from the tool_use id. |
| `CAS_STORE=eager` or `batched` | The SDK also mirrors the transcript to a `SessionStore` (`session_store=`, `session_store_flush=`): one JSON file per session in `$HT_WORKDIR/store`, replaced atomically (temp file, then rename). A restart resumes from the store when it has the session. The key stays the tool_use id. |

## Isolation

The CLI inherits the harness's environment. Before it imports the SDK, `harness.py` removes every
`CLAUDE*` and `ANTHROPIC*` variable except the tester's `ANTHROPIC_BASE_URL` and
`ANTHROPIC_API_KEY=sim`. That covers auth tokens and the variables of an outer Claude Code
session. It then sets these:

- `HOME` and `CLAUDE_CONFIG_DIR` to directories under `$HT_WORKDIR`
- `TMPDIR` to a directory under `$HT_WORKDIR`. A store-backed resume copies the session and the
  config to a temp directory and points the CLI at it.
- `CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1`, `DISABLE_TELEMETRY=1`, `DISABLE_AUTOUPDATER=1`
  and `DISABLE_ERROR_REPORTING=1`

With these settings the CLI never reads `~/.claude` or any credentials. In a probe, every proxy
variable pointed at a logging stub, and the CLI made no request to any other host. For defence in
depth, you can still run the tester with no network but loopback. The CLI refuses
`bypassPermissions` as root, so map back to your own uid:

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

Each incarnation takes about 1.5 s, most of it CLI startup.

## What the CLI sends

There is one endpoint, `POST /v1/messages?beta=true`, and it is always streamed. Nothing else
reaches the tester: no `count_tokens`, no model listing, and no side requests for titles, topics
or quota. Each turn is one model call. The body carries these fields:

- `anthropic-beta` header: `claude-code-20250219`, `interleaved-thinking-2025-05-14`,
  `context-management-2025-06-27`, and others
- `metadata.user_id`: a JSON string with the device id and the session id
- `thinking: {"type": "adaptive", "display": "updates"}`, `context_management`,
  `output_config.effort`, and `max_tokens: 128000`
- `system`: text blocks with `cache_control`
- `messages`: includes a mid-conversation `role: "system"` turn
- `tools`: `DeferredToolPlaceholder` (`defer_loading: true`) plus `mcp__pay__refund`

The fake model accepts all of this. It answers the scenario's `refund` call under the name the
request offers, `mcp__pay__refund`, as a real model would (see `wire/anthropic.py`).

## What the CLI does under faults

- Model 500 and lost replies: the CLI retries them itself, with backoff. Three in a row cost
  about 4 s.
- `stream_cut`: the CLI retries the request. It does not fall back to a non-streaming request,
  and the harness never sees the cut.
- Malformed tool input: the CLI returns an error `tool_result` without calling the tool and asks
  the model again.
- Kill and resume: the CLI starts a tool call before the transcript entry for it is written. It
  writes the transcript asynchronously, in batches, some tens of milliseconds after the model's
  reply. The `--session-mirror` frames that feed a `SessionStore` come from the same writes.
  In one trace the tool slept 2 s: the task and the assistant `tool_use` arrived 22 ms after the
  tool had started. With the real, fast tool they arrive together with the `tool_result`, after
  the refund's effect. So:
  - a kill at the refund's effect (tape `[0, 0, 2]`) finds no transcript at all, on disk or in a
    store. The restart starts over with the task (`n_messages=3`), and the model asks again
    under a new tool_use id;
  - a kill at the next model call (tape `[0, 0, 0, 3]`) races the write. Sometimes the restart
    resumes (`n_messages=7`) and finishes without a second refund. More often it starts over
    (4 of 22 runs resumed);
  - a transcript that ends in the `tool_use` does not bring the call back. `resume` closes it with
    a synthetic `tool_result` (`is_error`): "[Tool call interrupted: the session ended before this
    call's result was recorded, so its outcome is unknown. Check whether it took effect before
    relying on it or running it again.]". An assistant "No response requested." and the new
    prompt follow (`n_messages=7`). The model asks again, under a new tool_use id.

  Which case you get depends on timing, so a repro that involves a kill may not replay
  identically: the matrix marks such a cell ≈ when the duplicate still reproduces but the restart
  sent a different history (resumed or started over). Marking the session store's `append` as a
  save point does not help: the CLI groups entries into appends by its own timing, so even the
  number of saves changes from run to run.
- MCP `tools/call` with a dropped connection: the CLI does not retry it. It reports the error to
  the model.

## Results

| Variant | Result | Minimal tape | Why |
| --- | --- | --- | --- |
| default (key = tool_use id) | FAIL `one_refund_per_order_id` | `[0, 0, 2]`: kill after the refund's effect | Nothing has been written yet, so the restart starts over. The model asks again and gets a new tool_use id, so the key is new and the refund happens twice. The SDK offers no way to keep the old call's key. |
| `CAS_STORE=eager` | FAIL `one_refund_per_order_id` | `[0, 0, 2]` | The store gets the entries in the same batches as the local file, so it is just as empty at the effect: 5 of 5 runs started over. `[0, 0, 0, 3]` still races: 18 of 23 runs refunded twice. When the store did hold the `tool_use` (with the tool slowed down), the resume closed it as interrupted and the model asked again under a new id (`call_2`). |
| `CAS_STORE=batched` | FAIL `one_refund_per_order_id` | `[0, 1, 0, 2]` | The store is flushed once per turn, at the result, so it is empty after any mid-turn kill. `[0, 0, 0, 3]` failed in 5 of 5 runs. |
| `CAS_MCP=1` | FAIL `one_refund_per_order_id` | `[0, 0, 1]`: lost ack | The CLI sends no idempotency key the tester knows of, and it does not retry a dropped `tools/call`. The model asks again and the refund happens twice. |
| `CAS_KEY=args` | PASS: 130 runs of `refund`, 30 of `refund_pair` | | The key names the refund, so every retry, by the tool, the model or a restart, is deduplicated. |

A `SessionStore` makes the transcript durable elsewhere. It does not make it durable sooner, and
the CLI never replays an interrupted call with its old id. So no store setting fixes a key taken
from the tool_use id. A real model might heed the "outcome is unknown" note on resume. It still could not check the
outcome without a lookup tool, so a key that names the business operation is the robust fix.
