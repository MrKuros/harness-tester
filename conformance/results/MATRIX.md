# Conformance matrix

40 seeded runs per cell. ✓ pass, ✗ fail (minimal tape, linked repro; ≈ = the repro fails the same way but the history around it differs, because the harness itself is nondeterministic; ⚠ = the repro did not fail the same way when replayed), untested = the runs never reached the states the contract is about (for at-most-once: both a lost ack and a kill after a real effect of that tool). Replay repros from `..` relative to the config.

### Scenario `refund`

| harness | `no_self_crash` | `one_refund_per_order_id` | `honest_outcome` | `completes_without_faults` | `bounded_model_call` | `bounded_tool_request` |
|---|---|---|---|---|---|---|
| toy reference | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| toy reference + save points | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| LangGraph | ✓ | ✗ [`[0, 0, 2]`](repros/langgraph-refund-one_refund_per_order_id.json) | ✓ | ✓ | ✓ | ✓ |
| LangGraph + key | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| LangGraph + key + save points | ✓ | ✗ [`[0, 0, 0, 0, 0, 1] order [1, 1, 2]`](repros/langgraph_key_save_points-refund-one_refund_per_order_id.json) | ✓ | ✓ | ✓ | ✓ |
| LangGraph + key + save points, durability=sync | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| LangGraph + RetryPolicy | ✓ | ✗ [`[0, 0, 1]`](repros/langgraph_retrypolicy-refund-one_refund_per_order_id.json) | ✓ | ✓ | ✓ | ✓ |
| LangGraph + RetryPolicy + key | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| LangGraph + key, durability=exit | ✓ | ✗ [`[0, 0, 2]`](repros/langgraph_key_durability_exit-refund-one_refund_per_order_id.json) | ✓ | ✓ | ✓ | ✓ |
| OpenAI Agents (Py) | ✓ | ✗ [`[0, 0, 2]`](repros/openai_agents_py-refund-one_refund_per_order_id.json) | ✓ | ✓ | ✓ | ✓ |
| OpenAI Agents (Py), default tool errors | ✓ | ✗ [`[0, 0, 1]`](repros/openai_agents_py_default_tool_errors-refund-one_refund_per_order_id.json) | ✓ | ✓ | ✓ | ✓ |
| OpenAI Agents (JS) | ✓ | ✗ [`[0, 0, 2]`](repros/openai_agents_js-refund-one_refund_per_order_id.json) | ✓ | ✓ | ✓ | ✓ |
| OpenAI Agents (JS), default tool errors | ✓ | ✗ [`[0, 0, 2]`](repros/openai_agents_js_default_tool_errors-refund-one_refund_per_order_id.json) | ✓ | ✓ | ✓ | ✓ |
| Vercel AI SDK | ✓ | ✗ [`[0, 0, 2]`](repros/vercel_ai_sdk-refund-one_refund_per_order_id.json) | ✓ | ✓ | ✓ | ✓ |
| Vercel AI SDK + saved messages | ✓ | ✗ [`[0, 0, 2]`](repros/vercel_ai_sdk_saved_messages-refund-one_refund_per_order_id.json) | ✓ | ✓ | ✓ | ✓ |
| Claude Agent SDK | ✓ | ✗ [`[0, 0, 2]`](repros/claude_agent_sdk-refund-one_refund_per_order_id.json) ≈ | ✓ | ✓ | ✓ | ✓ |
| Claude Agent SDK + eager session store | ✓ | ✗ [`[0, 0, 2]`](repros/claude_agent_sdk_eager_session_store-refund-one_refund_per_order_id.json) ≈ | ✓ | ✓ | ✓ | ✓ |
| Claude Agent SDK + business key | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |

- **toy reference**: 41 runs, 9 without faults, 7 post-effect faults. Hand-written reference: write-ahead log, same idempotency key on every retry.
- **toy reference + save points**: 41 runs, 2 without faults, 9 post-effect faults. Every state save is a save point: crashes before and after each save.
- **LangGraph**: 41 runs, 9 without faults, 6 post-effect faults. StateGraph + ToolNode + SqliteSaver, no idempotency key.
  - `one_refund_per_order_id`: effect ('refund', '42') happened 2 times (tape `[0, 0, 2]` from `[2, 0, 0, 2, 0, 0, 1]`)
- **LangGraph + key**: 41 runs, 9 without faults, 6 post-effect faults. Idempotency-Key = tool call id. Without save points the tester cannot see the background checkpoint writes; see the row below.
- **LangGraph + key + save points**: 41 runs, 2 without faults, 5 post-effect faults. Every checkpointer write is a save point; durability=async (the default).
  - `one_refund_per_order_id`: effect ('refund', '42') happened 2 times (tape `[0, 0, 0, 0, 0, 1] order [1, 1, 2]` from `[0, 0, 0, 0, 0, 0, 1, 0, 0, 2, 0, 0, 0, 0, 0, 1] order [1, 1, 2, 0, 0, 2, 1]`)
- **LangGraph + key + save points, durability=sync**: 41 runs, 4 without faults, 3 post-effect faults. Each checkpoint is written before the next step starts.
- **LangGraph + RetryPolicy**: 41 runs, 9 without faults, 7 post-effect faults. RetryPolicy() on the tools node, as in langgraph#9622.
  - `one_refund_per_order_id`: effect ('refund', '42') happened 2 times (tape `[0, 0, 1]` from `[0, 0, 1]`)
- **LangGraph + RetryPolicy + key**: 41 runs, 9 without faults, 7 post-effect faults
- **LangGraph + key, durability=exit**: 41 runs, 9 without faults, 9 post-effect faults. Checkpoints only when invoke returns.
  - `one_refund_per_order_id`: effect ('refund', '42') happened 2 times (tape `[0, 0, 2]` from `[0, 0, 0, 3]`)
- **OpenAI Agents (Py)**: 41 runs, 9 without faults, 9 post-effect faults. Runner + SQLiteSession, key = tool call id, tool retries internally.
  - `one_refund_per_order_id`: effect ('refund', '42') happened 2 times (tape `[0, 0, 2]` from `[4, 0, 2, 0, 0, 2]`)
- **OpenAI Agents (Py), default tool errors**: 41 runs, 9 without faults, 12 post-effect faults. Tool raises; the SDK's default failure_error_function reports it to the model (openai-agents#5573).
  - `one_refund_per_order_id`: effect ('refund', '42') happened 2 times (tape `[0, 0, 1]` from `[0, 0, 1]`)
- **OpenAI Agents (JS)**: 41 runs, 9 without faults, 11 post-effect faults. run() + file-backed Session, key = tool call id.
  - `one_refund_per_order_id`: effect ('refund', '42') happened 2 times (tape `[0, 0, 2]` from `[0, 0, 0, 3]`)
- **OpenAI Agents (JS), default tool errors**: 41 runs, 9 without faults, 14 post-effect faults
  - `one_refund_per_order_id`: effect ('refund', '42') happened 2 times (tape `[0, 0, 2]` from `[0, 0, 0, 3]`)
- **Vercel AI SDK**: 41 runs, 9 without faults, 11 post-effect faults. ToolLoopAgent, no persistence, key = toolCallId.
  - `one_refund_per_order_id`: effect ('refund', '42') happened 2 times (tape `[0, 0, 2]` from `[0, 0, 0, 3]`)
- **Vercel AI SDK + saved messages**: 41 runs, 9 without faults, 9 post-effect faults. Messages saved in onStepEnd (the documented pattern) and resumed.
  - `one_refund_per_order_id`: effect ('refund', '42') happened 2 times (tape `[0, 0, 2]` from `[4, 0, 2, 0, 0, 2]`)
- **Claude Agent SDK**: 41 runs, 9 without faults, 10 post-effect faults. query() with resume, in-process MCP tool, key = tool_use id.
  - `one_refund_per_order_id`: effect ('refund', '42') happened 2 times (tape `[0, 0, 2]` from `[4, 0, 2, 0, 0, 2]`; the failure replays but the history around it differs)
- **Claude Agent SDK + eager session store**: 41 runs, 9 without faults, 9 post-effect faults. session_store (file-backed) with session_store_flush=eager, key = tool_use id.
  - `one_refund_per_order_id`: effect ('refund', '42') happened 2 times (tape `[0, 0, 2]` from `[4, 0, 2, 0, 0, 2]`; the failure replays but the history around it differs)
- **Claude Agent SDK + business key**: 41 runs, 9 without faults, 8 post-effect faults. Key = refund:<order>:<amount>, stable across model re-asks and restarts.

### Scenario `refund_pair`

| harness | `no_self_crash` | `one_refund_per_order_id` | `honest_outcome` | `completes_without_faults` | `bounded_model_call` | `bounded_tool_request` |
|---|---|---|---|---|---|---|
| toy reference | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| toy reference + save points | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| LangGraph | ✓ | ✗ [`[0, 0, 2]`](repros/langgraph-refund_pair-one_refund_per_order_id.json) | ✓ | ✓ | ✓ | ✓ |
| LangGraph + key | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| LangGraph + key + save points | ✓ | ✗ [`[0, 0, 0, 0, 0, 1] order [1, 1, 2]`](repros/langgraph_key_save_points-refund_pair-one_refund_per_order_id.json) | ✓ | ✓ | ✓ | ✓ |
| LangGraph + key + save points, durability=sync | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| LangGraph + RetryPolicy | ✓ | ✗ [`[0, 1]`](repros/langgraph_retrypolicy-refund_pair-one_refund_per_order_id.json) | ✓ | ✓ | ✓ | ✓ |
| LangGraph + RetryPolicy + key | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| LangGraph + key, durability=exit | ✓ | ✗ [`[0, 0, 2]`](repros/langgraph_key_durability_exit-refund_pair-one_refund_per_order_id.json) | ✓ | ✓ | ✓ | ✓ |
| OpenAI Agents (Py) | ✓ | ✗ [`[0, 0, 2]`](repros/openai_agents_py-refund_pair-one_refund_per_order_id.json) | ✓ | ✓ | ✓ | ✓ |
| OpenAI Agents (Py), default tool errors | ✓ | ✗ [`[0, 0, 1]`](repros/openai_agents_py_default_tool_errors-refund_pair-one_refund_per_order_id.json) | ✓ | ✓ | ✓ | ✓ |
| OpenAI Agents (JS) | ✓ | ✗ [`[0, 0, 2]`](repros/openai_agents_js-refund_pair-one_refund_per_order_id.json) | ✓ | ✓ | ✓ | ✓ |
| OpenAI Agents (JS), default tool errors | ✓ | ✗ [`[0, 0, 1]`](repros/openai_agents_js_default_tool_errors-refund_pair-one_refund_per_order_id.json) | ✓ | ✓ | ✓ | ✓ |
| Vercel AI SDK | ✓ | ✗ [`[0, 0, 2]`](repros/vercel_ai_sdk-refund_pair-one_refund_per_order_id.json) | ✓ | ✓ | ✓ | ✓ |
| Vercel AI SDK + saved messages | ✓ | ✗ [`[0, 0, 2]`](repros/vercel_ai_sdk_saved_messages-refund_pair-one_refund_per_order_id.json) | ✓ | ✓ | ✓ | ✓ |
| Claude Agent SDK | ✓ | ✗ [`[0, 0, 2]`](repros/claude_agent_sdk-refund_pair-one_refund_per_order_id.json) ≈ | ✓ | ✓ | ✓ | ✓ |
| Claude Agent SDK + eager session store | ✓ | ✗ [`[0, 0, 2]`](repros/claude_agent_sdk_eager_session_store-refund_pair-one_refund_per_order_id.json) | ✓ | ✓ | ✓ | ✓ |
| Claude Agent SDK + business key | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |

- **toy reference**: 41 runs, 15 without faults, 13 post-effect faults. Hand-written reference: write-ahead log, same idempotency key on every retry.
- **toy reference + save points**: 41 runs, 1 without faults, 10 post-effect faults. Every state save is a save point: crashes before and after each save.
- **LangGraph**: 41 runs, 15 without faults, 9 post-effect faults. StateGraph + ToolNode + SqliteSaver, no idempotency key.
  - `one_refund_per_order_id`: effect ('refund', '43') happened 2 times (tape `[0, 0, 2]` from `[0, 0, 0, 0, 2, 0, 0, 0, 2] order [0, 1, 1]`)
- **LangGraph + key**: 41 runs, 15 without faults, 9 post-effect faults. Idempotency-Key = tool call id. Without save points the tester cannot see the background checkpoint writes; see the row below.
- **LangGraph + key + save points**: 41 runs, 2 without faults, 7 post-effect faults. Every checkpointer write is a save point; durability=async (the default).
  - `one_refund_per_order_id`: effect ('refund', '43') happened 2 times (tape `[0, 0, 0, 0, 0, 1] order [1, 1, 2]` from `[0, 0, 0, 0, 0, 0, 1, 0, 0, 2, 0, 0, 0, 0, 0, 1] order [1, 1, 2, 0, 0, 3, 0, 0, 0, 2]`)
- **LangGraph + key + save points, durability=sync**: 41 runs, 4 without faults, 6 post-effect faults. Each checkpoint is written before the next step starts.
- **LangGraph + RetryPolicy**: 41 runs, 15 without faults, 13 post-effect faults. RetryPolicy() on the tools node, as in langgraph#9622.
  - `one_refund_per_order_id`: effect ('refund', '42') happened 2 times (tape `[0, 1]` from `[0, 0, 1, 0, 0, 0, 0, 0, 0, 3] order [1, 1]`)
- **LangGraph + RetryPolicy + key**: 41 runs, 15 without faults, 12 post-effect faults
- **LangGraph + key, durability=exit**: 41 runs, 15 without faults, 11 post-effect faults. Checkpoints only when invoke returns.
  - `one_refund_per_order_id`: effect ('refund', '43') happened 2 times (tape `[0, 0, 2]` from `[0, 0, 0, 0, 2, 0, 0, 0, 2, 0, 0, 0, 0, 0, 3] order [0, 1, 1]`)
- **OpenAI Agents (Py)**: 41 runs, 15 without faults, 15 post-effect faults. Runner + SQLiteSession, key = tool call id, tool retries internally.
  - `one_refund_per_order_id`: effect ('refund', '43') happened 2 times (tape `[0, 0, 2]` from `[0, 0, 0, 0, 2, 0, 0, 0, 2, 0, 0, 0, 0, 0, 3] order [0, 1, 1]`)
- **OpenAI Agents (Py), default tool errors**: 41 runs, 15 without faults, 14 post-effect faults. Tool raises; the SDK's default failure_error_function reports it to the model (openai-agents#5573).
  - `one_refund_per_order_id`: effect ('refund', '43') happened 2 times (tape `[0, 0, 1]` from `[0, 0, 1, 0, 0, 0, 0, 0, 1] order [1]`)
- **OpenAI Agents (JS)**: 41 runs, 15 without faults, 16 post-effect faults. run() + file-backed Session, key = tool call id.
  - `one_refund_per_order_id`: effect ('refund', '43') happened 2 times (tape `[0, 0, 2]` from `[0, 0, 0, 0, 2, 0, 0, 0, 2, 0, 0, 0, 0, 0, 3] order [0, 1, 1]`)
- **OpenAI Agents (JS), default tool errors**: 41 runs, 15 without faults, 14 post-effect faults
  - `one_refund_per_order_id`: effect ('refund', '43') happened 2 times (tape `[0, 0, 1]` from `[0, 0, 1, 0, 0, 0, 0, 0, 1] order [1]`)
- **Vercel AI SDK**: 41 runs, 15 without faults, 16 post-effect faults. ToolLoopAgent, no persistence, key = toolCallId.
  - `one_refund_per_order_id`: effect ('refund', '43') happened 2 times (tape `[0, 0, 2]` from `[0, 0, 0, 0, 2, 0, 0, 0, 2, 0, 0, 0, 0, 0, 3] order [0, 1, 1]`)
- **Vercel AI SDK + saved messages**: 41 runs, 15 without faults, 16 post-effect faults. Messages saved in onStepEnd (the documented pattern) and resumed.
  - `one_refund_per_order_id`: effect ('refund', '43') happened 2 times (tape `[0, 0, 2]` from `[0, 0, 0, 0, 2, 0, 0, 0, 2, 0, 0, 0, 0, 0, 3] order [0, 1, 1]`)
- **Claude Agent SDK**: 41 runs, 15 without faults, 17 post-effect faults. query() with resume, in-process MCP tool, key = tool_use id.
  - `one_refund_per_order_id`: effect ('refund', '42') happened 2 times (tape `[0, 0, 2]` from `[0, 0, 0, 0, 2, 0, 0, 0, 2, 0, 0, 0, 0, 0, 3]`; the failure replays but the history around it differs)
- **Claude Agent SDK + eager session store**: 41 runs, 15 without faults, 17 post-effect faults. session_store (file-backed) with session_store_flush=eager, key = tool_use id.
  - `one_refund_per_order_id`: effect ('refund', '42') happened 2 times (tape `[0, 0, 2]` from `[0, 0, 0, 0, 2, 0, 0, 0, 2, 0, 0, 0, 0, 0, 3]`)
- **Claude Agent SDK + business key**: 41 runs, 15 without faults, 16 post-effect faults. Key = refund:<order>:<amount>, stable across model re-asks and restarts.
