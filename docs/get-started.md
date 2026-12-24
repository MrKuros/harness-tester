# Get started

After this page, you have tested a small program and seen the tester catch a bug.

You need [uv](https://docs.astral.sh/uv/getting-started/installation/) and Python 3.12 or newer. Tested on Linux; macOS should work. On Windows, use WSL.

## 1. Install

```sh
uv tool install git+https://github.com/MrKuros/harness-tester@v0.18.1
```

If your shell then can't find `harness-tester`, run `uv tool update-shell` and open a new terminal.

## 2. Get a program to test

[agent.py](https://github.com/MrKuros/harness-tester/blob/main/examples/minimal/agent.py) refunds an order when an AI model asks for it. It needs no packages.

```sh
curl -O https://raw.githubusercontent.com/MrKuros/harness-tester/main/examples/minimal/agent.py
```

## 3. Test it

```sh
harness-tester explore -- python3 agent.py
```

After about 20 seconds (shortened):

```text
runs: 120   faults injected:
  model:cancel                     13
  model:crash                      9
  ...
  tool:refund:lost_ack             11
PASS: no contract violations
```

The tester ran the program 120 times against a fake model and a fake refund service. It returned errors, lost replies, killed the program and pressed Ctrl-C. The numbers say how often.

## 4. Break it

Each refund request carries an idempotency key: a label that tells the service "this is the same request as before, don't pay again". In `agent.py`, find

```python
    return post(os.environ["HT_TOOLS_URL"] + "/refunds", arguments, {"Idempotency-Key": key})
```

and remove the key:

```python
    return post(os.environ["HT_TOOLS_URL"] + "/refunds", arguments)
```

Test it again, this time with a web page as the report:

```sh
harness-tester explore --html report.html -- python3 agent.py
```

```text
FAIL
  ✗ one_refund_per_order_id: effect ('refund', '42') happened 2 times
  ...
minimal tape: [0, 0, 2] (from [0, 0, 2])
...
repro written to repro.json; rerun with: harness-tester replay repro.json
...
report written to report.html
```

The program was killed right after the refund, started again, and paid a second time. Open `report.html` to see it step by step.

## Next

- [Test your program](test-your-program.md)
- [Understand a failure](understand-a-failure.md)
