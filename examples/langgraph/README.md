# Harness on LangGraph

This example builds the refund agent with LangGraph. LangGraph runs an agent as a graph: a set of
steps, called nodes, joined by arrows that say which step comes next. It saves progress in
checkpoints. The tester found several ways the customer gets refunded twice. Some happen when the
harness sends no idempotency key, some come from LangGraph's retry setting, and one happens even with
a key, under LangGraph's default way of saving in the background. It also found that broken tool arguments make
the graph stop quietly, as if the task were done.

## How it is built

The agent is built the way LangGraph's docs build a tool-calling agent by hand:

- `StateGraph(MessagesState)`: a graph whose state is the list of messages.
- An `agent` node. It calls the model, `ChatOpenAI(model="sim")`, with the refund tool attached.
- A prebuilt `ToolNode`, the node that runs the tools the model asks for.
- `tools_condition`, which routes between them. It sends the graph to the tools node when the model
  asked for a tool, and to the end otherwise.

Why not the shortcut `create_react_agent`? It is deprecated in LangGraph 1.x (it moved to
`langchain.agents.create_agent`). Also, the explicit graph is what lets us put a `RetryPolicy` (a rule
for running a node again after an error) on the tools node.

**Saving progress.** A checkpoint is a saved copy of the graph's state after a step. Here the
checkpoints go into a SQLite database file through a `SqliteSaver` (`langgraph-checkpoint-sqlite`),
at `$HT_WORKDIR/checkpoints.db`. A thread is one conversation, and it has a fixed `thread_id`. When
the process restarts and the thread already has a checkpoint, it resumes with `graph.invoke(None, ...)`.
Otherwise it starts with `HT_TASK`.

**The tool.** The tool sends `POST $HT_TOOLS_URL/refunds` with `httpx` and calls
`raise_for_status()`, which turns an error reply into an exception. Any exception out of `invoke`
makes the harness exit 2 ("I gave up, and I know the task failed"). So does a final message with
`invalid_tool_calls` (see below).

## Run

```sh
uv venv /tmp/lg && uv pip install -p /tmp/lg/bin/python -r examples/langgraph/requirements.txt
uv run harness-tester explore --runs 40 -- /tmp/lg/bin/python examples/langgraph/harness.py
uv run harness-tester explore --runs 40 -- env LG_KEY=1 /tmp/lg/bin/python examples/langgraph/harness.py
```

Environment variables, all off by default:

- `LG_KEY=1` sends an `Idempotency-Key` equal to the tool call id. An idempotency key is a label
  sent with the refund request. If the payment service sees the same label twice, it does the
  refund only once. The tool call id is the unique name the model gives each tool request. The tool
  gets it through `InjectedToolCallId`.
- `LG_RETRY=1` puts `RetryPolicy()`, with the default `retry_on` rule for which errors to retry, on
  the tools node. This is the setup of
  [langgraph#9622](https://github.com/langchain-ai/langgraph/issues/9622).
- `LG_STREAM=1` uses `ChatOpenAI(streaming=True)`. Streaming means the model's reply arrives in
  small pieces. This adds the `model:stream_cut` fault, where the stream stops halfway.
- `LG_DURABILITY=async|sync|exit` is the checkpoint durability passed to `invoke`. Durability says
  when checkpoints get written. LangGraph's default is `async`: the checkpoint is written in a
  background thread while the next step already runs.
- `LG_APPROVALS=1` makes the tool ask for approval with `interrupt()`. The harness takes each question
  to the tester's [approval desk](../../docs/reference/rules.md#approvals) and resumes the graph with the answer,
  `Command(resume=...)`. Use it with `--scenario refund_approval`.
- `LG_SAVE_POINTS=1` wraps the `SqliteSaver` with `harness_tester_shim.wrap_checkpointer`. Then every
  `put` and `put_writes` is a [save point](../../docs/reference/rules.md#save-points). A save point is a pair of
  messages the harness sends right before and right after a save. With them, the tester can kill
  the process before or after each write. It also decides the order of the background writes
  compared with the next step.

## Results

A tape is the list of choices the tester makes, one number per moment where something could go
wrong. 0 means nothing goes wrong. For a model call, 1 = server error, 2 = lost reply, 3 = kill the
program, 4 = broken tool arguments. For a tool request, before it takes effect, 1 = "service
unavailable" (`503`) and 2 = kill. After it took effect, 1 = the reply is lost and 2 = kill. For a
save point, 1 = kill. So `[0, 0, 2]` means: the model answers, the refund goes through, then the
program is killed. When several requests arrive at once, the tester also picks the order it handles
them in, from a second list of numbers (the order, 0 = the default order).

`one_refund_per_order_id` is the rule that each order may be refunded at most once. FAIL means the
tester found a run that refunded the customer twice. The minimal tape is the shortest tape that shows
the problem. The `refund` scenario asks for one refund. `refund_pair` asks for two refunds in one
model reply.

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

### Kill after the refund, no key (`[0, 0, 2]`)

The customer is refunded twice. LangGraph saves the model's reply, the `AIMessage` with the tool
call, in a checkpoint before the tools node runs. So the restarted process does not ask the model
again. It runs the tools node again with the same tool call. Without a key, the refund happens a
second time. With `LG_KEY=1` the key is the same `call_1`, and the tool service ignores the repeat.
The OpenAI Agents SDK does the opposite: it saves the call only after the tool runs.

### `RetryPolicy()` on the tools node, no key (`[0, 0, 1]`, langgraph#9622)

The customer is refunded twice, with no crash at all. The refund succeeds, but its reply (the ack)
is lost. `httpx` raises `RemoteProtocolError`. `default_retry_on` (`langgraph/_internal/_retry.py`)
treats that error as worth retrying. It is not an `OSError`, and anything not on that function's
short list of errors to skip is retried. `run_with_retry` (`langgraph/pregel/_retry.py`) runs the whole
node again, and the refund happens twice. A `5xx` server error after the refund took effect would do
the same.

The retry unit is the whole node, not one tool call. Take two tool calls in one model reply
(`refund_pair`). If one refund gets a `503` *before* it takes effect, the whole `ToolNode` runs
again. So the other refund, which already succeeded, runs a second time. The tape `[0, 0, 0, 1]`
reproduces it:
`harness-tester run --scenario refund_pair --tape 0,0,0,1 -- env LG_RETRY=1 <python> examples/langgraph/harness.py`.
A kill works the same way: the tools node is one task, so a restart runs both calls again.
Idempotency keys fix all of these.

### `durability="exit"`

The customer is refunded twice, even with a key. With this setting nothing is saved until `invoke`
returns, so a kill loses the tool call. After the restart the model is asked again and issues
`call_2`. That is a new key, so it does not help.

### Broken tool arguments

The harness could report success when the refund never happened. `ChatOpenAI` puts a tool call whose
arguments are not valid JSON in `AIMessage.invalid_tool_calls`, not in `tool_calls`.
`tools_condition` (`langgraph/prebuilt/tool_node.py`) only looks at `tool_calls`. So the graph goes
to `END`, as if the model were done. A harness that exits 0 whenever `invoke` returns then fails
`honest_outcome` (the rule that a harness may only report success when the work really happened),
with the tape `[4]`. This harness checks `invalid_tool_calls` and exits 2.

### Default `async` durability with a key, under save points (tape `[0, 0, 0, 0, 0, 1]`, order `[1, 1, 2]`)

The customer is refunded twice, even with a key. With `async` durability, the checkpoint writes for
one step run in a background thread while the next step is already running.

Plain runs without save points never showed this. 100 runs with `LG_KEY=1` passed, and 22 of them
had kills around the tool call. The background write always finished before the tool's HTTP call.

With save points, the order of those writes becomes a choice the tester makes. In the failing run:

1. The model call goes ahead of the previous step's checkpoint.
2. The tool request goes ahead of the writes that hold the `AIMessage` with `call_1`.
3. The refund takes effect.
4. The process is killed as it starts writing the checkpoint.

The restarted process has no record of `call_1`. So it asks the model again and gets `call_2`. The
new key does not match the old one, so the payment service does the refund again.

Side by side: with `sync` the save of `call_1` always finishes before the tool runs. With `async` it
runs in the background and can lose the race.

```mermaid
sequenceDiagram
  participant G as LangGraph
  participant DB as Checkpoint database
  participant S as Refund service
  Note over G: The model asked for refund call_1
  G-)DB: Save "call_1" (in the background)
  G->>S: Refund order 42, key call_1
  Note over S: Refund 1 paid
  Note over G,DB: Killed before the save finished
  Note over G: Restarted. No record of call_1
  G->>S: (model asks again) Refund order 42, key call_2
  Note over S: Refund 2 paid
```

Replay it with `harness-tester replay` on
`conformance/results/repros/langgraph_key_save_points-refund-one_refund_per_order_id.json`, from the
repo root. [#9240](https://github.com/langchain-ai/langgraph/issues/9240) asks the docs to say that durability
modes don't make side effects exactly-once. A related issue,
[#8039](https://github.com/langchain-ai/langgraph/issues/8039), reports that even with `sync` the order
of a step's writes and the next checkpoint is not enforced; the tester has not seen that one.
`LG_DURABILITY=sync` passes: each step's checkpoint is written before the next step starts.

### Model mistakes

- **Empty reply** (tape `[7]`): `tools_condition` sends a reply with no tool calls to `END`, so an empty answer ends the graph like a real one. The harness prints it and exits 0 with no refund (`honest_outcome`).
- **Unknown tool** (`[5]`) and **missing argument** (`[6]`): `ToolNode` returns an error message to the model, which asks again. Both pass.
