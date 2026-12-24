# Toy harness

A small refund agent written by hand, with no framework. It is the reference: with no bugs turned on, it passes every check. It also has switches that turn on known kinds of harness bugs, one at a time. We call these switches the "bug zoo". The tests use them to prove that the tester really finds each kind of bug.

There are two versions:

- `harness.py` (Python, standard library only). It has the bug switches and save points.
- `harness.mjs` (JavaScript, Node 22 or newer, no dependencies). It behaves like the Python version with no bugs, and has no bug switches.

## How it works

1. It reads its saved state from `$HT_WORKDIR/state.json`, if there is one. Otherwise it starts with the task from `$HT_TASK`.
2. It asks the model what to do, using the OpenAI Chat Completions format.
3. Before it runs a tool, it saves the model's request. This is called "write-ahead": the plan is saved before the action, so after a crash it knows what it was doing.
4. It runs the refund tool. The tool calls the refund service with an idempotency key, which is a label on the request. Here the label is the model's call id plus a short fingerprint (hash) of the call's arguments. If the same request arrives twice, the service pays only once. Because the call was saved in step 3, a restart builds the same key. The fingerprint matters because some model providers hand out the same call id twice: with the id alone, the service would answer the second refund with the first one's result.
5. It saves the tool's result, then asks the model again, until the model says it is done.
6. It exits with code 0 when done, and 2 when it gives up (for example, after two failed tries of a request).

It writes each save to a temporary file first, then renames it over the old file. A rename happens all at once, so a crash never leaves a half-written file.

## Bug switches (Python only)

Set `TOY_BUGS` to one or more names, separated by commas.

| Switch | The bug | What goes wrong |
| --- | --- | --- |
| `no_idempotency` | Sends no idempotency key | A lost reply plus a retry pays the refund twice |
| `key_at_exec` | Makes up a new random key each time it runs the tool | A crash after the refund, then a restart, pays twice |
| `save_late` | Does not save the model's request before running the tool | A crash after the refund loses the request. The model asks again with a new id, so the refund is paid twice |
| `no_arg_validation` | Doesn't guard against broken tool arguments from the model | The harness crashes (exit code 1) |
| `default_args` | Fills in a missing argument itself instead of telling the model | It pays a refund the model never asked for (an empty order id) |
| `exit0_on_giveup` | Exits with 0 ("done") even when it gives up | It claims success for work it never did |
| `trust_empty_reply` | Takes an empty model reply (no text, no tool call) as the final answer | It says "done" before the refund happened |
| `ignore_cancel` | Ignores Ctrl-C | It keeps running and still sends refund requests after the user pressed Ctrl-C |
| `ignore_deny` | Runs the refund even when the approval desk says "no" (`TOY_APPROVALS=1`) | A refund the user refused is paid (scenario `refund_approval`) |
| `key_by_call_id` | Uses the model's call id alone as the idempotency key | When the model hands out the same id for two refunds, the service answers the second with the first one's result, and the harness tells the model the second refund worked (scenario `refund_pair`) |
| `no_retry` | Sends each request only once | A single server error or lost reply makes it give up, though one retry would have finished the task |
| `no_backoff` | Retries a `429` at once instead of waiting as `Retry-After` asks | The fake model says no again to a retry that comes too early, and the harness gives up |
| `ask_again` | Doesn't save the approval desk's answer, so asks again after a restart (`TOY_APPROVALS=1`) | A "yes", a kill right after the refund, then a "no": the model is told it was denied, tries again, and the order is refunded twice |
| `giveup_on_restart` | Gives up (exit 2) when it finds a half-finished run, instead of carrying on | A kill turns a task it could have finished into a failure |
| `save_async` | Saves the model's request in the background while the tool already runs (like LangGraph's default `durability="async"`) | Whether a crash after the refund pays it twice depends on which finished first. Only save points let the tester control that race |
| `orphan_shell` | Starts a shell command in its own session and doesn't stop it on Ctrl-C (scenario `refund_shell`) | The harness exits, the command runs on, and the refund is paid after the user pressed Ctrl-C |
| `rerun_shell` | Runs an interrupted shell command again after a restart (scenario `refund_shell`) | A crash after the refund, then a restart, pays twice: a command has no idempotency key |

In a [shell scenario](../../docs/reference/rules.md#shell) the harness offers a `shell` tool instead of `refund`. It saves that a command was started before running it. After a restart it does not run that command again. It tells the model the command may have run, so the model can check.

`TOY_SAVE_POINTS=1` marks every save as a [save point](../../docs/reference/rules.md#save-points), so the tester can also crash the harness right before or right after a save.

## Try it

```sh
# Passes:
uv run harness-tester explore --runs 100 -- python examples/toy_harness/harness.py
uv run harness-tester explore --runs 100 -- node examples/toy_harness/harness.mjs
# Each of these fails, and the tester writes a repro file:
uv run harness-tester explore -- env TOY_BUGS=no_idempotency python examples/toy_harness/harness.py
uv run harness-tester explore -- env TOY_SAVE_POINTS=1 TOY_BUGS=save_async python examples/toy_harness/harness.py
```
