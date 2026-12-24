# Troubleshooting

Find what you see, and what to do about it. For a check that failed, see [Checks](reference/checks.md).

Start with one run where nothing goes wrong, and read its history (the list of what happened). Messages call your program a harness.

```sh
harness-tester run -- python3 agent.py
```

## It fails when nothing goes wrong

The check is `completes_without_faults`. Look in the history for:

| You see | Do this |
| --- | --- |
| Only `start` and `exit` | Your program never reached the fake model. If the output shows no error, it may be calling the real one: stop, and make it use `OPENAI_BASE_URL` or `ANTHROPIC_BASE_URL` |
| The model asks for the same call again and again | Pass the service's JSON reply (`"ok": true` and the arguments) to the model unchanged, as the tool result |
| `tool_not_offered` | Offer the tool under the name in the scenario |
| `not_found` | The path is wrong. Use `HT_TOOLS_URL` plus the tool's `http` path |
| `model_rejected` | Your request to the model is not valid. `reason` says why |
| `timeout` | Your program ran for more than 30 seconds. Something waits without a time limit |
| `EOFError`, or another error about input | Your program waits for someone to type. Take the task from `HT_TASK` instead |

What your program must do: [Rules](reference/rules.md).

## `tester_unsupported`

Your program used something the tester can't play. This says nothing about your program.

| The message says | Do this |
| --- | --- |
| a JSON reply format, but the scenario's last `content` is not JSON | [Make your own test](make-your-own-test.md) with a JSON object, as text, in the last `content` |
| the scenario needs a shell tool | Offer the model one of the [shell tool names](reference/rules.md#shell) |
| `previous_response_id`, `conversation` or `item_reference` | Send the whole conversation in every request |

For `tester_error`, please [report it](https://github.com/MrKuros/harness-tester/issues).

## The result changes from run to run

| You see | Do this |
| --- | --- |
| `with several runs at once, this failed, but not again when replayed on its own` | Your program may use a fixed port, or a file outside `HT_WORKDIR`. Change that, or pass `--jobs 1`. If it still happens, your program fails only sometimes |
| `replays identically: no, but it fails the same way` | The failure is real. Some steps differ from run to run |
| `replays identically: NO` | Requests sent at the same time may arrive too far apart: try `--window 0.05`. Otherwise your program itself behaves differently each time |
| It fails only when killed during a background save | The fake model replies at once, a real one takes longer. Try `--model-delay 0.3` |

## A replay does something else

| You see | Do this |
| --- | --- |
| `DIFFERENT FAILURE` | Replay from the folder where the failure was found; for `matrix`, the config's `root`. Set the same variables: the file holds the command, not your environment |
| `PASS: the recorded failure no longer reproduces` | Run `explore` again before you call it fixed: after a change, the same list can hit another moment |

## Messages

| Message | Do this |
| --- | --- |
| `give the harness command after --` | Put `--` before the command: `harness-tester explore -- python3 agent.py` |
| `No such file or directory` | The name after it is the command, or the `--scenario` file, that was not found |
| `has no "once_per"` | Add [`once_per`](reference/files.md#scenario-file) to the tool, or doing it twice is not reported |
| `skipping ...` or `nothing to run` (`matrix`) | Tests with approvals, a lookup or a shell run only for a program that lists them in its `"scenarios"` |

In a matrix table, `error` means the program could not be tested: the line below the table says why. `untested` means the runs never reached the moment that check is about: raise `runs`.

## It is slow

- Your program starts many times. Load less at the start.
- While you work, use fewer runs: `--runs 20`.
- Don't raise `--jobs` past your number of cores: a full machine makes requests late.

## macOS and Windows

Tested on Linux. On macOS, a kill can miss a program that yours started [in its own process group](reference/rules.md#kills). On Windows, use WSL.
