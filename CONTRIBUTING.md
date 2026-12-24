# Contributing

Bug reports, findings and pull requests are welcome. Keep changes small and
focused: one fix or one feature per pull request.

## Set up

You need [uv](https://docs.astral.sh/uv/) and, for the JavaScript parts,
Node 22 or newer.

```sh
uv sync
```

The JavaScript examples have their own dependencies. Install them only for the
ones you touch:

```sh
npm ci --prefix examples/mcp_harness
npm ci --prefix examples/anthropic_sdk
```

## Test

```sh
uv run pytest
```

Tests that need an SDK or `node_modules` that is not installed are skipped.
The real framework tests are opt-in, because the first run installs each
framework (cached under `.harness-tester/venvs` and the examples'
`node_modules`):

```sh
HT_FRAMEWORK_TESTS=1 uv run pytest tests/test_frameworks.py
```

## Lint

```sh
uvx ruff check --select F,E9 src tests examples --exclude node_modules
```

## Docs

The website is built from `docs/` and [mkdocs.yml](mkdocs.yml) with
[Zensical](https://zensical.org). See your changes while you write:

```sh
uv run --group docs zensical serve
```

CI fails on a broken link. Check it yourself with
`uv run --group docs zensical build --strict`. New pages go into `nav` in
`mkdocs.yml`.

Write short, in everyday words. Show the example first, then the rule. Run
every command you show.

## Rules

- **Every bug fix comes with a test that fails without the fix.** Run the test
  on the old code once to see it fail.
- Findings should replay. When a check fails, `harness-tester replay` on the
  repro file should give the same failure.
- The tester itself uses only the Python standard library. Example harnesses
  can use anything, with pinned versions (`requirements.txt` or
  `package-lock.json`).

## Add an example harness

1. Make a folder under `examples/` with the harness, a `README.md` and pinned
   dependencies.
2. Read the [rules for your program](docs/reference/rules.md): the harness reads its model URL, tool URL
   and task from env vars, saves state in `$HT_WORKDIR`, and exits 0 when done
   or 2 when it gives up.
3. Check it passes (or fails for a reason you can explain):
   `uv run harness-tester explore --runs 100 -- <your command>`.
4. Add a row to [conformance/matrix.json](conformance/matrix.json). If it needs
   a real framework, add a test to `tests/test_frameworks.py` that pins the
   tape of each finding.

## Add a scenario

A scenario is a JSON file: task, tools, scripted model and limits. See
[Scenario file](docs/reference/files.md#scenario-file). Try it with `--scenario path/to/file.json`.
To ship it as a built-in, put it in `src/harness_tester/scenarios/` and add a
test that a correct harness passes it.

## Add a check

Checks (contracts) are plain functions in
[src/harness_tester/contracts.py](src/harness_tester/contracts.py). Each takes
the event list of one run and returns a list of violations. Add it to the list
built in `scenario.py`, and add good and bad histories for it in
`tests/test_contracts.py`. A check that never fires on a broken harness proves
nothing, so also show a harness (or a bug switch in the toy harness) that it
catches.

## Report a framework finding

If the tester finds a bug in a framework, open a "Framework finding" issue.
Include the framework and its version, the harness command, and the repro JSON
file the tester wrote. Check first that `harness-tester replay repro.json`
gives the same failure. A repro records the command, not your environment, so
also say what env vars the harness needs.
