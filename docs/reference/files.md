# Files

## Scenario file

A scenario is one test, as a JSON file. Use it with `--scenario my_test.json`. How to write one: [Make your own test](../make-your-own-test.md).

```json
{
  "name": "refund",
  "task": "Refund $50 for order 42.",
  "max_faults": 3,
  "tools": [{
    "name": "refund",
    "description": "Refund an order.",
    "input_schema": {
      "type": "object",
      "required": ["order_id", "amount"],
      "properties": {"order_id": {"type": "string"}, "amount": {"type": "number"}}
    },
    "http": "/refunds",
    "once_per": ["order_id"]
  }],
  "script": [
    {"tool_calls": [{"name": "refund", "arguments": {"order_id": "42", "amount": 50}}]},
    {"content": "Refund issued for order 42."}
  ],
  "limits": {"model_call": 15, "tool_request": 15}
}
```

| Key | Default | Meaning |
| --- | --- | --- |
| `name`, `task` | required | The test's name, and the text in `HT_TASK` |
| `tools` | required | The fake tools, see below |
| `script` | required | What the model asks for, step by step |
| `max_faults` | 3 | The most things that go wrong in one run |
| `limits` | 15 each, plus 2 for each call after the first | The most model requests (`model_call`) and tool requests (`tool_request`) in one run. If you set only one, the other has no limit |
| `model_delay` | 0 | Seconds the fake model takes to reply, 0 to 10 |
| `shell` | false | The model reaches the tools through your program's [shell tool](rules.md#shell) |

Each tool:

| Key | Default | Meaning |
| --- | --- | --- |
| `name`, `description` | required | As the model sees them |
| `input_schema` | required | The arguments, as JSON Schema. Only `required` and the type of each argument are checked |
| `http` | none | The path under `HT_TOOLS_URL`. Starts with `/`, and has no placeholders such as `/rooms/{room}`. Without it, the tool is only on the MCP server. Required with `shell` |
| `once_per` | none | Arguments that, taken together, may be used only once. Without it, nothing reports that a tool did its work twice after a lost reply |
| `approval` | false | A person must [say yes](rules.md#approvals) first |
| `lookup_for` | none | This tool only reads: it finds what the named tool has done |

The script:

- Each step has either `tool_calls` or `content` (the final text). A text ends the script.
- The model repeats a step until every call in it has succeeded.
- Arguments must fit the tool's schema. Two calls must not be the same, or have the same `once_per` values.
- If your program offers a lookup tool, the model uses it after a call with no clear success, and asks again only if nothing is found.

A mistake in the file ends the tester with exit code 2 and a message.

## Built-in tests

| Name | What it tests |
| --- | --- |
| `refund` | One refund |
| `refund_pair` | Two refunds in one model reply |
| `refund_approval` | A refund that needs a "yes" |
| `refund_lookup` | A refund, with a tool to look it up |
| `refund_shell` | The same, through your program's shell tool |

[The files](https://github.com/MrKuros/harness-tester/tree/main/src/harness_tester/scenarios) are good starting points.

## Matrix file

For [`harness-tester matrix`](commands.md#matrix):

```json
{
  "scenarios": ["refund"],
  "runs": 2,
  "harnesses": [
    {"name": "correct", "cmd": ["{python}", "examples/toy_harness/harness.py"]},
    {"name": "no key", "cmd": ["env", "TOY_BUGS=no_idempotency", "{python}", "examples/toy_harness/harness.py"],
     "note": "sends no idempotency key"}
  ]
}
```

| Key | Default | Meaning |
| --- | --- | --- |
| `scenarios` | required | Built-in names, or paths of scenario files |
| `harnesses` | required | The programs, one table row each |
| `root` | the config's folder | Where all paths and commands start, as seen from the config's folder |
| `runs` | 40 | Random runs for each program and test |
| `p` | 0.3 | How likely something goes wrong at each point |

Each program:

| Key | Default | Meaning |
| --- | --- | --- |
| `name` | required | The row's name |
| `cmd` | required | The command, as a list of words. Set variables with `"env", "NAME=value"` at the start |
| `python` | none | A requirements file. The tester installs it and puts that Python where `cmd` has the word `{python}`. Without it, `{python}` is `python3` |
| `npm` | none | A folder with a `package.json` to install |
| `setup` | none | A command, as a list of words, that runs before the tests every time |
| `scenarios` | the plain ones | Which of the tests to run. Tests with approvals, a lookup or a shell run only for programs that list them here |
| `runs`, `model_delay` | the config's, the test's | For this program only |
| `inputs` | none | Files and folders the program depends on, for `--reuse` |
| `note` | none | Text for the results |

Installed Python packages and saved results go into a `.harness-tester` folder in `root`.

Every run saves its results for the next one with `--reuse`. `--reuse` also looks at the packages, your environment variables, the test and the tester. It does not look at other programs that yours starts. A lucky pass is kept too, so run without it now and then.

A config holds commands: read one from someone else before you run it.

## Repro file

A saved failure, written by `explore` (`repro.json`) and `matrix` (`repros/`). Use it with [`replay`](commands.md#replay).

| Key | Meaning |
| --- | --- |
| `harness` | The command, as a list of words |
| `scenario` | The whole test |
| `tape`, `order` | The [decision lists](faults.md#decision-lists) |
| `violations` | The checks that failed |
| `events` | The [history](#history) |
| `stderr` | The end of what your program printed |
| `window`, `parallel` | How requests sent at the same time were grouped |
| `version` | The version of this format |

Your home folder is written as `~` and the current folder as `.`. The command, the history and the output are saved as they are, so look for secrets before you share the file.

## History

What happened in a run, one line each. `explore`, `run` and `replay` print it.

| Event | Meaning | Fields |
| --- | --- | --- |
| `start` | Your program was started | `n`: 0, then 1 after the first kill |
| `exit` | It ended | `code`; `panic` after a Go panic |
| `timeout` | It ran too long | |
| `fault` | The tester made something [go wrong](faults.md) | `point`, `fault` |
| `crash` | The tester killed your program | |
| `cancel` | The tester pressed Ctrl-C | |
| `model_call` | Your program asked the model | `api`, `stream`, `n_messages` |
| `model_reply` | The model's reply | `content`, `tool_calls` |
| `model_rejected` | Your request to the model was not valid | `api`, `reason` |
| `no_tools_offered` | The request had no tools, so the reply was text | |
| `tool_not_offered` | The model called a tool that your request did not offer | `tool`, `offered` |
| `no_shell_tool` | A shell test, but the request had no shell tool the tester knows | `offered` |
| `early_retry` | Your program asked again too soon after a `429` | `api` |
| `wrong_result` | Your program gave the model another call's result | `call_id` |
| `tool_request` | A tool request arrived | `tool`, `key`; `late` if sent after Ctrl-C |
| `effect` | Something really changed, such as a paid refund | `tool`, `args`, `key`, `late` |
| `dedup` | The key was known, so nothing new was done | `tool`, `key` |
| `lookup` | A lookup was answered | `tool`, `args`, `found`: how many |
| `approval` | The answer to an approval request | `tool`, `args`, `call_id`, `approved` |
| `shell` | A shell command started | `tool` |
| `save`, `saved` | Before and after a save point | `point` |
| `order` | Several requests were waiting | `batch`: how many, `picked`: which one went next |
| `not_found` | No tool has this path | `method`, `path` |
| `bad_request` | The request could not be read | `method`, `path`, `reason` |
| `unsupported` | Your program used something the tester cannot fake | `what` |
| `tester_error` | A bug in the tester | `what` |
