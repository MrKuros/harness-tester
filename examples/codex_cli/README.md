# Harness on the OpenAI Codex CLI

This example runs the refund agent on the OpenAI Codex CLI in its scripted mode, `codex exec`.
Codex does all of the real work. The tester found two problems:

- A kill right after a refund goes through makes the restarted Codex refund the customer a second
  time. A lost reply from the refund tool does the same.
- An empty reply from the model ends the run as a success, with no refund made.

## How it is built

The example pins `@openai/codex` 0.180.0 in `package.json`. Codex is open source and written in
Rust ([github.com/openai/codex](https://github.com/openai/codex), tag `rust-v0.180.0`). A CLI is a
command-line program. Codex owns everything important:

- the agent loop (ask the model, run the tools it asks for, ask again),
- the model calls,
- the tool calls,
- the transcript. Codex calls it a "rollout": a file under `$CODEX_HOME/sessions` that records the
  conversation as it goes.

`harness.py` (Python, standard library only) just writes Codex's config file and picks the command:

- **The program.** The harness runs the native program from the pinned npm package
  (`node_modules/@openai/codex-<platform>/vendor/<target>/bin/codex`), not `node_modules/.bin/codex`.
  So the `node` on your `PATH` does not matter. If `npm ci` was not run, the harness says so and
  exits 2.
- **The model.** Codex talks to the tester's fake OpenAI API through a custom model provider
  (`[model_providers.tester]`, `base_url = $OPENAI_BASE_URL`, `env_key = "OPENAI_API_KEY"`).
  Codex only speaks the OpenAI Responses API. It removed `wire_api = "chat"`
  (`model-provider-info/src/lib.rs`). Every request is streamed: the reply comes back in small
  pieces as it is written.
- **The refund tools.** They come from the tester's MCP server (`[mcp_servers.pay]`,
  `url = $HT_MCP_URL`). MCP (Model Context Protocol) is a standard way for a program to offer tools
  to a model. Only `refund` and `find_refund` are turned on (`enabled_tools`). `find_refund` is a
  read-only lookup. The `refund_lookup` scenario offers it, so the model can check whether an
  interrupted refund already went through before it asks again.
- **Permissions.** Codex asks for approval before risky actions. A script cannot answer, so the
  config picks the narrowest setting that still works: only these two tools run without asking
  (`approval_mode = "approve"` under `[mcp_servers.pay.tools.refund]` and
  `[mcp_servers.pay.tools.find_refund]`). Every other approval request is turned down
  (`approval_policy = "never"`). Shell commands may only read files
  (`sandbox_mode = "read-only"`), and web search is off.
- **Shell scenarios.** In `refund_shell` (the tester sets `HT_SHELL=1`) there is no MCP server. The
  model reaches the refund service with `curl`, through Codex's own `exec_command` tool. Codex's
  sandbox blocks all network access from commands, 127.0.0.1 included, so the harness turns it off
  there (`sandbox_mode = "danger-full-access"`). The fake model asks for nothing but `curl` to the
  tester.
- **Approvals.** With `CLI_APPROVALS=1`, a `PreToolUse` hook ([approval_hook.py](../approval_hook.py))
  asks the tester's approval desk, which plays the human, before each refund. A hook is a command
  Codex runs before a tool call; exit code 2 blocks the call. By default Codex runs the tool anyway
  when a hook breaks, so the config sets `onFailure = "block"`. Codex also wants a person to trust a
  new hook once, which a script cannot do, so the harness passes `--dangerously-bypass-hook-trust`.
- **Crash recovery.** The first start runs `codex exec "$HT_TASK"`. After a kill, if Codex has
  saved a rollout, the harness runs `codex exec resume --last "Continue."`. This is Codex's own way
  to continue the latest session. If there is no rollout yet, it starts over with the task.
- **Exit codes.** `codex exec` exits 0 when the turn completes, and 1 when the turn fails or is
  stopped (`finish_turn` in `exec/src/lib.rs`). The harness turns 0 into 0 and anything else into 2.
- **Ctrl-C.** The harness ignores Ctrl-C itself and waits for Codex, which handles it.

The harness adds no idempotency key and no retry logic. We are testing Codex's own behaviour.

## Isolation

Isolation means keeping Codex away from your real account, settings and network.

- Codex starts with a fresh environment. From the outside it gets only `PATH`, `LANG`, the tester's
  `HT_*` variables and its dummy `OPENAI_API_KEY=sim`. Every other variable is dropped. The harness
  adds `NO_COLOR` and the proxy and folder variables below.
- The proxy variables point at a proxy that does not exist (`127.0.0.1:9`), with 127.0.0.1 itself
  exempt. So any request that leaves your computer fails at once.
- `HOME`, `CODEX_HOME`, `TMPDIR` and all `XDG_*` folders point inside `$HT_WORKDIR`. So Codex never
  reads `~/.codex` or your login.
- Login and MCP credentials may only be stored in files there, never in the system keyring
  (`cli_auth_credentials_store = "file"`, `mcp_oauth_credentials_store = "file"`).
- Analytics, feedback, update checks and OTEL export are off. OTEL is a standard for sending usage
  data.
- Plugins are off (`features.plugins = false`). Otherwise Codex downloads a plugin list from
  github.com at startup (`core-plugins/src/startup_sync.rs`).

We checked this with Codex's own debug log (`RUST_LOG=debug`). With these settings, every
connection Codex opened went to the tester on 127.0.0.1. For an extra layer of safety, run the
tester with no network except loopback (the computer talking to itself):

```sh
unshare -rn sh -c 'ip link set lo up && exec "$@"' sh .venv/bin/harness-tester explore ...
```

## Run

```sh
(cd examples/codex_cli && npm ci)
uv run harness-tester explore --model-delay 0.3 --runs 40 -- python3 examples/codex_cli/harness.py
uv run harness-tester explore --model-delay 0.3 --runs 40 --scenario refund_pair -- python3 examples/codex_cli/harness.py
```

One start of Codex takes about 0.5 s.

## What Codex sends

- `POST /v1/responses` with `stream: true`, `store: false`, `parallel_tool_calls: true`,
  `include: ["reasoning.encrypted_content"]` and `client_metadata` (session and turn ids). The full
  history goes in every request.
- The tools include Codex's own (`exec_command`, `view_image`, ...) and the MCP tools. MCP tools are
  grouped in a Responses `namespace` tool: `{"type": "namespace", "name": "mcp__pay", "tools":
  [{"type": "function", "name": "refund", ...}]}`. The model calls it as `name: "refund"`,
  `namespace: "mcp__pay"`.
- Codex shows the tool result to the model with a header in front:
  `Wall time: 0.0472 seconds\nOutput:\n{"ok": true, ...}` (`McpToolOutput::response_payload` in
  `core/src/tools/context.rs`).
- MCP `tools/call` carries `_meta.callId`, the model's call id
  (`build_mcp_tool_call_request_meta` in `core/src/mcp_tool_call.rs`). There is no idempotency
  key.

To make this work, two small changes went into the tester. The fake model now answers a tool
offered inside a `namespace` tool with that `namespace`, as the real API does. And the scripted
model reads the JSON after a short text header, as a real model would.

## What Codex does when things go wrong

- **Model server error (500), lost reply, cut-off stream, rate limit (429).** Codex retries the
  request itself and finishes.
- **Broken tool arguments, unknown tool, missing argument.** Codex tells the model what went wrong.
  The model asks again and the task finishes.
- **Empty model reply** (tape `[8]`). Codex treats it like a final answer. The turn completes and
  `codex exec` exits 0, but no refund was made. Codex asks the model again only after a tool call
  (`needs_follow_up` is set only for tool calls in `handle_output_item_done`,
  `core/src/stream_events_utils.rs`).
- **The refund service fails (503).** Codex does not retry the tool call. It reports the error to
  the model, which asks again. Nothing was paid the first time, so this is fine.
- **Lost ack** (tape `[0, 0, 1]`). The refund goes through, but its reply (the ack) never comes
  back. Codex does not retry the call (`McpConnectionManager::call_tool` in
  `codex-mcp/src/connection_manager.rs` makes one request). It tells the model "tool call error".
  The model asks again under a new call id (`call_2`). With no idempotency key, the service pays a
  second time.
- **Kill right after the refund** (tape `[0, 0, 2]`). Codex had already written the model's
  `function_call` (`call_1`) to the rollout. But the result was never saved. On resume, Codex fills
  the gap with a made-up result that just says `"aborted"`
  (`ensure_call_outputs_present` in `core/src/context_manager/normalize.rs`). That is not true: the
  refund went through. Then comes "Continue.". The model reads "aborted", asks for the refund again
  under a new call id, and the customer is paid twice.
- **Ctrl-C.** Codex stops at once and exits 1. The harness turns this into 2. Nothing new happens
  after the Ctrl-C. Codex also stops a shell command that is still running (`refund_shell`, tape
  `[0, 1]`).

## Results

The matrix row is "Codex CLI" in `conformance/matrix.json`. These results come from 40 random runs
per scenario, plus the forced runs (one run with no faults and one for each fault it could hit).
A tape is the list of choices the tester makes, one number for each moment where something could go
wrong. 0 means nothing goes wrong.

| Check | `refund` | `refund_pair` | `refund_lookup` | Why |
| --- | --- | --- | --- | --- |
| `one_refund_per_order_id` | FAIL `[0, 0, 2]` | FAIL `[0, 0, 2]` | pass | After a kill or a lost ack, the model asks again under a new call id, and no key ties the two calls together. With a lookup tool, the model checks first and stops. |
| `same_end_state` | FAIL `[0, 0, 2]` | FAIL `[0, 0, 2]` | pass | The same double refund, after a kill only. |
| `honest_outcome` | FAIL `[8]` | FAIL `[8]` | FAIL `[8]` | An empty reply ends the turn as a success. |
| `recovers_from_model_mistakes` | FAIL `[8]` | FAIL `[8]` | FAIL `[8]` | The same empty reply. |
| all other checks | pass | pass | pass | |

`refund_shell` gives the same results as `refund_lookup`, and `refund_approval` the same as `refund`
(tape `[0, 0, 0, 2]` for the double refund). A "no" is always respected.

What this means: Codex saves the tool call before it runs it, which is better than saving it late.
But it never runs an interrupted call again with the same id, and it does not send a key the
service can use. So a refund that went through looks "aborted" after a restart, and the model
pays again. A careful model with a lookup tool does better: Codex kept the call, so the model knows
to check, finds the refund and stops (`refund_lookup`). Without such a tool, the reliable fix is a key that names the business operation, for example `refund:<order>:<amount>`.
That has to come from the MCP server, since Codex has no setting for it.
