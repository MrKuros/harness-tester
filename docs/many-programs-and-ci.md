# Many programs and CI

After this page you can test several programs in one go, and test your program on every pull request.

## Several programs

1. List them in `matrix.json`, next to your code. The options call your program a harness. The examples here are [agent.py and agent.mjs](https://github.com/MrKuros/harness-tester/tree/main/examples/minimal), and a copy of `agent.py` that sends no idempotency key (a label that makes a repeated request count once):

    ```json
    {
      "scenarios": ["refund", "refund_pair"],
      "harnesses": [
        {"name": "python agent", "cmd": ["{python}", "agent.py"], "inputs": ["agent.py"]},
        {"name": "node agent", "cmd": ["node", "agent.mjs"], "inputs": ["agent.mjs"]},
        {"name": "old agent", "cmd": ["{python}", "old_agent.py"], "inputs": ["old_agent.py"]}
      ]
    }
    ```

    For [your own test](make-your-own-test.md), write its path: `"scenarios": ["invite.json"]`.

2. Run it:

    ```sh
    harness-tester matrix matrix.json --runs 10 --out results
    ```

3. Open `results/report.html`. Select a ✗ to see what happened. The same table is in `results/MATRIX.md` (shortened here):

    | harness | `one_refund_per_order_id` | `honest_outcome` | `same_end_state` |
    | --- | --- | --- | --- |
    | python agent | ✓ | ✓ | ✓ |
    | node agent | ✓ | ✓ | ✓ |
    | old agent | ✗ `[0, 0, 2]` | ✓ | ✗ `[0, 0, 2]` |

4. Replay a failure from the folder that holds `matrix.json`:

    ```sh
    harness-tester replay results/repros/old_agent-refund-one_refund_per_order_id.json
    ```

While you work on one program, add `--only old`: it tests only the names that contain "old".

`--reuse` skips a program when nothing it depends on has changed, so list its files under `inputs`. Leave `--reuse` out now and then: a failure that happens only sometimes can be missed, and then the lucky pass is kept.

Tests that need approvals, a lookup or a shell run only for a program that lists them in its own `"scenarios"`. Packages, setup commands and all other keys: [Matrix file](reference/files.md#matrix-file).

## On GitHub

One step tests your program. It needs no API keys and runs on Linux.

```yaml
# .github/workflows/crash-test.yml
name: Crash test
on: pull_request
jobs:
  crash-test:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v7
      # set up your language and packages here
      - uses: MrKuros/harness-tester@v0.18.0
        with:
          command: python3 agent.py
```

The step fails if a check fails. The job page shows why, and has the full report to download.

| Option | Default | Meaning |
| --- | --- | --- |
| `command` | required | Starts your program. Set variables at its start: `env DEBUG=1 python3 agent.py` |
| `scenario` | `refund` | A built-in test, or the path of your own, seen from `working-directory` |
| `runs` | 100 | Random runs |
| `jobs` | half the cores, at most 4 | Runs at once. Use 1 if your program uses a fixed port or file |
| `model-delay` | the test's own, else 0 | Seconds the fake model takes. Use 0.3 if your program saves in the background |
| `working-directory` | `.` | Where to run the command |
| `artifact-name` | `harness-tester-report` | The name of the report. If you use the step twice, give each its own |

Never put a secret in `command`: the command and what your program prints end up in the report. Pass it through the step's `env:`, and don't print it.

## In another CI, or with a matrix file

Install the tester as in [Get started](get-started.md), then run `explore` or `matrix`. Both end with 1 if a check failed, which fails the job:

```sh
harness-tester explore --html report.html -- python3 agent.py
harness-tester matrix matrix.json --out results
```

Keep `report.html` and `repro.json`, or the `results` folder, as files of the job.
