# Commands

| Command | What it does |
| --- | --- |
| [`explore`](#explore) | Searches for a failure and cuts it down. Start here |
| [`replay`](#replay) | Runs a saved failure again |
| [`run`](#run) | One run, where you choose what goes wrong |
| [`matrix`](#matrix) | Many programs against many tests |
| [`skill`](#skill) | Copies a guide for coding agents into your project |

Put the command that starts your program after `--`. Set variables with `env NAME=value` at its start. Not secrets: the command is saved in the results. Set those in your shell first.

## Exit codes

| Code | `explore`, `run`, `replay` | `matrix` |
| --- | --- | --- |
| 0 | passed | every check passed or was untested |
| 1 | a check failed | a check failed, or a program could not be tested |
| 2 | bad command or file, or a bug in the tester | the same |

`skill` ends with 0, or with 2 if a file is different or cannot be written.

## explore

```sh
harness-tester explore --runs 20 --html report.html -- env TOY_BUGS=no_idempotency python3 examples/toy_harness/harness.py
```

```
FAIL
  ✗ one_refund_per_order_id: effect ('refund', '42') happened 2 times
...
minimal tape: [0, 0, 2] (from [0, 0, 2])
replays identically: yes
...
repro written to repro.json; rerun with: harness-tester replay repro.json
```

It stops at the first run that fails. [How it searches](../how-it-works.md#decision-lists).

| Option | Default | Meaning |
| --- | --- | --- |
| `--scenario` | `refund` | The test: a [built-in name](files.md#built-in-tests) or the path of a [scenario file](files.md#scenario-file) |
| `--runs` | 100 | Random runs, after the fixed ones |
| `--jobs` | half your cores, at most 4 | Runs at once. Use 1 if your program uses a fixed port, or a file outside `HT_WORKDIR` |
| `--model-delay` | the test's own, else 0 | Seconds the fake model takes to reply, 0 to 10. Use 0.3 if your program saves in the background |
| `--out` | `repro.json` | Where to save the failure |
| `--html` | none | Also write the result as a web page, in one file |
| `--seed` | 0 | Another number gives other random runs |
| `--p` | 0.3 | How likely something goes wrong at each point, 0 to 1 |
| `--window` | 0.005 | Seconds to wait for [requests sent at the same time](rules.md#requests-sent-at-the-same-time), 0 to 10. Raise it if a failure does not replay on a slow machine |

"Replays identically" can also say:

- **no, but it fails the same way**: some steps differ from run to run. The failure is real.
- **NO**: the replay did not fail the same way. It depends on timing.

## replay

```sh
harness-tester replay repro.json
```

Run it from the folder where the failure was recorded. For a failure from `matrix`, that is the config's `root`.

| Last result | Exit code |
| --- | --- |
| `REPRODUCED` | 1 |
| `DIFFERENT FAILURE` | 1 |
| `PASS: the recorded failure no longer reproduces` | 0 |

Option: `--html`, as above. A [repro file](files.md#repro-file) holds a command, so read one from someone else before you run it.

## run

```sh
harness-tester run --tape 0,0,2 -- env TOY_BUGS=save_late python3 examples/toy_harness/harness.py
```

| Option | Default | Meaning |
| --- | --- | --- |
| `--tape` | nothing goes wrong | The [decision list](faults.md#decision-lists) |
| `--order` | fixed order | Which of several waiting requests goes first: 0 is the first one in the fixed order |

`--scenario`, `--model-delay`, `--window` and `--html` work as in `explore`.

## matrix

```sh
harness-tester matrix matrix.json --out results
```

Writes `MATRIX.md`, `report.html` and a repro file for each failure in `repros/`. The config: [matrix file](files.md#matrix-file).

| Option | Default | Meaning |
| --- | --- | --- |
| `--out` | `conformance-results` | The folder for the results |
| `--runs` | the config's | Random runs for each program and test |
| `--only` | all | Only programs with this text in their name |
| `--jobs` | 4 | How many programs, or tests of one program, run at once |
| `--reuse` | off | Keep the last result of a program when nothing in its [`inputs`](files.md#matrix-file) changed |
| `--shrink-budget` | 100 | Most tries to make one failure shorter |

## skill

How to use it: [Coding agents](../coding-agents.md).

| Option | Meaning |
| --- | --- |
| `--dir` | Write to this skills folder instead |
| `--force` | Replace a file that is different. Without it, such a file stops the command |
