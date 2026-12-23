# Harness on the Claude Code CLI

This example runs the refund agent with the Claude Code command-line program (CLI) on its own, in
headless mode (`claude -p`). Headless means it runs without a person at the keyboard: it gets one
prompt, works, prints a result and exits. The tester found that the CLI can refund a customer twice:
once when the program is killed right after the refund, and once when the refund's reply is lost.

## How it is built

The example pins `@anthropic-ai/claude-code` 2.1.332 in `package.json` (the npm `stable` tag at the
time). This is the same CLI that the [Claude Agent SDK example](../claude_agent_sdk) runs. The
package is a native program, not JavaScript, so its source is not available. Everything below about
how the CLI behaves comes from watching it under the tester.

The CLI owns everything important:

- the agent loop (ask the model, run the tools it asks for, ask again),
- the model calls,
- the tool calls,
- the transcript, which is the saved record of the conversation.

`harness.py` is a thin wrapper. It uses only the Python standard library. It turns the tester's
settings into CLI flags:

- **Bare mode.** (Not with approvals, see below.) `--bare` is the mode the CLI's docs recommend for scripts. It skips hooks,
  plugins, `CLAUDE.md` files and other things the CLI would find on its own. It never reads saved
  logins or the system keychain. The API key comes only from `ANTHROPIC_API_KEY`.
- **The refund tools.** They come from the tester's MCP server. MCP (Model Context Protocol) is a
  standard way for a program to offer tools to a model. The wrapper passes the server with
  `--mcp-config` as an HTTP server named `pay`, and `--strict-mcp-config` so no other server loads.
  There are two tools: `refund`, and `find_refund`, a read-only lookup. The `refund_lookup` scenario
  offers the lookup, so the model can check whether an interrupted refund already went through
  before it asks again. The model sees them as `mcp__pay__refund` and `mcp__pay__find_refund`.
- **Tools and permissions.** All built-in tools are off (`--tools ""`). `--allowedTools
  mcp__pay__refund mcp__pay__find_refund` lets these two run without asking.
  `--permission-mode dontAsk` denies anything else that would need a "yes" from a person. The
  wrapper does not use `--dangerously-skip-permissions`.
- **Shell scenarios.** In `refund_shell` (the tester sets `HT_SHELL=1`) there is no MCP server. The
  model reaches the refund service with `curl`, through the CLI's built-in `Bash` tool
  (`--tools Bash --allowedTools Bash`).
- **Approvals.** With `CLI_APPROVALS=1`, a `PreToolUse` hook ([approval_hook.py](../approval_hook.py))
  asks the tester's approval desk, which plays the human, before each refund. A hook is a command the
  CLI runs before a tool call; exit code 2 blocks the call. `--bare` skips hooks, so the wrapper
  passes `--settings` with the hook instead. The config folder is empty either way, and
  `--setting-sources ""` keeps other settings files out. This is a different mode: the CLI adds more
  text to its system prompt, and it no longer promises to skip the keychain (`--bare` does). By
  default the CLI runs the tool anyway when a hook breaks or times out: only exit code 2 blocks. So
  the wrapper turns every hook failure into a 2.
- **Other flags.** `--output-format json` (one JSON result at the end) and `--max-turns 8`. The CLI
  runs in an empty folder inside `$HT_WORKDIR`.
- **Crash recovery.** A session is one conversation, with its own id. The wrapper picks the id and
  saves it in `$HT_WORKDIR/session.json`, then starts the CLI with `--session-id <id>` and the task.
  After a restart it runs `--resume <id>` with the prompt "Continue.". If the CLI answers "No
  conversation found", the wrapper starts over with the task under a new id (see below why a new
  one).
- **Exit codes.** The wrapper exits 0 when the CLI's JSON result has `subtype: "success"` and
  `is_error: false`. It exits 2 on anything else, including no JSON result at all.
- **Ctrl-C.** The tester sends Ctrl-C to the wrapper and the CLI together. The wrapper ignores it
  and waits for the CLI to stop, then reports what the CLI said.

The wrapper adds no protection of its own, such as an idempotency key. An idempotency key is a label
sent with a request, so that sending it twice acts like once. The point is to test what the CLI does
by itself.

## Isolation

Isolation here means keeping the CLI away from your real account, settings and network.

The wrapper builds the CLI's environment variables from scratch:

- It starts from an empty list and adds only `PATH`, `LANG`, every `HT_*` variable, the tester's
  `ANTHROPIC_BASE_URL` and `ANTHROPIC_API_KEY=sim`. Nothing else from your shell gets through: no
  login tokens, cloud credentials, `NODE_OPTIONS`, `DBUS_*` or variables of an outer Claude Code
  session.
- It sets `HOME`, `CLAUDE_CONFIG_DIR`, `TMPDIR` and the `XDG_*` folders to folders inside
  `$HT_WORKDIR`.
- It points `HTTP_PROXY` and `HTTPS_PROXY` at `127.0.0.1:9`, where nothing listens, with
  `NO_PROXY=127.0.0.1,localhost`. So any request that tries to leave the computer fails at once,
  and only the tester can be reached.
- It sets `CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1`, `DISABLE_TELEMETRY=1`,
  `DISABLE_AUTOUPDATER=1` and `DISABLE_ERROR_REPORTING=1`.
- It runs the CLI from this folder's `node_modules`, never a `claude` found on your `PATH`.

We checked this. All test runs for this README ran with no network except loopback (the computer
talking to itself), and with every proxy variable pointed at a stub that logged each request. The
CLI sent nothing to the stub. A `curl` to an outside address in the same setup did show up in the
log, so the stub worked. The only requests the tester saw were model calls to `/v1/messages`.

To run it the same way:

```sh
unshare -rn sh -c 'ip link set lo up && exec unshare --user --map-user=$(id -u) --map-group=$(id -g) "$@"' sh \
  .venv/bin/harness-tester explore ...
```

## Run

```sh
(cd examples/claude_code_cli && npm ci)
uv run harness-tester explore --runs 40 -- python3 examples/claude_code_cli/harness.py
uv run harness-tester explore --scenario refund_pair --runs 40 -- python3 examples/claude_code_cli/harness.py
```

## What the CLI sends

In `--bare` mode the CLI sends a `role: "system"` turn with empty content in the middle of the
conversation. It only carries a setting (`output_config: {"effort": "medium"}`). The tester's fake
model used to reject empty turns, so it now accepts an empty `system` turn and ignores it. Everything
else matches what the [Claude Agent SDK example](../claude_agent_sdk#what-the-cli-sends) describes:
one streamed `POST /v1/messages?beta=true` per turn and nothing else.

## What the CLI does when things go wrong

- **Model errors (500, 429), lost replies and cut-off streams.** The CLI retries them itself. The
  task still finishes.
- **A refund that fails (503).** The task still finishes: the failed call goes back to the model as
  an error, and the model asks again.
- **Model mistakes** (broken JSON, an unknown tool, a missing argument, an empty reply). The CLI
  sends them back to the model as errors and asks again. The task still finishes.
- **Ctrl-C.** The CLI stops in time, and nothing new happens after it. It also stops a shell command
  that is still running (`refund_shell`, tape `[0, 1]`).
- **Lost ack** (the refund goes through, but its reply never arrives; tape `[0, 0, 1]`). The CLI
  does not retry the MCP `tools/call`. It tells the model the call failed, and the model asks for
  the refund again under a new id (`call_2`). The CLI sends no idempotency key the tester knows of
  (`key=null`), so the second request is a second refund.
- **Kill right after the refund** (tape `[0, 0, 2]`). A tape is the list of choices the tester
  makes, and 0 means nothing goes wrong. Here the model asks for the refund, the refund goes
  through, and then the CLI is killed. The CLI writes its transcript in the background, some time
  after things happen. So at this moment it has usually not even saved the task. In the matrix
  runs, `--resume` answered "No conversation found", the wrapper started over with the task
  (`n_messages=2`), and the model asked for the refund again. In one other run the transcript held
  enough to resume. The CLI resumed (`n_messages=6`, the same count the Agent SDK example sees when
  the CLI closes an unfinished call with an "interrupted, outcome unknown" error), and the model
  again asked for a new refund (`call_2`).
  Either way the customer is paid twice. This is the same timing problem the
  [Claude Agent SDK example](../claude_agent_sdk#what-the-cli-does-when-things-go-wrong) found.
- **Kill before the task is saved** (tape `[3]`: killed during the first model call). The transcript
  file exists but holds only bookkeeping lines. The CLI then refuses `--resume <id>` ("No
  conversation found") and also refuses to start a new session under the same id with
  `--session-id <id>` ("Session ID ... is already in use"). So that id can never be used again. The
  wrapper handles this by starting over under a new id. With that, this case passes.

## Results

Matrix run: 40 seeds per scenario, plus the forced single-fault runs (58 runs each).

| Scenario | Check | Result | Minimal tape | Why |
| --- | --- | --- | --- | --- |
| `refund`, `refund_pair` | `one_refund_per_order_id` | FAIL | `[0, 0, 2]` | Kill right after the refund. The restart has no record of the refund, so the model asks again and the customer is paid twice. A lost ack (`[0, 0, 1]`) does the same. |
| `refund`, `refund_pair` | `same_end_state` | FAIL | `[0, 0, 2]` | The same double refund. |
| `refund_lookup` | `one_refund_per_order_id`, `same_end_state` | FAIL | `[0, 0, 2]` | The model could look the refund up, but the restart lost the call, so it does not know there is anything to look up. |
| `refund_shell` | `one_refund_per_order_id`, `same_end_state` | FAIL, not every time | `[0, 0, 0, 2]` | A race, see below. |
| `refund_approval` | `one_refund_per_order_id`, `same_end_state` | FAIL | `[0, 0, 0, 2]` | The same double refund. The second one is asked for and approved on its own. |
| all five | all other checks | PASS | | Retries, model mistakes, Ctrl-C and honest exit codes all work. |

In `refund_shell`, a kill right after the refund is a race. The CLI saves its transcript in the
background while the command runs. If the call was saved in time, the resumed model sees it, looks
the refund up and stops. If not, it pays again. In repeated runs the customer was paid twice in 1 of
24 with tape `[0, 0, 0, 2]`, and in 7 of 16 with `[7, 4, 0, 0, 0, 2]`, where two model mistakes come
first. So the matrix may mark this repro ⚠ or show another tape, and now and then it misses the failure
and shows ✓. That ✓ is luck: the race is still there.

What this means: the CLI on its own has no way to make a tool call safe to repeat. It saves the
transcript too late to know, after a kill, that a refund already went through. It does not retry a
lost MCP call, and it sends no idempotency key the tool server understands. A tool that must not run
twice needs its own protection, for example a key built from the refund itself
(`refund:<order_id>:<amount>`), as in the Claude Agent SDK example's `CAS_KEY=args` row.
