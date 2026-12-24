# Understand a failure

After this page, you can read a failure, fix it, and prove that it is fixed.

The example is [agent.py](https://github.com/MrKuros/harness-tester/blob/main/examples/minimal/agent.py) with a common bug: it saves only after a tool has run.

```python
    if messages[-1]["role"] == "tool":
        save(messages)
```

## 1. Run it with a report

```sh
harness-tester explore --html report.html -- python3 agent.py
```

```text
FAIL
  ✗ one_refund_per_order_id: effect ('refund', '42') happened 2 times
  ✗ same_end_state: the only faults were kills or a reused call id, yet the world holds 1 effect(s) beyond the task's
  what to do (one_refund_per_order_id): Save each tool call before running it, and send the same idempotency key on every try, ...
minimal tape: [0, 0, 2] (from [0, 0, 2])
replays identically: yes
...
repro written to repro.json; rerun with: harness-tester replay repro.json
```

- **✗** is a check that failed, and what happened. An "effect" is something a tool really did, here a refund. "The world" is the fake services. If `completes_without_faults` is in the list, fix it first: it often causes the others. [All checks](reference/checks.md)
- **minimal tape** is the shortest list of decisions that still fails. 0 means nothing goes wrong. Here: the model replies (0), the refund request arrives (0), and the program is killed right after the refund (2). You don't have to decode it: the `fault` lines in the history say the same in words. [All numbers](reference/faults.md)
- **replays identically: yes** means the failure is the same each time. If it says something else, see [Commands](reference/commands.md#explore).

## 2. Find the moment it goes wrong

Open `report.html` and read from the top. This picture shows the same failure:

![The program refunds order 42 with key 1 and is killed right after. It starts again, asks the model again, and refunds order 42 a second time with key 2](report.png)

Look at what happens after "Harness starts again" (the harness is your program):

1. It asks the model with 1 message. The model's first reply is gone: it was never saved.
2. So the model asks for the refund again, as a new call.
3. A new call gets a new idempotency key, the label that marks a repeated request. The service sees key 2, not key 1, and pays again.

The terminal shows the same steps under `history:`.

## 3. Fix the cause

Save the model's reply before running the tool. In `agent.py`, save after every step:

```python
    save(messages)
```

## 4. Prove it

Replay the same failure against the fixed program:

```sh
harness-tester replay repro.json
```

```text
  effect       tool="refund" args={"order_id": "42", "amount": 50} key="8c170a21..."
  fault        point="tool:refund" fault="crash_after_effect"
  crash
  start        n=1
  tool_request tool="refund" key="8c170a21..."
  dedup        tool="refund" key="8c170a21..."
...
PASS: the recorded failure no longer reproduces
```

After the restart, the program sends the same key. `dedup` means the service saw it before and did not pay again.

Then look for other failures, because `explore` stops at the first one:

```sh
harness-tester explore -- python3 agent.py
```

```text
PASS: no contract violations
```
