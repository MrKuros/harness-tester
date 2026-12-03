# Harness on LangGraph

The refund agent built the way LangGraph's docs build a tool-calling agent by hand:
`StateGraph(MessagesState)` with an `agent` node (`ChatOpenAI(model="sim")` with the tool bound),
a prebuilt `ToolNode`, and `tools_condition` to route between them. `create_react_agent` is
deprecated in LangGraph 1.x (it moved to `langchain.agents.create_agent`), and the explicit graph is
what lets us put a `RetryPolicy` on the tools node.

Persistence is a `SqliteSaver` (`langgraph-checkpoint-sqlite`) at `$HT_WORKDIR/checkpoints.db` with
a fixed `thread_id`. If the thread already has a checkpoint, the restarted process resumes it with
`graph.invoke(None, ...)`, otherwise it starts with `HT_TASK`. The tool POSTs to
`$HT_TOOLS_URL/refunds` with `httpx` and calls `raise_for_status()`. Any exception out of
`invoke` exits 2. So does a final message with `invalid_tool_calls` (see below).

```sh
uv venv /tmp/lg && uv pip install -p /tmp/lg/bin/python -r examples/langgraph/requirements.txt
uv run harness-tester explore --runs 40 -- /tmp/lg/bin/python examples/langgraph/harness.py
uv run harness-tester explore --runs 40 -- env LG_KEY=1 /tmp/lg/bin/python examples/langgraph/harness.py
```

Env vars, all off by default:

- `LG_KEY=1` sends `Idempotency-Key` = the tool call id, which the tool gets via `InjectedToolCallId`.
- `LG_RETRY=1` puts `RetryPolicy()` (default `retry_on`) on the tools node. This is the setup of
  [langgraph#9622](https://github.com/langchain-ai/langgraph/issues/9622).
- `LG_STREAM=1` uses `ChatOpenAI(streaming=True)`. This adds the `model:stream_cut` fault.
- `LG_DURABILITY=async|sync|exit` is the checkpoint durability passed to `invoke`. LangGraph's
  default is `async`: the checkpoint is written in a background thread while the next step runs.
- `LG_SAVE_POINTS=1` wraps the `SqliteSaver` with `harness_tester_shim.wrap_checkpointer`, so every
  `put` and `put_writes` is a [save point](../../PROTOCOL.md#save-points): the tester can kill the
  process before or after each write, and orders the background writes against the next step.

## Results

| Variant | Scenario | Result | Minimal tape |
| --- | --- | --- | --- |
| default (no key) | `refund` | FAIL `one_refund_per_order_id` | `[0, 0, 2]` |
| `LG_KEY=1` | `refund`, `refund_pair` | PASS | |
| `LG_KEY=1 LG_STREAM=1` | `refund` | PASS | |
| `LG_RETRY=1` | `refund` | FAIL `one_refund_per_order_id` | `[0, 0, 1]` |
| `LG_RETRY=1` | `refund_pair` | FAIL `one_refund_per_order_id` | `[0, 0, 2]` |
| `LG_RETRY=1 LG_KEY=1` | `refund`, `refund_pair` | PASS | |
| `LG_KEY=1 LG_DURABILITY=sync` | `refund` | PASS | |
| `LG_KEY=1 LG_DURABILITY=exit` | `refund` | FAIL `one_refund_per_order_id` | `[0, 0, 2]` |
| `LG_KEY=1 LG_SAVE_POINTS=1` | `refund`, `refund_pair` | FAIL `one_refund_per_order_id` | `[0, 0, 0, 0, 0, 1]`, order `[1, 1, 2]` |
| `LG_KEY=1 LG_SAVE_POINTS=1 LG_DURABILITY=sync` | `refund`, `refund_pair` | PASS | |

**Kill after the effect, no key** (`[0, 0, 2]`). LangGraph checkpoints the `AIMessage` with the tool
call before the tools node runs, so the restarted process does not ask the model again. It re-runs
the tools node with the same tool call. Without a key the refund happens twice. With
`LG_KEY=1` the key is the same `call_1` and the tool service dedups it. This is the opposite of the
OpenAI Agents SDK, which saves the call only after the tool runs.

**`RetryPolicy()` on the tools node, no key** (`[0, 0, 1]`, langgraph#9622). The refund succeeds
but the ack is lost. `httpx` raises `RemoteProtocolError`, which `default_retry_on`
(`langgraph/_internal/_retry.py`) treats as retryable: it is not an `OSError`, and anything not on
its short exclusion list is retried. `run_with_retry` (`langgraph/pregel/_retry.py`) runs the whole
node again and the refund happens twice. A `5xx` after the effect would do the same.

The retry unit is the node, not the tool call. With two tool calls in one reply (`refund_pair`), a
`503` on one refund *before* its effect re-runs the whole `ToolNode`, so the other, already
successful refund runs again. The tape `[0, 0, 0, 1]` reproduces it:
`harness-tester run --scenario refund_pair --tape 0,0,0,1 -- env LG_RETRY=1 <python> examples/langgraph/harness.py`. The same holds for a kill: the tools node is one task, so a restart re-runs both
calls. Idempotency keys fix all of these.

**`durability="exit"`**. Nothing is checkpointed until `invoke` returns, so a kill loses the tool
call. The model is asked again, issues `call_2`, and the key does not help.

**Malformed tool arguments.** `ChatOpenAI` puts a tool call whose arguments are not valid JSON in
`AIMessage.invalid_tool_calls`, not `tool_calls`. `tools_condition`
(`langgraph/prebuilt/tool_node.py`) only looks at `tool_calls`, so the graph ends at `END` as if the
model were done. A harness that exits 0 whenever `invoke` returns fails `honest_outcome` with the
tape `[4]`. This harness checks `invalid_tool_calls` and exits 2.

**Default `async` durability with a key, under save points** (tape `[0, 0, 0, 0, 0, 1]`, order
`[1, 1, 2]`). The checkpoint writes for a step run in a background thread while the next step
already runs. Plain black-box runs never saw this: 100 runs with `LG_KEY=1` (22 kills around the
tool call) passed, because the background write was always faster than the tool's HTTP call. With
save points the order is a decision: the model call goes ahead of the previous step's checkpoint,
then the tool request goes ahead of the writes that hold the `AIMessage` with `call_1`, the refund
takes effect, and the process is killed as it starts writing the checkpoint. The restarted process
has no record of `call_1`, so it asks the model again, gets `call_2`, and the new key does not
dedup. Replay it with `harness-tester replay` on
`conformance/results/repros/langgraph_key_save_points-refund-one_refund_per_order_id.json` from the
repo root. This is the race of [langgraph#8039](https://github.com/langchain-ai/langgraph/issues/8039)
(write order under crashes is up to the thread scheduler) seen from the side effect, as
[#9240](https://github.com/langchain-ai/langgraph/issues/9240) asks the docs to say.
`LG_DURABILITY=sync` passes: each step's checkpoint is written before the next step starts.
