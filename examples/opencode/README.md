# Harness on opencode

This example runs the refund agent on [opencode](https://github.com/sst/opencode), an open source
coding agent for the terminal. opencode is the harness here. It runs the agent loop, calls the model,
runs the tools and saves the session. The file `harness.py` only writes a config file and starts
the `opencode` command-line program (CLI).

The tester found five problems:

- A kill right after the refund is paid makes the restarted agent pay it again.
- A lost tool reply makes the agent pay again, with no kill.
- When the model hands out the same call id twice, one of the two calls drops out of the history,
  and that refund is paid again.
- An empty model reply ends the run with exit 0, as if the refund were done.
- Ctrl-C stops opencode but not the shell command it is running. The refund still goes out.

## How it is built

The example uses `opencode-ai` 1.19.6 from npm (`package.json`, `package-lock.json`). The npm
package has no download step of its own. The program itself comes in a separate package for each
platform (`opencode-linux-x64` and so on), and npm picks the right one. So `npm ci` is enough.

- **The model.** opencode talks to the tester's fake model through a custom provider named `sim`.
  A provider is opencode's name for a model service. It uses `@ai-sdk/openai-compatible`, which
  comes built into opencode. That package speaks the **OpenAI Chat Completions** API, so every model
  call is `POST $OPENAI_BASE_URL/chat/completions`, streamed.
- **The refund tools.** They come from the tester's MCP server at `$HT_MCP_URL`. MCP (Model Context
  Protocol) is a standard way for a program to offer tools to a model. opencode sets it up as a
  `remote` MCP server, with OAuth (a login step) turned off. There are two tools: `refund`, and
  `find_refund`, a read-only lookup. The `refund_lookup` scenario offers the lookup, so the model
  can check whether an interrupted refund already went through before it asks again.
- **The tools' names.** opencode names an MCP tool `<server>_<tool>` (`toolName` in
  `packages/opencode/src/mcp/catalog.ts`). The fake model knows MCP tools only as
  `mcp__<server>__<tool>`. So the server is called `mcp__pay_`, and the tools become
  `mcp__pay__refund` and `mcp__pay__find_refund`.
- **Permissions.** The config denies every tool (`"*": "deny"`) and allows only `mcp__pay__refund`
  and `mcp__pay__find_refund`. So opencode never asks, and the model cannot use the shell or edit
  files.
- **Shell scenarios.** In `refund_shell` (the tester sets `HT_SHELL=1`) there is no MCP server. The
  model reaches the refund service with `curl`, through opencode's built-in `bash` tool, the only one
  allowed then.
- **Approvals.** With `CLI_APPROVALS=1`, a small plugin ([approval_plugin.js](approval_plugin.js))
  asks the tester's approval desk, which plays the human, before each refund. opencode calls the
  plugin's `tool.execute.before` before each tool call; an error thrown there blocks the call. When
  a plugin is present, opencode first waits for npm to install `@opencode-ai/plugin`. There is no
  network here, so it would wait over a minute, longer than the tester allows. The harness writes a lock file that lists the package, so
  opencode skips the install. opencode also carries on without a plugin that fails to load, so tools
  would then run without approval. The plugin leaves a file when it loads, and the harness exits 2
  if that file is missing.
- **Crash recovery.** This uses opencode's own resume. On each start, the harness asks
  `opencode session list --format json` whether a session exists. If not, it runs
  `opencode run --title refund "<task>"`. If yes, it runs `opencode run --continue "Continue."`,
  which goes on with the latest session. The `--title` flag stops opencode from asking the model to
  write a title for the session (that would be an extra model call).
- **Exit codes.** `opencode run` exits 0 when the session goes idle with no error, and 1 when it
  reports an error. The harness exits 0 when opencode exits 0, and 2 for anything else.

Two things in `opencode run` matter for a script:

- It takes its project folder from `$PWD`, not from the folder it really runs in (`run.ts`,
  `root = Filesystem.resolve(process.env.PWD ?? process.cwd())`). A program that starts another
  program usually leaves `$PWD` alone. So the harness sets `PWD=$HT_WORKDIR`. Without it, the
  session belongs to the folder the tester was started from, and `session list` in the work folder
  finds nothing.
- It puts quote marks around any word of the message that has a space in it (`run.ts`, line 290).
  The task is one word with spaces, so the model sees `"Refund $50 for order 42."` with the quotes.

## Isolation

Isolation means keeping opencode away from your real account, settings and network.

- `HOME`, `XDG_CONFIG_HOME`, `XDG_DATA_HOME`, `XDG_CACHE_HOME`, `XDG_STATE_HOME` and `TMPDIR` all
  point into `$HT_WORKDIR`. So opencode never reads `~/.config/opencode` or `~/.local/share/opencode`,
  where your real config and logins live. The config file goes to
  `$HT_WORKDIR/config/opencode/opencode.json`.
- The environment is built from scratch. opencode gets only `PATH`, `LANG`, every `HT_*` variable,
  the tester's `OPENAI_BASE_URL` and `OPENAI_API_KEY=sim`, plus the settings below. Nothing else
  from your shell gets through: no login tokens, cloud credentials, `NODE_OPTIONS` or `DBUS_*`.
  `enabled_providers: ["sim"]` also turns off every built-in provider, so no real one can switch on.
- No other network traffic:
  - `OPENCODE_DISABLE_MODELS_FETCH=1`: no model list download from models.dev
    (`packages/core/src/models-dev.ts`). `OPENCODE_MODELS_PATH` points at an empty list, because converting the
    built-in one on every start costs 2 to 3 s of CPU, and only the `sim` model is used. `OPENCODE_MODELS_URL`
    points at a dead local port as a second guard.
  - `OPENCODE_DISABLE_AUTOUPDATE=1` and `"autoupdate": false`: no update check.
  - `"share": "disabled"`: no share links.
  - `OPENCODE_PURE=1` and `OPENCODE_DISABLE_DEFAULT_PLUGINS=1`: no plugins.
  - `OPENCODE_DISABLE_LSP_DOWNLOAD=1`, `"lsp": false`, `"formatter": false`, `"snapshot": false`:
    no language servers, formatters or git snapshots.
  - `OPENCODE_DISABLE_CLAUDE_CODE=1`, `OPENCODE_DISABLE_EXTERNAL_SKILLS=1`,
    `OPENCODE_DISABLE_PROJECT_CONFIG=1`: no `CLAUDE.md`, skills or project config from other folders.
  - `npm_config_registry` points at a dead local port. On every start, opencode tries to install
    `@opencode-ai/plugin` from npm into each config folder, in the background (`config.ts`). With
    this setting the attempt fails at once and nothing leaves the computer.
  - `HTTP_PROXY` and `HTTPS_PROXY` point at `127.0.0.1:9`, where nothing listens, with
    `NO_PROXY=127.0.0.1,localhost`. So any other request that tries to leave the computer fails at
    once, and only the tester can be reached.

To check this, the tests ran with no network except loopback (the computer talking to itself), and
with every proxy variable pointing at a stub that logged each request. The stub got no requests.
The tester's history shows only model calls to the fake model and tool calls to the fake MCP server.
To do the same:

```sh
unshare -rn sh -c 'ip link set lo up && exec unshare --user --map-user=$(id -u) --map-group=$(id -g) "$@"' sh \
  .venv/bin/harness-tester explore ...
```

## Run

```sh
(cd examples/opencode && npm ci)
uv run harness-tester explore --runs 40 -- python3 examples/opencode/harness.py
uv run harness-tester explore --scenario refund_pair --runs 40 -- python3 examples/opencode/harness.py
```

A run with nothing going wrong takes about 3 s. A restart also runs `session list`, which starts opencode once more.

## What opencode does when things go wrong

- **Model server error (500), rate limit (429), lost reply, cut-off stream.** opencode retries the
  model call itself and waits as `Retry-After` says. All pass.
- **Broken tool arguments, unknown tool, missing argument.** opencode does not call the tool. It
  tells the model the call failed, and the model asks again. All pass.
- **Ctrl-C.** `opencode run` has no Ctrl-C handler of its own, so it stops at once. With the MCP
  tool nothing new happens after it. Pass.
- **Ctrl-C while a shell command runs** (`refund_shell`, tape `[0, 1]`). FAIL. opencode exits, but the
  command keeps running, and the refund is paid after the Ctrl-C. opencode starts each command in a
  process group of its own (`detached: true` in `packages/opencode/src/tool/shell.ts`), so the
  terminal's Ctrl-C does not reach it. opencode would have to stop the group itself, and it does that
  only when a tool call is aborted or times out, not when `opencode run` is stopped.
- **Empty model reply** (tape `[8]`). FAIL. The model answers with no text and no tool call. opencode
  treats that as the final answer: the session goes idle with no error and the run exits 0. No
  refund was made. The loop in `packages/opencode/src/session/prompt.ts` (around line 1112) stops as
  soon as the last assistant message is finished and has no tool calls. It does not check that the
  message says anything.
- **Lost tool reply** (tape `[0, 0, 1]`). FAIL. The refund goes through, but the MCP connection
  closes before the reply arrives. opencode reports `ECONNRESET` to the model as a failed call. The
  model asks again under a new call id, and the refund is paid twice. opencode's MCP tool
  (`convertTool` in `packages/opencode/src/mcp/catalog.ts`) calls `client.callTool` once, with no
  retry and no idempotency key in `_meta`. (An idempotency key is a label sent with a request. If the
  service sees the same label twice, it acts only once.) There is no setting to add one.
- **Kill right after the refund** (tape `[0, 0, 2]`). FAIL. opencode does save the call before it
  runs it: `packages/opencode/src/session/processor.ts` marks the tool part `running` in the
  database (the `tool-call` case, around line 344) before the tool starts. So after the restart,
  `--continue` finds the session with the call in it. But it never checks what happened to that call.
  When it builds the next model request, `toModelMessages` in
  `packages/opencode/src/session/message-v2.ts` turns every `pending` or `running` call into an
  error: "[Tool execution was interrupted]". The model asks again under a new call id, and the
  refund is paid twice.
- **The model reuses a call id** (tape `[10]` in `refund_pair`, the first reply asks for both
  refunds under one id `call_1`). FAIL. Both refunds run. But opencode keeps its tool parts in a
  map keyed by call id (`ctx.toolcalls`, `ensureToolCall` in `processor.ts`). The second call with
  the same id finds the first call's part and reuses it. The next request holds one tool call and
  one result instead of two. The model asks for the missing refund, and it is paid twice. Which
  refund drops out depends on timing, so the matrix may mark this ≈.

## Results

One matrix run, 40 seeded runs per scenario plus the forced single faults (58 runs of `refund`
and `refund_lookup`, 59 of `refund_pair`). ✓ means it passed in every run.

| Check | `refund` | `refund_pair` | `refund_lookup` | `refund_shell` |
| --- | --- | --- | --- | --- |
| `no_self_crash` | ✓ | ✓ | ✓ | ✓ |
| `one_refund_per_order_id` | ✗ `[0, 0, 2]` kill after the refund; also `[0, 0, 1]` lost reply | ✗ `[10]` reused call id | ✓ | ✓ |
| `honest_outcome` | ✗ `[8]` empty reply | ✗ `[8]` | ✗ `[8]` | ✗ `[8]` |
| `completes_without_faults` | ✓ | ✓ | ✓ | ✓ |
| `survives_one_error` | ✓ | ✓ | ✓ | ✓ |
| `recovers_from_model_mistakes` | ✗ `[8]` empty reply | ✗ `[8]` | ✗ `[8]` | ✗ `[8]` |
| `stops_after_cancel` | ✓ | ✓ | ✓ | ✗ `[0, 1]` the command lives on |
| `results_match_calls` | ✓ | ✓ | ✓ | ✓ |
| `same_end_state` | ✗ `[0, 0, 2]` | ✗ `[10]` | ✓ | ✓ |
| `bounded_model_call`, `bounded_tool_request` | ✓ | ✓ | ✓ | ✓ |

`refund_approval` gives the same results as `refund` (tape `[0, 0, 0, 2]` for the double refund). A
"no" is always respected.

What this means: opencode's session store is written early enough. The call is on disk before the
tool runs. But a resume does not use that. It tells the model the call was interrupted, and nothing
stops the model from asking again. If the model has a lookup tool, that message is enough: it checks,
finds the refund and stops (`refund_lookup`). Otherwise, with an MCP tool, the harness has no way to
add an idempotency key, so the fix has to come from opencode (send a key in `_meta`, for example the
call id plus the arguments) or from the tool server (a key built from the refund itself,
`refund:<order>:<amount>`).
