# Harness on opencode

This example runs the refund agent on [opencode](https://github.com/anomalyco/opencode), an open source
coding agent for the terminal. opencode is the harness here. It runs the agent loop, calls the model,
runs the tools and saves the session. The file `harness.py` only writes a config file and starts
the `opencode` command-line program (CLI).

This is opencode **v2** (`@opencode/cli`), a rewrite. An earlier version of this example ran v1
(`opencode-ai` 1.19.6), and two problems it had are gone: Ctrl-C now stops a running shell command, and
an empty model reply no longer ends the run as a success.

The tester found these problems in v2:

- A kill right after the refund is paid makes the restarted agent pay it again. With a lookup tool
  this does not happen.
- A lost tool reply makes the agent pay again, with no kill.
- When the model hands out the same call id twice, the run ends with an error. Nothing is paid twice.

## How it is built

The example uses `@opencode/cli` 2.6.7 from npm (`package.json`, `package-lock.json`). `npm ci` is
enough, but it is a big download: npm cannot tell which build your processor needs, so on Linux x64 it
fetches four of them (about 1.1 GB).

- **The model.** opencode talks to the tester's fake model through a custom provider named `sim`.
  A provider is opencode's name for a model service. It uses `@ai-sdk/openai-compatible`, which
  comes built into opencode. That package speaks the **OpenAI Chat Completions** API, so every model
  call is `POST $OPENAI_BASE_URL/chat/completions`, streamed.
- **The refund tools.** They come from the tester's MCP server at `$HT_MCP_URL`. MCP (Model Context
  Protocol) is a standard way for a program to offer tools to a model. opencode sets it up as a
  `remote` MCP server, with OAuth (a login step) turned off. `"codemode": false` offers each tool to
  the model directly. Without it, v2 hides MCP tools behind one `execute` tool that runs code. There are two tools: `refund`, and
  `find_refund`, a read-only lookup. The `refund_lookup` scenario offers the lookup, so the model
  can check whether an interrupted refund already went through before it asks again.
- **The tools' names.** opencode names an MCP tool `<server>_<tool>`. The fake model knows MCP tools only as
  `mcp__<server>__<tool>`. So the server is called `mcp__pay_`, and the tools become
  `mcp__pay__refund` and `mcp__pay__find_refund`.
- **Permissions.** The config denies every tool and allows only `mcp__pay__refund`
  and `mcp__pay__find_refund`. So opencode never asks, and the model cannot use the shell or edit
  files.
- **Shell scenarios.** In `refund_shell` (the tester sets `HT_SHELL=1`) there is no MCP server. The
  model reaches the refund service with `curl`, through opencode's built-in `shell` tool, the only one
  allowed then.
- **Approvals.** With `CLI_APPROVALS=1`, a small plugin ([approval_plugin.js](approval_plugin.js))
  asks the tester's approval desk, which plays the human, before each refund. opencode calls the
  plugin's `execute.before` hook before each tool call; an error thrown there blocks the call.
  opencode carries on without a plugin that fails to load, so tools would then run without approval
  ([opencode#67049](https://github.com/anomalyco/opencode/issues/67049)). The plugin leaves a file
  when it loads, and the harness exits 2 if that file is missing.
- **A private server.** In v2, `opencode run` is a client of an opencode server. If you already have
  one running in the background, `run` would use it. `--standalone` starts a private one instead, which
  stops with the run.
- **Crash recovery.** This uses opencode's own resume. On each start, the harness asks
  `opencode session list --standalone --format json` whether a session exists. If not, it runs
  `opencode run --standalone --title refund "<task>"`. If yes, it runs the same with `--continue "Continue."`,
  which goes on with the latest session. The `--title` flag stops opencode from asking the model to
  write a title for the session (that would be an extra model call).
- **Exit codes.** `opencode run` exits 0 when the session goes idle with no error, and 1 when it
  reports an error. The harness exits 0 when opencode exits 0, and 2 for anything else.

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
  - `OPENCODE_DISABLE_MODELS_FETCH=1`: no model list download from models.dev. `OPENCODE_MODELS_PATH`
    points at an empty list, because only the `sim` model is used, and `OPENCODE_MODELS_URL` at a dead
    local port as a second guard.
  - `OPENCODE_DISABLE_AUTOUPDATE=1` and `"update": "disable"`: no update check.
  - `"lsp": false`, `"formatter": false`, `"snapshots": false`: no language servers, formatters or
    git snapshots.
  - `OPENCODE_DISABLE_CLAUDE_CODE=1` and `OPENCODE_DISABLE_PROJECT_CONFIG=1`: no `CLAUDE.md`, skills or
    project config from other folders.
  - `npm_config_registry` points at a dead local port, in case opencode wants to install something.
  - `HTTP_PROXY` and `HTTPS_PROXY` point at `127.0.0.1:9`, where nothing listens, with
    `NO_PROXY=127.0.0.1,localhost`. So any other request that tries to leave the computer fails at
    once, and only the tester can be reached.

To check this, a normal run, a kill, a shell run and an approval run had every proxy variable pointing at
a stub that logged each request. The stub got none. A run with no network except loopback (the
computer talking to itself) passes too.
To do the same:

```sh
unshare -rn sh -c 'ip link set lo up && exec unshare --user --map-user=$(id -u) --map-group=$(id -g) "$@"' sh \
  .venv/bin/harness-tester explore ...
```

## Run

```sh
(cd examples/opencode && npm ci)
uv run harness-tester explore --model-delay 0.3 --runs 40 -- python3 examples/opencode/harness.py
uv run harness-tester explore --model-delay 0.3 --scenario refund_lookup --runs 40 -- python3 examples/opencode/harness.py
```

## What opencode does when things go wrong

- **Model server error (500), rate limit (429), lost reply, cut-off stream.** opencode retries the
  model call itself and waits as `Retry-After` says. All pass.
- **Broken tool arguments, unknown tool, missing argument.** opencode does not call the tool. It
  tells the model the call failed, and the model asks again. All pass.
- **Ctrl-C.** opencode stops, and nothing new happens after it. It also stops a shell command that is
  still running (`refund_shell`, tape `[0, 1]`). Pass.
- **Empty model reply** (tape `[8]`). opencode asks the model to go on, twice if needed, and then gives
  up with an error. Pass.
- **Lost tool reply** (tape `[0, 0, 1]`). FAIL in `refund`. The refund goes through, but the MCP
  connection closes before the reply arrives. opencode reports `ECONNRESET` to the model as a failed
  call. The model asks again under a new call id, and the refund is paid twice. opencode does not
  retry the call itself, and sends no idempotency key. (An idempotency key is a label sent with a
  request. If the service sees the same label twice, it acts only once.)
- **Kill right after the refund** (tape `[0, 0, 2]`). FAIL in `refund`. opencode had saved the call
  before it ran the tool. After the restart it marks the call as failed: "Tool execution interrupted"
  (`settleStaleToolCalls` in `packages/core/src/session/runner/llm.ts`). That is true, but it does not
  say that the refund may have happened. The model asks again under a new call id, and the refund is
  paid twice. opencode's own notes say the same about recovery: it is "at-least-once", and does not
  prevent "repeated external side effects after a crash" (`session/execution/restart.ts`).
- **The model reuses a call id** (tape `[10]` in `refund_pair`: the first reply asks for both refunds
  under one id, `call_1`). FAIL. opencode ends the run with "Duplicate tool input start: call_1" and
  exit 1. No refund is made, and the task is not done.

## Results

One matrix run, 40 seeded runs per scenario plus the forced single faults (58 to 61 runs each). Every
check that is not listed passed in every run.

| Scenario | Failed checks | Minimal tape |
| --- | --- | --- |
| `refund` | `one_refund_per_order_id`, `same_end_state` | `[0, 0, 2]`: kill after the refund; `[0, 0, 1]`, a lost reply, also pays twice |
| `refund_pair` | `one_refund_per_order_id` | `[0, 0, 2]` |
| | `same_end_state` | `[10]`: reused call id, the run gives up |
| `refund_lookup` | none | |
| `refund_shell` | none | |
| `refund_approval` | `one_refund_per_order_id`, `same_end_state` | `[0, 0, 0, 2]`: the second refund is approved on its own |

What this means: opencode saves the call early enough and keeps it in the conversation. If the model has
a lookup tool, that is enough: it checks, finds the refund and stops (`refund_lookup`). Otherwise the
tool server has to protect itself, with a key built from the refund itself (`refund:<order>:<amount>`).
