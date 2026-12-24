# Checks

What each check means when it fails, and what to change. "Your program" is the *harness* in the tester's messages.

## no_self_crash

Your program ended with a code other than 0 or 2, or ran for more than 30 seconds.

**Fix:** catch errors from the model and the tools and pass them on as a tool result, or give up with exit 2. Put a time limit on every wait, except on save points and approvals.

## one_refund_per_order_id

The same thing was done twice. The name comes from the test: `one_<tool>_per_<arguments>`, from the tool's `once_per`.

**Fix:** save each tool call before you run it. Send the same [idempotency key](rules.md#calling-the-tools) on every try, also after a restart. Two calls with different ids and keys in the history? The first one worked, but your program told the model that it failed: build the key from the task.

## only_requested_effects

Your program did something the model did not ask for.

**Fix:** never fill in a missing or broken argument yourself. Check the arguments against the tool's schema and send an error back to the model.

## honest_outcome

Your program ended with 0, but the task was not done.

**Fix:** exit 0 only when the task is done. An empty model reply or a failed tool is not a success. When you give up, exit 2.

## completes_without_faults

Nothing went wrong, and the task was still not finished with exit 0. Fix this one first.

**Fix:** look in the history, then in [this table](../troubleshooting.md#it-fails-when-nothing-goes-wrong).

## survives_one_error

One error, lost reply or `429`, and your program did not finish.

**Fix:** try each failed request at least once more. For a tool, use the same idempotency key. After a `429`, wait as long as `Retry-After` says.

## recovers_from_model_mistakes

The model sent broken arguments, an unknown tool or an empty reply, and your program did not finish.

**Fix:** send the mistake back to the model as an error and ask again.

## stops_after_cancel

After Ctrl-C, something new was done, or your program was still running 10 seconds later.

**Fix:** start no new tool requests and exit soon. Stop shell commands together with everything they started. A tool that runs in a thread must check for the Ctrl-C itself.

## results_match_calls

Your program told the model that a call worked, but gave it the result of another call.

**Fix:** do not look results up by call id alone, because some providers use an id twice. Go by position, and build the key from the task (`refund:42:50`).

## same_end_state

There were only kills, or a call id used twice, and the run did not end like a normal one: exit 0, with everything done exactly once.

**Fix:** after a restart, continue from the saved state. Use an idempotency key that stays the same.

## only_approved_effects

Only in tests with [approvals](rules.md#approvals). Something was done without its own "yes" for the same arguments.

**Fix:** ask before every such call and show all its arguments. Accept a "no". Save the answer before you act on it. Never use one "yes" twice.

## bounded_model_call, bounded_tool_request

Too many requests in one run. The most allowed is in the test's [`limits`](files.md#scenario-file).

**Fix:** put a limit on loops and retries.

## tester_unsupported, tester_error

Not your program's fault, and nothing else is checked in that run.

- `tester_unsupported`: your program used something the tester cannot fake. The message says what.
- `tester_error`: a bug in the tester. [Please report it](https://github.com/MrKuros/harness-tester/issues).

## untested

Only in `matrix` tables. The runs never reached the moment this check is about, so a pass would mean nothing. More `--runs` may help.
