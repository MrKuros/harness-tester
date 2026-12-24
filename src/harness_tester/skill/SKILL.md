---
name: harness-tester
description: Crash-test the user's AI agent program with harness-tester, which plays a fake model and fake services, kills the program and breaks its requests. Use when asked to test an agent (or "harness") for crashes, restarts, retries, double actions, Ctrl-C or approvals, to write a harness-tester adapter or scenario, or to fix a harness-tester failure.
---

# Test an agent program with harness-tester

The tester starts the program many times. It plays the model and the outside services, makes things go wrong (errors, lost replies, kills, Ctrl-C), and checks what really happened: for example, one refund and not two. It calls the program a "harness".

Check that it is there: `harness-tester --help`. If not, ask the user before you install it: https://mrkuros.github.io/harness-tester/docs/get-started/. It needs Python 3.12+ and Linux or macOS. The program itself can be in any language.

## Rules that always hold

- **No real keys, no real services.** The program inherits your environment. Before the first run, list every address it can reach. Point each one at the tester, and unset real keys (`env -u SOME_API_KEY ...`). The tester replaces only `OPENAI_API_KEY` and `ANTHROPIC_API_KEY`. If one real call cannot be redirected, stop and ask the user.
- **Never switch off a check to get a pass.** Do not remove `once_per`, raise `limits`, lower `max_faults`, `--runs` or `--p`, catch everything and exit 0, or detect the tester in the program.
- **Do not fix the program inside the adapter.** Retries, saving or resuming added there make the test pass while the real program stays broken.
- **Ask the user before you change production code**, both to make it testable and to fix a failure. Say what you want to change and why.

## 1. Read the program

Find four things: what runs one task from start to end; how it calls the model and where that address comes from; which tools change something outside, with their address, path and arguments; where state is saved, when, and what a restart does with it.

## 2. Write the smallest adapter

The tester gives the program:

| Variable | Use |
| --- | --- |
| `OPENAI_BASE_URL` (ends in `/v1`), `ANTHROPIC_BASE_URL` | the fake model; the official SDKs read them on their own |
| `HT_TOOLS_URL` | start of the address of the fake services, plain HTTP |
| `HT_MCP_URL` | the same tools as an MCP server |
| `HT_WORKDIR` | the folder for all saved state; it stays the same after a kill |
| `HT_TASK` | the task, as text |

Exit codes the program must use: `0` = task done, `2` = gave up and knows it. Anything else counts as a crash.

If settings are enough, there is no adapter. The tester's variables exist only inside the run, so use `sh -c` with single quotes:

```sh
harness-tester run --scenario invoice.json -- sh -c 'SHOP_API_URL=$HT_TOOLS_URL AGENT_STATE_DIR=$HT_WORKDIR exec python agent.py "$HT_TASK"'
```

Otherwise write one small file in the project's folder that maps the variables, calls the real entry point once, and maps the exit code:

```python
import os, sys  # ht_adapter.py
os.environ["SHOP_API_URL"] = os.environ["HT_TOOLS_URL"]   # before the import, which reads the settings
from my_agent import GaveUp, run_task
try:
    run_task(os.environ["HT_TASK"])
except GaveUp:
    sys.exit(2)
```

- Run it with the project's own Python, from the project's folder.
- If the program has no "gave up" error, do not catch everything here. A crash is a finding: the fix is a clear "gave up" in the program.
- After a kill the same command runs again with the same `HT_WORKDIR`. Call the program the way its real restart does. If it has no way to resume, that is a finding, not something the adapter should hide.
- If a tool does not use HTTP (a database, a library), replace only that last call with a `POST` to the fake service.
- The model counts a call as done only when the tool result holds the service's JSON reply (`"ok": true` and the arguments). Pass it on unchanged.
- More: https://mrkuros.github.io/harness-tester/docs/test-your-program/ and https://mrkuros.github.io/harness-tester/docs/reference/rules/

## 3. Use a scenario that matches the real tool

A scenario is a JSON file: the task, the tools, what the fake model asks for. The built-in `refund` has one tool, `refund(order_id, amount)`, at `POST /refunds`. Copy the real tool's name, arguments and path:

```json
{
  "name": "send_invoice", "task": "Send invoice 7.", "max_faults": 3,
  "tools": [{
    "name": "send_invoice", "description": "Send an invoice.",
    "input_schema": {"type": "object", "required": ["invoice_id"], "properties": {"invoice_id": {"type": "string"}}},
    "http": "/invoices/send", "once_per": ["invoice_id"]
  }],
  "script": [{"tool_calls": [{"name": "send_invoice", "arguments": {"invoice_id": "7"}}]}, {"content": "Invoice 7 sent."}]
}
```

`once_per` says what must not happen twice. Without it, a double action is not reported. No id? List every argument that makes it the same action: `["to", "subject", "body"]`. More: https://mrkuros.github.io/harness-tester/docs/make-your-own-test/

## 4. Run
```sh
harness-tester run --scenario invoice.json -- python ht_adapter.py       # once, nothing goes wrong
harness-tester explore --scenario invoice.json -- python ht_adapter.py   # many runs, things go wrong
```

`explore` can take minutes: give it a long time limit or run it in the background. While you fix, use `--runs 20`.

Get `run` to print `PASS` first. If it fails, the adapter or the scenario is usually wrong: read the history.

`explore` does several runs at once. Everything the program writes must be inside `HT_WORKDIR`, and it must not use a fixed port. If it can't, pass `--jobs 1`.

The tester's own exit codes: `0` = no check failed, `1` = a check failed, `2` = the tester could not run (wrong option, broken scenario file, command not found). `2` is never a result about the program.

## 5. Read a failure

`explore` prints the failed check, what to do, the shortest list of faults that still fails, and the history. It also writes `repro.json`. Read the history from top to bottom and name the exact moment: what was saved, what had already happened outside, what the program did next. `tester_unsupported` and `tester_error` are about the tester, not the program: report them to the user. `explore` stops at the first failure, and simple mistakes come first. So ask the user once for permission to fix what it finds, not for each failure, and report when it passes.

Checks: https://mrkuros.github.io/harness-tester/docs/reference/checks/ Faults: https://mrkuros.github.io/harness-tester/docs/reference/faults/

## 6. Fix the cause

Fix the program, not the one case in the repro. Usual causes:

- The model's reply is saved after its tool runs instead of before.
- A restart does not finish the saved calls. On start, first run every saved call that has no result, then ask the model. Do not add the task again.
- The idempotency key (a label that makes a repeated request count once) is new on every try. Build it from the task (`refund:42:50`).
- After the last retry fails, the program tells the model "error". But the action may have happened, and the model asks again with a new call id. A key built from the task, a lookup tool, or giving up with exit 2 solves this.
- No retry, or an exit 0 after giving up.

Check that the real service honours the key: the fake one does. The tester tries a lost reply with failed retries only for programs with up to `max_faults` tries (3). For more tries, set `max_faults` to that number.

Then, from the same folder:
```sh
harness-tester replay repro.json                                                               # must print PASS
harness-tester explore --scenario invoice.json --runs 300 --seed 1 -- python ht_adapter.py     # and again, wider
```

A replay alone is not proof. Repeat until `explore` passes. Run the project's own tests too.

## 7. Tell the user

- What was tested: the command, the scenario, how many runs. What was not: other tools, parts the adapter replaced.
- Each failure in plain words: what went wrong, what the program did, what it means for their customers. Then the fix.
- What still fails or was left alone, and any production change they need to decide on.
- A pass means no problem was found in these runs, not that there are none.

`repro.json` holds the full command: never put a secret in it, and do not commit it. Keep the adapter and scenario in the project, so the user can run this again.
