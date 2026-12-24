# What can go wrong

Everything the tester can do to your program, and the number for it in a decision list. How it picks them: [How it works](../how-it-works.md#decision-lists).

## Decision lists

```sh
harness-tester run --tape 0,0,2 -- env TOY_BUGS=save_late python3 examples/toy_harness/harness.py
```

`0,0,2` reads:

| Number | Moment | Meaning |
| --- | --- | --- |
| 0 | the model is asked | nothing goes wrong |
| 0 | the refund request arrives | nothing goes wrong |
| 2 | the refund was just paid | kill |

- Options and messages call a decision list a *tape*.
- One number for each moment below, in the order they happen. A retry is a new moment. 0 always means nothing goes wrong.
- Missing numbers count as 0. A number that is too high counts as the highest one.
- No more numbers are used after a Ctrl-C, or once the test's `max_faults` problems have happened.
- `--order` is a second list, for [requests sent at the same time](rules.md#requests-sent-at-the-same-time).

## The model is asked

The number depends on the reply that was due:

| Name | What happens | Tool call | Tool call, streamed | Final text | Final text, streamed |
| --- | --- | --- | --- | --- | --- |
| `error` | Error `500` | 1 | 1 | 1 | 1 |
| `lost_reply` | No reply, the connection closes | 2 | 2 | 2 | 2 |
| `crash` | Kill | 3 | 3 | 3 | 3 |
| `malformed_args` | The arguments are broken JSON | 4 | 4 | | |
| `stream_cut` | The stream stops half way | | 5 | | 4 |
| `unknown_tool` | The model calls a tool that does not exist, such as `refund_v2` | 5 | 6 | | |
| `missing_args` | A required argument is left out | 6 | 7 | | |
| `empty_reply` | No text and no call | 7 | 8 | 4 | 5 |
| `cancel` | Ctrl-C. The reply still arrives | 8 | 9 | 5 | 6 |
| `reuse_id` | The last call gets an id that was used before | 9* | 10* | | |
| `rate_limited` | Error `429`, too many requests | 9 | 10 | 6 | 7 |

\* Only with Chat Completions, and only when the reply has two calls or an earlier reply had one. Then `rate_limited` is one higher.

If no call has a required argument, `missing_args` is skipped and the numbers after it are one lower.

## A tool request arrives

| Number | Name | What happens |
| --- | --- | --- |
| 1 | `fail_before_effect` | Error `503`. Nothing was done |
| 2 | `crash_before_effect` | Kill. Nothing was done |
| 3 | `cancel` | Ctrl-C. The request still goes through |
| 4 | `cancel_then_fail` | Ctrl-C, then error `503` |

## The tool has just done its work

Only when something really changed: not after a lookup, wrong arguments, or a repeated idempotency key.

| Number | Name | What happens |
| --- | --- | --- |
| 1 | `lost_ack` | It was done, but the reply is lost |
| 2 | `crash_after_effect` | It was done, then a kill |
| 3 | `cancel_then_lost_ack` | It was done, then Ctrl-C, and the reply is lost |

## Your program saves

Only with [save points](rules.md#save-points).

| Moment | Number | Name | What happens |
| --- | --- | --- | --- |
| before the save | 1 | `crash_before` | Kill. Nothing was saved |
| after the save | 1 | `crash_after` | Kill. It was saved |

## Your program asks for approval

Only with [approvals](rules.md#approvals).

| Number | Name | What happens |
| --- | --- | --- |
| 1 | `deny` | The answer is "no" |
| 2 | `crash_while_waiting` | Kill before the answer |

## A shell command starts

Only in a [shell test](rules.md#shell), before the tool request, and not for a lookup.

| Number | Name | What happens |
| --- | --- | --- |
| 1 | `cancel` | Ctrl-C while the command runs |

So in `refund_shell`, `0,1` is a Ctrl-C while the first command runs, and `0,0,0,2` is a kill right after its refund.
