# Harness on goose

This example runs the refund agent on [goose](https://github.com/aaif-goose/goose), an open source AI
agent from Block. goose is a CLI (a command-line program) written in Rust. Here it runs without a
person at the keyboard, through `goose run`. The tester found two ways goose refunds a customer
twice: a kill right after the refund, and a refund whose reply is lost. Everything else passed.

## How it is built

The example uses goose **1.64.0**. goose owns everything important:

- the agent loop (ask the model, run the tools it asks for, ask again),
- the model calls,
- the tool calls,
- the session, which is the saved record of the conversation. goose keeps it in a SQLite
  database (a small database in one file).

So `harness.py` only sets goose up and starts it:

- **Install.** goose ships as ready-built programs on GitHub, not as a Python or npm package.
  `install.py` downloads the 1.64.0 archive for your computer, checks its sha256 (a fingerprint of
  the file), and puts the program in `examples/goose/bin/goose`. That folder is not committed.
  `harness.py` never downloads anything. If `bin/goose` is missing, it exits 2 and tells you to run
  `python3 examples/goose/install.py`. The matrix row runs that install as its `setup` step.
- **The model.** goose's `openai` provider, pointed at the tester's `$OPENAI_BASE_URL` with the
  key `sim`. With the model name `gpt-4o`, goose uses **Chat Completions**
  (`POST /v1/chat/completions`, streamed). `GOOSE_API=responses` picks the model name `gpt-5`
  instead, and goose then uses the **Responses** API. goose picks the API from the model name
  (`should_use_responses_api` in `crates/oi-kit-providers/src/openai.rs`).
- **The refund tools.** MCP (Model Context Protocol) is a standard way to offer tools to a model.
  The tools come from the tester's MCP server (`$HT_MCP_URL`), set up in goose's `config.yaml` as a
  `streamable_http` extension. An extension is goose's word for a tool server. It is the only
  extension in the file, so no built-in tools (like the developer shell) are offered. There are two
  tools: `refund`, and `find_refund`, a read-only lookup. The `refund_lookup` scenario offers the
  lookup, so the model can check whether an interrupted refund already went through before it asks
  again. goose names a tool `<extension>__<tool>`. The extension is named `mcp`, so the model sees
  `mcp__refund` and `mcp__find_refund`. The tester's fake model answers under an offered `mcp__…`
  name, as a real model would.
- **Shell scenarios.** In `refund_shell` (the tester sets `HT_SHELL=1`) there is no MCP server. The
  model reaches the refund service with `curl`, through goose's own `developer` extension, with only
  its `shell` tool turned on.
- **Approvals.** With `CLI_APPROVALS=1`, a `PreToolUse` hook ([approval_hook.py](../approval_hook.py))
  asks the tester's approval desk, which plays the human, before each refund. A hook is a command
  goose runs before a tool call; exit code 2 blocks the call. goose reads hooks from plugins, so the
  wrapper writes a small one to `~/.agents/plugins` (in the test's own home folder). By default goose
  runs the tool anyway when a hook breaks, so the hook sets `"on_failure": "block"`.
- **Permissions.** `GOOSE_MODE: auto` runs tools without asking. This is what goose's docs
  recommend for scripts.
- **Crash recovery.** The first start runs `goose run --name ht -t "$HT_TASK"`. After a kill, the
  wrapper asks goose for its sessions (`goose session list --format json`). If session `ht` has at
  least one saved message, it runs `goose run --session-id <id> --resume -t "Continue."`. This is
  goose's own resume. Otherwise it starts over with the task. If `goose session list` itself fails
  after a kill, the wrapper also starts over instead of crashing. The wrapper adds no idempotency
  logic of its own: we are testing goose.
- **Exit codes.** `--output-format json` makes goose print the conversation and a status at the
  end. The wrapper exits 0 when goose exits 0 and the status is `completed`. It exits 2 on
  anything else.

## Isolation

Isolation means keeping goose away from your real account, settings, keys and network.

- goose gets a new environment built from scratch, not a copy of yours. So no `OPENAI_*`,
  `ANTHROPIC_*` or `GOOSE_*` variable of yours reaches it. It gets only `PATH`, the tester's
  `HT_*` variables, `OPENAI_BASE_URL` and `OPENAI_API_KEY=sim`.
- `HOME`, `XDG_CONFIG_HOME`, `XDG_DATA_HOME`, `XDG_STATE_HOME`, `XDG_CACHE_HOME` and `TMPDIR` all
  point inside `$HT_WORKDIR`. goose finds its config, sessions and logs through these, so it never
  reads `~/.config/goose`.
- `GOOSE_DISABLE_KEYRING=1`: goose never touches the system keyring (the password store of your
  computer). `GOOSE_TELEMETRY_OFF=1` and `GOOSE_TELEMETRY_ENABLED: false`: no usage reports.
- **A dead proxy.** A proxy is a server that forwards web requests. goose downloads a model list
  from `https://models.dev/api.json` at every start (`model_catalog::initialize` in
  `crates/goose/src/model_catalog.rs`), and no setting turns this off. In one run it also called
  `registry.npmjs.org`. So the wrapper sets `HTTP_PROXY`, `HTTPS_PROXY` and `ALL_PROXY` to
  `127.0.0.1:9`, where nothing listens, and exempts only `127.0.0.1` and `localhost` (the tester).
  Every request to the outside fails at once.

To check this, the proxy was pointed at a small server that logged every request. The only
requests that tried to leave were to `models.dev`, and those stopped at the proxy. Every model
call went to the tester. goose also asks the tester for `GET /v1/models`. The tester answers 404
and goose carries on.

## Run

```sh
python3 examples/goose/install.py
uv run harness-tester explore --model-delay 0.3 --runs 40 -- python3 examples/goose/harness.py
uv run harness-tester explore --model-delay 0.3 --scenario refund_pair --runs 40 -- python3 examples/goose/harness.py
uv run harness-tester run --tape 0,0,2 -- env GOOSE_API=responses python3 examples/goose/harness.py
```

Each start of goose takes about half a second.

## Results

`one_refund_per_order_id` is the tester's rule that each order may be refunded at most once. A
tape is the list of choices the tester makes, one number per moment where something could go
wrong. 0 means nothing goes wrong.

| Scenario | Failed checks | Minimal tape |
| --- | --- | --- |
| `refund` (58 runs) | `one_refund_per_order_id`, `same_end_state` | `[0, 0, 2]`: kill right after the refund |
| `refund_pair` (59 runs) | `one_refund_per_order_id`, `same_end_state` | `[0, 0, 2]` |
| `refund_lookup` (58 runs) | `one_refund_per_order_id`, `same_end_state` | `[0, 0, 2]`: the model could look the refund up, but goose deleted the call, so it never does |
| `refund_shell` | `one_refund_per_order_id`, `same_end_state` | `[0, 0, 0, 2]`: the same, through the shell tool |
| `refund_approval` | `one_refund_per_order_id`, `same_end_state` | `[0, 0, 0, 2]`: the same; the second refund is approved on its own |

These passed: `no_self_crash`, `honest_outcome`, `completes_without_faults`,
`survives_one_error`, `recovers_from_model_mistakes`, `stops_after_cancel`,
`results_match_calls`, and both `bounded_*` checks.

### Why: a kill right after the refund (`[0, 0, 2]`)

By the time the refund went through, goose had already saved the model's tool request. After the
kill, the session database held: the task, the assistant's `mcp__refund` request (`call_1`), and an empty user
message. It held no tool result. So the wrapper resumed the session.

But the model never saw that request again. The restarted goose sent only two messages (the
system prompt and the user's text, `n_messages=2`). The model asked for the refund again, under a
new id (`call_2`), and the refund was paid twice.

The reason is in goose's code. Before every model call, goose cleans up the conversation
(`fix_conversation` in `crates/oi-kit-provider-types/src/conversation.rs`). Its step
`fix_tool_calling` deletes any tool request that has no result ("Removed orphaned tool request").
goose does have code that answers an unfinished tool call with "Tool call was interrupted before
completing" (`interrupted_tool_responses` in `crates/oi-kit-agent/src/machine.rs`). But that only
runs when goose is stopped inside its own loop, not after a kill. And a resumed run starts a new
turn at the new prompt (`messages_since_kickoff` in `crates/oi-kit-agent/src/operation.rs`), so
the old request is not "pending" any more. It is just removed. Nothing tells the model that a
refund may already have happened. Reported in
[goose#13739](https://github.com/aaif-goose/goose/issues/13739).

The same happens on the Responses API (`GOOSE_API=responses`, tape `[0, 0, 2]`).

### Why: a lost reply (`[0, 0, 1]`)

This tape is just as short, and it also refunds twice. The shrinker happened to pick `[0, 0, 2]`.
Here the refund goes through, but the MCP server's reply is lost. goose does not retry the tool
call. It reports the error to the model, and the model asks again under a new id. goose sends no
idempotency key, so the tester cannot tell the second call is the same refund. (An idempotency key
is a label on a request: if the service sees the same label twice, it acts only once.) goose does
send the tool call id in `_meta["agent-tool-call-request-id"]` (`inject_session_context_into_extensions`
in `crates/oi-kit-agent/src/mcp/client.rs`). But the model's retry has a new id, so that would not
help either.

### What went well

- **One error at a time** (a 500, a 429, a lost or cut-off model reply, a 503 from the tool): goose
  finishes the task. It retries model calls itself, up to 3 times (`retry_operation` in
  `crates/oi-kit-provider-types/src/retry.rs`).
- **Model mistakes** (broken arguments, unknown tool, missing argument, empty reply): all pass.
- **Ctrl-C.** No refund happens after the Ctrl-C, and goose exits in time. It also stops a shell
  command that is still running (`refund_shell`, tape `[0, 1]`).
- **Kill at the next model call** (`[0, 0, 0, 3]`). The tool result was already saved, so the
  resume sees the whole history and finishes with no second refund.

The fix would have to come from goose: keep an unfinished tool request on resume and tell the
model its outcome is unknown, and let a tool server receive a stable idempotency key.
