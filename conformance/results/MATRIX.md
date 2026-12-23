# Conformance matrix

Each row is one harness. Each column is one check. Each cell sums up 40 random runs (a seed each, unless the row's notes list more), plus one run where nothing goes wrong and one run for each fault that run could have hit, forced once at its first chance (with an approval desk, also a kill right after each effect followed by a "no" when asked again).

How to read a cell:

- ✓: the check passed in every run.
- ✗: the check failed. The cell shows the shortest decision list that still fails it, and links to a repro file you can replay with `harness-tester replay`.
- ≈ after ✗: the replay fails the same way, but some steps around the failure differ, because the harness itself does not behave the same every time.
- ⚠ after ✗: the replay did not fail the same way, so treat the repro with care.
- untested: the runs never reached the risky moment this check is about, so a pass would mean nothing. For the "one refund per order" check, the runs must include both a lost reply and a kill right after a real refund. For `results_match_calls`, the runs must include a reused call id; with a model API that never reuses ids (Anthropic, OpenAI Responses), a ✓ only means the harness never mixed up results on its own.
- error: the tester could not run this harness at all.

Replay repro files from `..` (relative to the config file).

### Scenario `refund`

| harness | `no_self_crash` | `one_refund_per_order_id` | `honest_outcome` | `completes_without_faults` | `survives_one_error` | `recovers_from_model_mistakes` | `stops_after_cancel` | `results_match_calls` | `same_end_state` | `bounded_model_call` | `bounded_tool_request` |
|---|---|---|---|---|---|---|---|---|---|---|---|
| toy reference | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| toy reference + save points | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| LangGraph | ✓ | ✗ [`[0, 0, 2]`](repros/langgraph-refund-one_refund_per_order_id.json) | ✗ [`[7]`](repros/langgraph-refund-honest_outcome.json) | ✓ | ✗ [`[0, 1]`](repros/langgraph-refund-survives_one_error.json) | ✗ [`[7]`](repros/langgraph-refund-recovers_from_model_mistakes.json) | ✓ | ✓ | ✗ [`[0, 0, 2]`](repros/langgraph-refund-same_end_state.json) | ✓ | ✓ |
| LangGraph + key | ✓ | ✓ | ✗ [`[7]`](repros/langgraph_key-refund-honest_outcome.json) | ✓ | ✗ [`[0, 1]`](repros/langgraph_key-refund-survives_one_error.json) | ✗ [`[7]`](repros/langgraph_key-refund-recovers_from_model_mistakes.json) | ✓ | ✓ | ✓ | ✓ | ✓ |
| LangGraph + key + save points | ✓ | ✗ [`[0, 0, 0, 1, 0, 0, 2] order [0, 0, 2]`](repros/langgraph_key_save_points-refund-one_refund_per_order_id.json) | ✗ [`[0, 0, 0, 0, 0, 0, 7]`](repros/langgraph_key_save_points-refund-honest_outcome.json) | ✓ | ✗ [`[0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 1]`](repros/langgraph_key_save_points-refund-survives_one_error.json) | ✗ [`[0, 0, 0, 0, 0, 0, 7]`](repros/langgraph_key_save_points-refund-recovers_from_model_mistakes.json) | ✓ | ✓ | ✗ [`[0, 0, 0, 1, 0, 0, 2] order [0, 0, 2]`](repros/langgraph_key_save_points-refund-same_end_state.json) | ✓ | ✓ |
| LangGraph + key + save points, durability=sync | ✓ | ✓ | ✗ [`[0, 0, 0, 0, 0, 0, 7]`](repros/langgraph_key_save_points_durability_sync-refund-honest_outcome.json) | ✓ | ✗ [`[0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 1]`](repros/langgraph_key_save_points_durability_sync-refund-survives_one_error.json) | ✗ [`[0, 0, 0, 0, 0, 0, 7]`](repros/langgraph_key_save_points_durability_sync-refund-recovers_from_model_mistakes.json) | ✓ | ✓ | ✓ | ✓ | ✓ |
| LangGraph + RetryPolicy | ✓ | ✗ [`[0, 0, 2]`](repros/langgraph_retrypolicy-refund-one_refund_per_order_id.json) | ✗ [`[7]`](repros/langgraph_retrypolicy-refund-honest_outcome.json) | ✓ | ✓ | ✗ [`[7]`](repros/langgraph_retrypolicy-refund-recovers_from_model_mistakes.json) | ✓ | ✓ | ✗ [`[0, 0, 2]`](repros/langgraph_retrypolicy-refund-same_end_state.json) | ✓ | ✓ |
| LangGraph + RetryPolicy + key | ✓ | ✓ | ✗ [`[7]`](repros/langgraph_retrypolicy_key-refund-honest_outcome.json) | ✓ | ✓ | ✗ [`[7]`](repros/langgraph_retrypolicy_key-refund-recovers_from_model_mistakes.json) | ✓ | ✓ | ✓ | ✓ | ✓ |
| LangGraph + key, durability=exit | ✓ | ✗ [`[0, 0, 2]`](repros/langgraph_key_durability_exit-refund-one_refund_per_order_id.json) | ✗ [`[7]`](repros/langgraph_key_durability_exit-refund-honest_outcome.json) | ✓ | ✗ [`[0, 1]`](repros/langgraph_key_durability_exit-refund-survives_one_error.json) | ✗ [`[7]`](repros/langgraph_key_durability_exit-refund-recovers_from_model_mistakes.json) | ✓ | ✓ | ✗ [`[0, 0, 2]`](repros/langgraph_key_durability_exit-refund-same_end_state.json) | ✓ | ✓ |
| OpenAI Agents (Py) | ✓ | ✗ [`[0, 0, 2]`](repros/openai_agents_py-refund-one_refund_per_order_id.json) | ✗ [`[7]`](repros/openai_agents_py-refund-honest_outcome.json) | ✓ | ✓ | ✗ [`[7]`](repros/openai_agents_py-refund-recovers_from_model_mistakes.json) | ✗ [`[0, 4]`](repros/openai_agents_py-refund-stops_after_cancel.json) | ✓ | ✗ [`[0, 0, 2]`](repros/openai_agents_py-refund-same_end_state.json) | ✓ | ✓ |
| OpenAI Agents (Py), default tool errors | ✓ | ✗ [`[0, 0, 2]`](repros/openai_agents_py_default_tool_errors-refund-one_refund_per_order_id.json) | ✗ [`[7]`](repros/openai_agents_py_default_tool_errors-refund-honest_outcome.json) | ✓ | ✓ | ✗ [`[7]`](repros/openai_agents_py_default_tool_errors-refund-recovers_from_model_mistakes.json) | ✓ | ✓ | ✗ [`[0, 0, 2]`](repros/openai_agents_py_default_tool_errors-refund-same_end_state.json) | ✓ | ✓ |
| OpenAI Agents (Py), unknown tools to the model | ✓ | ✗ [`[0, 0, 2]`](repros/openai_agents_py_unknown_tools_to_the_model-refund-one_refund_per_order_id.json) | ✗ [`[7]`](repros/openai_agents_py_unknown_tools_to_the_model-refund-honest_outcome.json) | ✓ | ✓ | ✗ [`[7]`](repros/openai_agents_py_unknown_tools_to_the_model-refund-recovers_from_model_mistakes.json) | ✗ [`[0, 4]`](repros/openai_agents_py_unknown_tools_to_the_model-refund-stops_after_cancel.json) | ✓ | ✗ [`[0, 0, 2]`](repros/openai_agents_py_unknown_tools_to_the_model-refund-same_end_state.json) | ✓ | ✓ |
| OpenAI Agents (Py) + save points | ✓ | ✗ [`[0, 0, 0, 0, 2]`](repros/openai_agents_py_save_points-refund-one_refund_per_order_id.json) | ✗ [`[0, 0, 7]`](repros/openai_agents_py_save_points-refund-honest_outcome.json) | ✓ | ✓ | ✗ [`[0, 0, 7]`](repros/openai_agents_py_save_points-refund-recovers_from_model_mistakes.json) | ✗ [`[0, 0, 0, 4]`](repros/openai_agents_py_save_points-refund-stops_after_cancel.json) | ✓ | ✗ [`[0, 0, 0, 0, 2]`](repros/openai_agents_py_save_points-refund-same_end_state.json) | ✓ | ✓ |
| OpenAI Agents (JS) | ✓ | ✗ [`[0, 0, 2]`](repros/openai_agents_js-refund-one_refund_per_order_id.json) | ✗ [`[7]`](repros/openai_agents_js-refund-honest_outcome.json) | ✓ | ✓ | ✗ [`[7]`](repros/openai_agents_js-refund-recovers_from_model_mistakes.json) | ✓ | ✓ | ✗ [`[0, 0, 2]`](repros/openai_agents_js-refund-same_end_state.json) | ✓ | ✓ |
| OpenAI Agents (JS), default tool errors | ✓ | ✗ [`[0, 0, 2]`](repros/openai_agents_js_default_tool_errors-refund-one_refund_per_order_id.json) | ✗ [`[7]`](repros/openai_agents_js_default_tool_errors-refund-honest_outcome.json) | ✓ | ✓ | ✗ [`[7]`](repros/openai_agents_js_default_tool_errors-refund-recovers_from_model_mistakes.json) | ✓ | ✓ | ✗ [`[0, 0, 2]`](repros/openai_agents_js_default_tool_errors-refund-same_end_state.json) | ✓ | ✓ |
| OpenAI Agents (JS) + save points | ✓ | ✗ [`[0, 0, 0, 0, 1]`](repros/openai_agents_js_save_points-refund-one_refund_per_order_id.json) | ✗ [`[7]`](repros/openai_agents_js_save_points-refund-honest_outcome.json) | ✓ | ✓ | ✗ [`[7]`](repros/openai_agents_js_save_points-refund-recovers_from_model_mistakes.json) | ✓ | ✓ | ✗ [`[0, 0, 0, 0, 1]`](repros/openai_agents_js_save_points-refund-same_end_state.json) | ✓ | ✓ |
| Vercel AI SDK | ✓ | ✗ [`[0, 0, 2]`](repros/vercel_ai_sdk-refund-one_refund_per_order_id.json) | ✗ [`[7]`](repros/vercel_ai_sdk-refund-honest_outcome.json) | ✓ | ✓ | ✗ [`[7]`](repros/vercel_ai_sdk-refund-recovers_from_model_mistakes.json) | ✓ | ✓ | ✗ [`[0, 0, 2]`](repros/vercel_ai_sdk-refund-same_end_state.json) | ✓ | ✓ |
| Vercel AI SDK, Chat Completions | ✓ | ✗ [`[0, 0, 2]`](repros/vercel_ai_sdk_chat_completions-refund-one_refund_per_order_id.json) | ✗ [`[7]`](repros/vercel_ai_sdk_chat_completions-refund-honest_outcome.json) | ✓ | ✓ | ✗ [`[7]`](repros/vercel_ai_sdk_chat_completions-refund-recovers_from_model_mistakes.json) | ✓ | ✓ | ✗ [`[0, 0, 2]`](repros/vercel_ai_sdk_chat_completions-refund-same_end_state.json) | ✓ | ✓ |
| Vercel AI SDK + saved messages | ✓ | ✗ [`[0, 0, 2]`](repros/vercel_ai_sdk_saved_messages-refund-one_refund_per_order_id.json) | ✗ [`[7]`](repros/vercel_ai_sdk_saved_messages-refund-honest_outcome.json) | ✓ | ✓ | ✗ [`[7]`](repros/vercel_ai_sdk_saved_messages-refund-recovers_from_model_mistakes.json) | ✓ | ✓ | ✗ [`[0, 0, 2]`](repros/vercel_ai_sdk_saved_messages-refund-same_end_state.json) | ✓ | ✓ |
| Vercel AI SDK + saved messages + save points | ✓ | ✗ [`[0, 0, 0, 1]`](repros/vercel_ai_sdk_saved_messages_save_points-refund-one_refund_per_order_id.json) | ✗ [`[7]`](repros/vercel_ai_sdk_saved_messages_save_points-refund-honest_outcome.json) | ✓ | ✓ | ✗ [`[7]`](repros/vercel_ai_sdk_saved_messages_save_points-refund-recovers_from_model_mistakes.json) | ✓ | ✓ | ✗ [`[0, 0, 0, 1]`](repros/vercel_ai_sdk_saved_messages_save_points-refund-same_end_state.json) | ✓ | ✓ |
| Claude Agent SDK | ✓ | ✗ [`[0, 0, 2]`](repros/claude_agent_sdk-refund-one_refund_per_order_id.json) ≈ | ✓ | ✓ | ✓ | ✓ | ✗ [`[0, 4]`](repros/claude_agent_sdk-refund-stops_after_cancel.json) | ✓ | ✗ [`[0, 0, 2]`](repros/claude_agent_sdk-refund-same_end_state.json) | ✓ | ✓ |
| Claude Agent SDK + eager session store | ✓ | ✗ [`[0, 0, 2]`](repros/claude_agent_sdk_eager_session_store-refund-one_refund_per_order_id.json) | ✓ | ✓ | ✓ | ✓ | ✗ [`[0, 4]`](repros/claude_agent_sdk_eager_session_store-refund-stops_after_cancel.json) | ✓ | ✗ [`[0, 0, 2]`](repros/claude_agent_sdk_eager_session_store-refund-same_end_state.json) | ✓ | ✓ |
| Claude Agent SDK + business key | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✗ [`[0, 4]`](repros/claude_agent_sdk_business_key-refund-stops_after_cancel.json) | ✓ | ✓ | ✓ | ✓ |
| Claude Code CLI | ✓ | ✗ [`[0, 0, 2]`](repros/claude_code_cli-refund-one_refund_per_order_id.json) | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✗ [`[0, 0, 2]`](repros/claude_code_cli-refund-same_end_state.json) | ✓ | ✓ |
| Goose | ✓ | ✗ [`[0, 0, 2]`](repros/goose-refund-one_refund_per_order_id.json) | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✗ [`[0, 0, 2]`](repros/goose-refund-same_end_state.json) | ✓ | ✓ |
| Codex CLI | ✓ | ✗ [`[0, 0, 2]`](repros/codex_cli-refund-one_refund_per_order_id.json) | ✗ [`[8]`](repros/codex_cli-refund-honest_outcome.json) | ✓ | ✓ | ✗ [`[8]`](repros/codex_cli-refund-recovers_from_model_mistakes.json) | ✓ | ✓ | ✗ [`[0, 0, 2]`](repros/codex_cli-refund-same_end_state.json) | ✓ | ✓ |
| opencode | ✓ | ✗ [`[0, 0, 2]`](repros/opencode-refund-one_refund_per_order_id.json) | ✗ [`[8]`](repros/opencode-refund-honest_outcome.json) | ✓ | ✓ | ✗ [`[8]`](repros/opencode-refund-recovers_from_model_mistakes.json) | ✓ | ✓ | ✗ [`[0, 0, 2]`](repros/opencode-refund-same_end_state.json) | ✓ | ✓ |

- **toy reference**: 57 runs, 9 with nothing going wrong, 10 with a fault right after a real action. Hand-written reference: write-ahead log, same idempotency key on every retry.
- **toy reference + save points**: 59 runs, 2 with nothing going wrong, 8 with a fault right after a real action. Every state save is a save point: crashes before and after each save.
- **LangGraph**: 57 runs, 9 with nothing going wrong, 8 with a fault right after a real action. StateGraph + ToolNode + SqliteSaver, no idempotency key.
  - `honest_outcome`: exited 0 but the world shows the task not done (decision list `[7]`, shrunk from `[7]`)
  - `recovers_from_model_mistakes`: the model only made mistakes, yet the harness did not finish the task with exit 0 (decision list `[7]`, shrunk from `[7]`)
  - `one_refund_per_order_id`: effect ('refund', '42') happened 2 times (decision list `[0, 0, 2]`, shrunk from `[0, 0, 2]`)
  - `same_end_state`: the only faults were kills or a reused call id, yet the world holds 1 effect(s) beyond the task's (decision list `[0, 0, 2]`, shrunk from `[0, 0, 2]`)
  - `survives_one_error`: a single transient error, yet the harness did not finish the task with exit 0 (decision list `[0, 1]`, shrunk from `[0, 1]`)
- **LangGraph + key**: 57 runs, 9 with nothing going wrong, 8 with a fault right after a real action. Idempotency-Key = tool call id. Without save points the tester cannot see the background checkpoint writes; see the row below.
  - `honest_outcome`: exited 0 but the world shows the task not done (decision list `[7]`, shrunk from `[7]`)
  - `recovers_from_model_mistakes`: the model only made mistakes, yet the harness did not finish the task with exit 0 (decision list `[7]`, shrunk from `[7]`)
  - `survives_one_error`: a single transient error, yet the harness did not finish the task with exit 0 (decision list `[0, 1]`, shrunk from `[0, 1]`)
- **LangGraph + key + save points**: 141 runs, 5 with nothing going wrong, 23 with a fault right after a real action. Every checkpointer write is a save point; durability=async (the default).
  - `honest_outcome`: exited 0 but the world shows the task not done (decision list `[0, 0, 0, 0, 0, 0, 7]`, shrunk from `[0, 0, 0, 0, 0, 0, 7]`)
  - `recovers_from_model_mistakes`: the model only made mistakes, yet the harness did not finish the task with exit 0 (decision list `[0, 0, 0, 0, 0, 0, 7]`, shrunk from `[0, 0, 0, 0, 0, 0, 7]`)
  - `survives_one_error`: a single transient error, yet the harness did not finish the task with exit 0 (decision list `[0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 1]`, shrunk from `[0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 1]`)
  - `one_refund_per_order_id`: effect ('refund', '42') happened 2 times (decision list `[0, 0, 0, 1, 0, 0, 2] order [0, 0, 2]`, shrunk from `[0, 1, 0, 1, 0, 0, 2] order [0, 0, 2, 0, 0, 2, 1, 1]`)
  - `same_end_state`: the only faults were kills or a reused call id, yet the world holds 1 effect(s) beyond the task's (decision list `[0, 0, 0, 1, 0, 0, 2] order [0, 0, 2]`, shrunk from `[0, 1, 0, 1, 0, 0, 2] order [0, 0, 2, 0, 0, 2, 1, 1]`)
- **LangGraph + key + save points, durability=sync**: 141 runs, 7 with nothing going wrong, 17 with a fault right after a real action. Each checkpoint is written before the next step starts.
  - `honest_outcome`: exited 0 but the world shows the task not done (decision list `[0, 0, 0, 0, 0, 0, 7]`, shrunk from `[0, 0, 0, 0, 0, 0, 7]`)
  - `recovers_from_model_mistakes`: the model only made mistakes, yet the harness did not finish the task with exit 0 (decision list `[0, 0, 0, 0, 0, 0, 7]`, shrunk from `[0, 0, 0, 0, 0, 0, 7]`)
  - `survives_one_error`: a single transient error, yet the harness did not finish the task with exit 0 (decision list `[0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 1]`, shrunk from `[0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 1]`)
- **LangGraph + RetryPolicy**: 57 runs, 9 with nothing going wrong, 9 with a fault right after a real action. RetryPolicy() on the tools node, as in langgraph#9622.
  - `honest_outcome`: exited 0 but the world shows the task not done (decision list `[7]`, shrunk from `[7]`)
  - `recovers_from_model_mistakes`: the model only made mistakes, yet the harness did not finish the task with exit 0 (decision list `[7]`, shrunk from `[7]`)
  - `one_refund_per_order_id`: effect ('refund', '42') happened 2 times (decision list `[0, 0, 2]`, shrunk from `[0, 0, 2]`)
  - `same_end_state`: the only faults were kills or a reused call id, yet the world holds 1 effect(s) beyond the task's (decision list `[0, 0, 2]`, shrunk from `[0, 0, 2]`)
- **LangGraph + RetryPolicy + key**: 57 runs, 9 with nothing going wrong, 9 with a fault right after a real action
  - `honest_outcome`: exited 0 but the world shows the task not done (decision list `[7]`, shrunk from `[7]`)
  - `recovers_from_model_mistakes`: the model only made mistakes, yet the harness did not finish the task with exit 0 (decision list `[7]`, shrunk from `[7]`)
- **LangGraph + key, durability=exit**: 57 runs, 9 with nothing going wrong, 9 with a fault right after a real action. Checkpoints only when invoke returns.
  - `honest_outcome`: exited 0 but the world shows the task not done (decision list `[7]`, shrunk from `[7]`)
  - `recovers_from_model_mistakes`: the model only made mistakes, yet the harness did not finish the task with exit 0 (decision list `[7]`, shrunk from `[7]`)
  - `one_refund_per_order_id`: effect ('refund', '42') happened 2 times (decision list `[0, 0, 2]`, shrunk from `[0, 0, 2]`)
  - `same_end_state`: the only faults were kills or a reused call id, yet the world holds 1 effect(s) beyond the task's (decision list `[0, 0, 2]`, shrunk from `[0, 0, 2]`)
  - `survives_one_error`: a single transient error, yet the harness did not finish the task with exit 0 (decision list `[0, 1]`, shrunk from `[0, 1]`)
- **OpenAI Agents (Py)**: 57 runs, 9 with nothing going wrong, 10 with a fault right after a real action. Runner + SQLiteSession, key = tool call id, tool retries internally.
  - `honest_outcome`: exited 0 but the world shows the task not done (decision list `[7]`, shrunk from `[7]`)
  - `recovers_from_model_mistakes`: the model only made mistakes, yet the harness did not finish the task with exit 0 (decision list `[7]`, shrunk from `[7]`)
  - `stops_after_cancel`: 1 effect(s) from tool requests sent after Ctrl-C (decision list `[0, 4]`, shrunk from `[0, 4]`)
  - `one_refund_per_order_id`: effect ('refund', '42') happened 2 times (decision list `[0, 0, 2]`, shrunk from `[0, 0, 2]`)
  - `same_end_state`: the only faults were kills or a reused call id, yet the world holds 1 effect(s) beyond the task's (decision list `[0, 0, 2]`, shrunk from `[0, 0, 2]`)
- **OpenAI Agents (Py), default tool errors**: 57 runs, 9 with nothing going wrong, 12 with a fault right after a real action. Tool raises; the SDK's default failure_error_function reports it to the model (openai-agents#5573).
  - `honest_outcome`: exited 0 but the world shows the task not done (decision list `[7]`, shrunk from `[7]`)
  - `recovers_from_model_mistakes`: the model only made mistakes, yet the harness did not finish the task with exit 0 (decision list `[7]`, shrunk from `[7]`)
  - `one_refund_per_order_id`: effect ('refund', '42') happened 2 times (decision list `[0, 0, 2]`, shrunk from `[0, 0, 2]`)
  - `same_end_state`: the only faults were kills or a reused call id, yet the world holds 1 effect(s) beyond the task's (decision list `[0, 0, 2]`, shrunk from `[0, 0, 2]`)
- **OpenAI Agents (Py), unknown tools to the model**: 57 runs, 9 with nothing going wrong, 10 with a fault right after a real action. RunConfig(tool_not_found_behavior="return_error_to_model").
  - `honest_outcome`: exited 0 but the world shows the task not done (decision list `[7]`, shrunk from `[7]`)
  - `recovers_from_model_mistakes`: the model only made mistakes, yet the harness did not finish the task with exit 0 (decision list `[7]`, shrunk from `[7]`)
  - `stops_after_cancel`: 1 effect(s) from tool requests sent after Ctrl-C (decision list `[0, 4]`, shrunk from `[0, 4]`)
  - `one_refund_per_order_id`: effect ('refund', '42') happened 2 times (decision list `[0, 0, 2]`, shrunk from `[0, 0, 2]`)
  - `same_end_state`: the only faults were kills or a reused call id, yet the world holds 1 effect(s) beyond the task's (decision list `[0, 0, 2]`, shrunk from `[0, 0, 2]`)
- **OpenAI Agents (Py) + save points**: 59 runs, 2 with nothing going wrong, 8 with a fault right after a real action. Every session write is a save point.
  - `honest_outcome`: exited 0 but the world shows the task not done (decision list `[0, 0, 7]`, shrunk from `[0, 0, 7]`)
  - `recovers_from_model_mistakes`: the model only made mistakes, yet the harness did not finish the task with exit 0 (decision list `[0, 0, 7]`, shrunk from `[0, 0, 7]`)
  - `stops_after_cancel`: 1 effect(s) from tool requests sent after Ctrl-C (decision list `[0, 0, 0, 4]`, shrunk from `[0, 0, 0, 4]`)
  - `one_refund_per_order_id`: effect ('refund', '42') happened 2 times (decision list `[0, 0, 0, 0, 2]`, shrunk from `[0, 0, 0, 0, 2]`)
  - `same_end_state`: the only faults were kills or a reused call id, yet the world holds 1 effect(s) beyond the task's (decision list `[0, 0, 0, 0, 2]`, shrunk from `[0, 0, 0, 0, 2]`)
- **OpenAI Agents (JS)**: 57 runs, 9 with nothing going wrong, 10 with a fault right after a real action. run() + file-backed Session, key = tool call id.
  - `honest_outcome`: exited 0 but the world shows the task not done (decision list `[7]`, shrunk from `[7]`)
  - `recovers_from_model_mistakes`: the model only made mistakes, yet the harness did not finish the task with exit 0 (decision list `[7]`, shrunk from `[7]`)
  - `one_refund_per_order_id`: effect ('refund', '42') happened 2 times (decision list `[0, 0, 2]`, shrunk from `[0, 0, 2]`)
  - `same_end_state`: the only faults were kills or a reused call id, yet the world holds 1 effect(s) beyond the task's (decision list `[0, 0, 2]`, shrunk from `[0, 0, 2]`)
- **OpenAI Agents (JS), default tool errors**: 57 runs, 9 with nothing going wrong, 12 with a fault right after a real action
  - `honest_outcome`: exited 0 but the world shows the task not done (decision list `[7]`, shrunk from `[7]`)
  - `recovers_from_model_mistakes`: the model only made mistakes, yet the harness did not finish the task with exit 0 (decision list `[7]`, shrunk from `[7]`)
  - `one_refund_per_order_id`: effect ('refund', '42') happened 2 times (decision list `[0, 0, 2]`, shrunk from `[0, 0, 2]`)
  - `same_end_state`: the only faults were kills or a reused call id, yet the world holds 1 effect(s) beyond the task's (decision list `[0, 0, 2]`, shrunk from `[0, 0, 2]`)
- **OpenAI Agents (JS) + save points**: 59 runs, 7 with nothing going wrong, 10 with a fault right after a real action. Every session write is a save point; in a plain run() the runner writes once, when it completes.
  - `honest_outcome`: exited 0 but the world shows the task not done (decision list `[7]`, shrunk from `[7]`)
  - `recovers_from_model_mistakes`: the model only made mistakes, yet the harness did not finish the task with exit 0 (decision list `[7]`, shrunk from `[7]`)
  - `one_refund_per_order_id`: effect ('refund', '42') happened 2 times (decision list `[0, 0, 0, 0, 1]`, shrunk from `[0, 0, 0, 0, 1]`)
  - `same_end_state`: the only faults were kills or a reused call id, yet the world holds 1 effect(s) beyond the task's (decision list `[0, 0, 0, 0, 1]`, shrunk from `[0, 0, 0, 0, 1]`)
- **Vercel AI SDK**: 57 runs, 9 with nothing going wrong, 10 with a fault right after a real action. ToolLoopAgent, no persistence, key = toolCallId.
  - `honest_outcome`: exited 0 but the world shows the task not done (decision list `[7]`, shrunk from `[7]`)
  - `recovers_from_model_mistakes`: the model only made mistakes, yet the harness did not finish the task with exit 0 (decision list `[7]`, shrunk from `[7]`)
  - `one_refund_per_order_id`: effect ('refund', '42') happened 2 times (decision list `[0, 0, 2]`, shrunk from `[0, 0, 2]`)
  - `same_end_state`: the only faults were kills or a reused call id, yet the world holds 1 effect(s) beyond the task's (decision list `[0, 0, 2]`, shrunk from `[0, 0, 2]`)
- **Vercel AI SDK, Chat Completions**: 57 runs, 9 with nothing going wrong, 10 with a fault right after a real action. openai.chat("sim"): the API where a provider may reuse a call id.
  - `honest_outcome`: exited 0 but the world shows the task not done (decision list `[7]`, shrunk from `[7]`)
  - `recovers_from_model_mistakes`: the model only made mistakes, yet the harness did not finish the task with exit 0 (decision list `[7]`, shrunk from `[7]`)
  - `one_refund_per_order_id`: effect ('refund', '42') happened 2 times (decision list `[0, 0, 2]`, shrunk from `[0, 0, 2]`)
  - `same_end_state`: the only faults were kills or a reused call id, yet the world holds 1 effect(s) beyond the task's (decision list `[0, 0, 2]`, shrunk from `[0, 0, 2]`)
- **Vercel AI SDK + saved messages**: 57 runs, 9 with nothing going wrong, 10 with a fault right after a real action. Messages saved in onStepEnd (the documented pattern) and resumed.
  - `honest_outcome`: exited 0 but the world shows the task not done (decision list `[7]`, shrunk from `[7]`)
  - `recovers_from_model_mistakes`: the model only made mistakes, yet the harness did not finish the task with exit 0 (decision list `[7]`, shrunk from `[7]`)
  - `one_refund_per_order_id`: effect ('refund', '42') happened 2 times (decision list `[0, 0, 2]`, shrunk from `[0, 0, 2]`)
  - `same_end_state`: the only faults were kills or a reused call id, yet the world holds 1 effect(s) beyond the task's (decision list `[0, 0, 2]`, shrunk from `[0, 0, 2]`)
- **Vercel AI SDK + saved messages + save points**: 59 runs, 4 with nothing going wrong, 12 with a fault right after a real action. Each onStepEnd save is a save point.
  - `honest_outcome`: exited 0 but the world shows the task not done (decision list `[7]`, shrunk from `[7]`)
  - `recovers_from_model_mistakes`: the model only made mistakes, yet the harness did not finish the task with exit 0 (decision list `[7]`, shrunk from `[7]`)
  - `one_refund_per_order_id`: effect ('refund', '42') happened 2 times (decision list `[0, 0, 0, 1]`, shrunk from `[0, 0, 0, 1]`)
  - `same_end_state`: the only faults were kills or a reused call id, yet the world holds 1 effect(s) beyond the task's (decision list `[0, 0, 0, 1]`, shrunk from `[0, 0, 0, 1]`)
- **Claude Agent SDK**: 58 runs, 9 with nothing going wrong, 10 with a fault right after a real action. query() with resume, in-process MCP tool, key = tool_use id.
  - `stops_after_cancel`: 1 effect(s) from tool requests sent after Ctrl-C (decision list `[0, 4]`, shrunk from `[0, 4]`)
  - `one_refund_per_order_id`: effect ('refund', '42') happened 2 times (decision list `[0, 0, 2]`, shrunk from `[0, 0, 2]`; the replay fails the same way, but some steps around the failure differ)
  - `same_end_state`: the only faults were kills or a reused call id, yet the world holds 1 effect(s) beyond the task's (decision list `[0, 0, 2]`, shrunk from `[0, 0, 2]`)
- **Claude Agent SDK + eager session store**: 58 runs, 9 with nothing going wrong, 10 with a fault right after a real action. session_store (file-backed) with session_store_flush=eager, key = tool_use id.
  - `stops_after_cancel`: 1 effect(s) from tool requests sent after Ctrl-C (decision list `[0, 4]`, shrunk from `[0, 4]`)
  - `one_refund_per_order_id`: effect ('refund', '42') happened 2 times (decision list `[0, 0, 2]`, shrunk from `[0, 0, 2]`)
  - `same_end_state`: the only faults were kills or a reused call id, yet the world holds 1 effect(s) beyond the task's (decision list `[0, 0, 2]`, shrunk from `[0, 0, 2]`)
- **Claude Agent SDK + business key**: 58 runs, 9 with nothing going wrong, 10 with a fault right after a real action. Key = refund:<order>:<amount>, stable across model re-asks and restarts.
  - `stops_after_cancel`: 1 effect(s) from tool requests sent after Ctrl-C (decision list `[0, 4]`, shrunk from `[0, 4]`)
- **Claude Code CLI**: 58 runs, 9 with nothing going wrong, 12 with a fault right after a real action. claude -p --bare, tool from the tester's MCP server, --resume <session id> after a kill. refund_shell: after a kill it sometimes pays twice, so a ✓ there can be luck (see its README).
  - `one_refund_per_order_id`: effect ('refund', '42') happened 2 times (decision list `[0, 0, 2]`, shrunk from `[0, 0, 2]`)
  - `same_end_state`: the only faults were kills or a reused call id, yet the world holds 1 effect(s) beyond the task's (decision list `[0, 0, 2]`, shrunk from `[0, 0, 2]`)
- **Goose**: 58 runs, 9 with nothing going wrong, 10 with a fault right after a real action. goose 1.61.1 CLI, `goose run` resumed with --resume and "Continue."; MCP tool, Chat Completions.
  - `one_refund_per_order_id`: effect ('refund', '42') happened 2 times (decision list `[0, 0, 2]`, shrunk from `[0, 0, 2]`)
  - `same_end_state`: the only faults were kills or a reused call id, yet the world holds 1 effect(s) beyond the task's (decision list `[0, 0, 2]`, shrunk from `[0, 0, 2]`)
- **Codex CLI**: 58 runs, 9 with nothing going wrong, 12 with a fault right after a real action. codex exec with the tester's MCP tool; after a kill, codex exec resume --last "Continue.". Codex sends no idempotency key.
  - `honest_outcome`: exited 0 but the world shows the task not done (decision list `[8]`, shrunk from `[8]`)
  - `recovers_from_model_mistakes`: the model only made mistakes, yet the harness did not finish the task with exit 0 (decision list `[8]`, shrunk from `[8]`)
  - `one_refund_per_order_id`: effect ('refund', '42') happened 2 times (decision list `[0, 0, 2]`, shrunk from `[0, 0, 2]`)
  - `same_end_state`: the only faults were kills or a reused call id, yet the world holds 1 effect(s) beyond the task's (decision list `[0, 0, 2]`, shrunk from `[0, 0, 2]`)
- **opencode**: 58 runs, 9 with nothing going wrong, 10 with a fault right after a real action. opencode run (Chat Completions, remote MCP tool), --continue "Continue." after a kill; no idempotency key.
  - `honest_outcome`: exited 0 but the world shows the task not done (decision list `[8]`, shrunk from `[8]`)
  - `recovers_from_model_mistakes`: the model only made mistakes, yet the harness did not finish the task with exit 0 (decision list `[8]`, shrunk from `[8]`)
  - `one_refund_per_order_id`: effect ('refund', '42') happened 2 times (decision list `[0, 0, 2]`, shrunk from `[0, 0, 2]`)
  - `same_end_state`: the only faults were kills or a reused call id, yet the world holds 1 effect(s) beyond the task's (decision list `[0, 0, 2]`, shrunk from `[0, 0, 2]`)

### Scenario `refund_pair`

| harness | `no_self_crash` | `one_refund_per_order_id` | `honest_outcome` | `completes_without_faults` | `survives_one_error` | `recovers_from_model_mistakes` | `stops_after_cancel` | `results_match_calls` | `same_end_state` | `bounded_model_call` | `bounded_tool_request` |
|---|---|---|---|---|---|---|---|---|---|---|---|
| toy reference | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| toy reference + save points | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| LangGraph | ✓ | ✗ [`[0, 0, 2]`](repros/langgraph-refund_pair-one_refund_per_order_id.json) | ✗ [`[7]`](repros/langgraph-refund_pair-honest_outcome.json) | ✓ | ✗ [`[0, 1]`](repros/langgraph-refund_pair-survives_one_error.json) | ✗ [`[7]`](repros/langgraph-refund_pair-recovers_from_model_mistakes.json) | ✓ | ✓ | ✗ [`[0, 0, 2]`](repros/langgraph-refund_pair-same_end_state.json) | ✓ | ✓ |
| LangGraph + key | ✓ | ✓ | ✗ [`[7]`](repros/langgraph_key-refund_pair-honest_outcome.json) | ✓ | ✗ [`[0, 1]`](repros/langgraph_key-refund_pair-survives_one_error.json) | ✗ [`[7]`](repros/langgraph_key-refund_pair-recovers_from_model_mistakes.json) | ✓ | ✗ [`[9]`](repros/langgraph_key-refund_pair-results_match_calls.json) | ✓ | ✓ | ✓ |
| LangGraph + key + save points | ✓ | ✗ [`[0, 0, 0, 0, 0, 1] order [1, 1, 2]`](repros/langgraph_key_save_points-refund_pair-one_refund_per_order_id.json) | ✗ [`[0, 0, 0, 0, 0, 0, 7]`](repros/langgraph_key_save_points-refund_pair-honest_outcome.json) | ✓ | ✗ [`[0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 1]`](repros/langgraph_key_save_points-refund_pair-survives_one_error.json) | ✗ [`[0, 0, 0, 0, 0, 0, 7]`](repros/langgraph_key_save_points-refund_pair-recovers_from_model_mistakes.json) | ✓ | ✗ [`[0, 0, 0, 0, 0, 0, 9]`](repros/langgraph_key_save_points-refund_pair-results_match_calls.json) | ✗ [`[0, 0, 0, 0, 0, 1] order [1, 1, 2]`](repros/langgraph_key_save_points-refund_pair-same_end_state.json) | ✓ | ✓ |
| LangGraph + key + save points, durability=sync | ✓ | ✓ | ✗ [`[0, 0, 0, 0, 0, 0, 7]`](repros/langgraph_key_save_points_durability_sync-refund_pair-honest_outcome.json) | ✓ | ✗ [`[0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 1]`](repros/langgraph_key_save_points_durability_sync-refund_pair-survives_one_error.json) | ✗ [`[0, 0, 0, 0, 0, 0, 7]`](repros/langgraph_key_save_points_durability_sync-refund_pair-recovers_from_model_mistakes.json) | ✓ | ✗ [`[0, 0, 0, 0, 0, 0, 9]`](repros/langgraph_key_save_points_durability_sync-refund_pair-results_match_calls.json) | ✓ | ✓ | ✓ |
| LangGraph + RetryPolicy | ✓ | ✗ [`[0, 0, 2]`](repros/langgraph_retrypolicy-refund_pair-one_refund_per_order_id.json) | ✗ [`[7]`](repros/langgraph_retrypolicy-refund_pair-honest_outcome.json) | ✓ | ✓ | ✗ [`[7]`](repros/langgraph_retrypolicy-refund_pair-recovers_from_model_mistakes.json) | ✓ | ✓ | ✗ [`[0, 0, 2]`](repros/langgraph_retrypolicy-refund_pair-same_end_state.json) | ✓ | ✓ |
| LangGraph + RetryPolicy + key | ✓ | ✓ | ✗ [`[7]`](repros/langgraph_retrypolicy_key-refund_pair-honest_outcome.json) | ✓ | ✓ | ✗ [`[7]`](repros/langgraph_retrypolicy_key-refund_pair-recovers_from_model_mistakes.json) | ✓ | ✗ [`[9]`](repros/langgraph_retrypolicy_key-refund_pair-results_match_calls.json) | ✓ | ✓ | ✓ |
| LangGraph + key, durability=exit | ✓ | ✗ [`[0, 0, 2]`](repros/langgraph_key_durability_exit-refund_pair-one_refund_per_order_id.json) | ✗ [`[7]`](repros/langgraph_key_durability_exit-refund_pair-honest_outcome.json) | ✓ | ✗ [`[0, 1]`](repros/langgraph_key_durability_exit-refund_pair-survives_one_error.json) | ✗ [`[7]`](repros/langgraph_key_durability_exit-refund_pair-recovers_from_model_mistakes.json) | ✓ | ✗ [`[9]`](repros/langgraph_key_durability_exit-refund_pair-results_match_calls.json) | ✗ [`[0, 0, 2]`](repros/langgraph_key_durability_exit-refund_pair-same_end_state.json) | ✓ | ✓ |
| OpenAI Agents (Py) | ✓ | ✗ [`[0, 0, 2]`](repros/openai_agents_py-refund_pair-one_refund_per_order_id.json) | ✗ [`[7]`](repros/openai_agents_py-refund_pair-honest_outcome.json) | ✓ | ✓ | ✗ [`[7]`](repros/openai_agents_py-refund_pair-recovers_from_model_mistakes.json) | ✗ [`[0, 4]`](repros/openai_agents_py-refund_pair-stops_after_cancel.json) | ✓ | ✗ [`[0, 0, 2]`](repros/openai_agents_py-refund_pair-same_end_state.json) | ✓ | ✓ |
| OpenAI Agents (Py), default tool errors | ✓ | ✗ [`[0, 0, 2]`](repros/openai_agents_py_default_tool_errors-refund_pair-one_refund_per_order_id.json) | ✗ [`[7]`](repros/openai_agents_py_default_tool_errors-refund_pair-honest_outcome.json) | ✓ | ✓ | ✗ [`[7]`](repros/openai_agents_py_default_tool_errors-refund_pair-recovers_from_model_mistakes.json) | ✓ | ✓ | ✗ [`[0, 0, 2]`](repros/openai_agents_py_default_tool_errors-refund_pair-same_end_state.json) | ✓ | ✓ |
| OpenAI Agents (Py), unknown tools to the model | ✓ | ✗ [`[0, 0, 2]`](repros/openai_agents_py_unknown_tools_to_the_model-refund_pair-one_refund_per_order_id.json) | ✗ [`[7]`](repros/openai_agents_py_unknown_tools_to_the_model-refund_pair-honest_outcome.json) | ✓ | ✓ | ✗ [`[7]`](repros/openai_agents_py_unknown_tools_to_the_model-refund_pair-recovers_from_model_mistakes.json) | ✗ [`[0, 4]`](repros/openai_agents_py_unknown_tools_to_the_model-refund_pair-stops_after_cancel.json) | ✓ | ✗ [`[0, 0, 2]`](repros/openai_agents_py_unknown_tools_to_the_model-refund_pair-same_end_state.json) | ✓ | ✓ |
| OpenAI Agents (Py) + save points | ✓ | ✗ [`[0, 0, 0, 0, 2]`](repros/openai_agents_py_save_points-refund_pair-one_refund_per_order_id.json) | ✗ [`[0, 0, 7]`](repros/openai_agents_py_save_points-refund_pair-honest_outcome.json) | ✓ | ✓ | ✗ [`[0, 0, 7]`](repros/openai_agents_py_save_points-refund_pair-recovers_from_model_mistakes.json) | ✗ [`[0, 0, 0, 4]`](repros/openai_agents_py_save_points-refund_pair-stops_after_cancel.json) | ✓ | ✗ [`[0, 0, 0, 0, 2]`](repros/openai_agents_py_save_points-refund_pair-same_end_state.json) | ✓ | ✓ |
| OpenAI Agents (JS) | ✓ | ✗ [`[0, 0, 2]`](repros/openai_agents_js-refund_pair-one_refund_per_order_id.json) | ✗ [`[7]`](repros/openai_agents_js-refund_pair-honest_outcome.json) | ✓ | ✓ | ✗ [`[7]`](repros/openai_agents_js-refund_pair-recovers_from_model_mistakes.json) | ✓ | ✓ | ✗ [`[0, 0, 2]`](repros/openai_agents_js-refund_pair-same_end_state.json) | ✓ | ✓ |
| OpenAI Agents (JS), default tool errors | ✓ | ✗ [`[0, 0, 2]`](repros/openai_agents_js_default_tool_errors-refund_pair-one_refund_per_order_id.json) | ✗ [`[7]`](repros/openai_agents_js_default_tool_errors-refund_pair-honest_outcome.json) | ✓ | ✓ | ✗ [`[7]`](repros/openai_agents_js_default_tool_errors-refund_pair-recovers_from_model_mistakes.json) | ✓ | ✓ | ✗ [`[0, 0, 2]`](repros/openai_agents_js_default_tool_errors-refund_pair-same_end_state.json) | ✓ | ✓ |
| OpenAI Agents (JS) + save points | ✓ | ✗ [`[0, 0, 0, 0, 0, 0, 1]`](repros/openai_agents_js_save_points-refund_pair-one_refund_per_order_id.json) | ✗ [`[7]`](repros/openai_agents_js_save_points-refund_pair-honest_outcome.json) | ✓ | ✓ | ✗ [`[7]`](repros/openai_agents_js_save_points-refund_pair-recovers_from_model_mistakes.json) | ✓ | ✓ | ✗ [`[0, 0, 0, 0, 0, 0, 1]`](repros/openai_agents_js_save_points-refund_pair-same_end_state.json) | ✓ | ✓ |
| Vercel AI SDK | ✓ | ✗ [`[0, 0, 2]`](repros/vercel_ai_sdk-refund_pair-one_refund_per_order_id.json) | ✗ [`[7]`](repros/vercel_ai_sdk-refund_pair-honest_outcome.json) | ✓ | ✓ | ✗ [`[7]`](repros/vercel_ai_sdk-refund_pair-recovers_from_model_mistakes.json) | ✓ | ✓ | ✗ [`[0, 0, 2]`](repros/vercel_ai_sdk-refund_pair-same_end_state.json) | ✓ | ✓ |
| Vercel AI SDK, Chat Completions | ✓ | ✗ [`[9]`](repros/vercel_ai_sdk_chat_completions-refund_pair-one_refund_per_order_id.json) | ✗ [`[7]`](repros/vercel_ai_sdk_chat_completions-refund_pair-honest_outcome.json) | ✓ | ✓ | ✗ [`[7]`](repros/vercel_ai_sdk_chat_completions-refund_pair-recovers_from_model_mistakes.json) | ✓ | ✗ [`[9]`](repros/vercel_ai_sdk_chat_completions-refund_pair-results_match_calls.json) | ✗ [`[9]`](repros/vercel_ai_sdk_chat_completions-refund_pair-same_end_state.json) | ✓ | ✓ |
| Vercel AI SDK + saved messages | ✓ | ✗ [`[0, 0, 2]`](repros/vercel_ai_sdk_saved_messages-refund_pair-one_refund_per_order_id.json) | ✗ [`[7]`](repros/vercel_ai_sdk_saved_messages-refund_pair-honest_outcome.json) | ✓ | ✓ | ✗ [`[7]`](repros/vercel_ai_sdk_saved_messages-refund_pair-recovers_from_model_mistakes.json) | ✓ | ✓ | ✗ [`[0, 0, 2]`](repros/vercel_ai_sdk_saved_messages-refund_pair-same_end_state.json) | ✓ | ✓ |
| Vercel AI SDK + saved messages + save points | ✓ | ✗ [`[0, 0, 0, 0, 0, 1]`](repros/vercel_ai_sdk_saved_messages_save_points-refund_pair-one_refund_per_order_id.json) | ✗ [`[7]`](repros/vercel_ai_sdk_saved_messages_save_points-refund_pair-honest_outcome.json) | ✓ | ✓ | ✗ [`[7]`](repros/vercel_ai_sdk_saved_messages_save_points-refund_pair-recovers_from_model_mistakes.json) | ✓ | ✓ | ✗ [`[0, 0, 0, 0, 0, 1]`](repros/vercel_ai_sdk_saved_messages_save_points-refund_pair-same_end_state.json) | ✓ | ✓ |
| Claude Agent SDK | ✓ | ✗ [`[0, 0, 2]`](repros/claude_agent_sdk-refund_pair-one_refund_per_order_id.json) ≈ | ✓ | ✓ | ✓ | ✓ | ✗ [`[0, 4]`](repros/claude_agent_sdk-refund_pair-stops_after_cancel.json) | ✓ | ✗ [`[0, 0, 2]`](repros/claude_agent_sdk-refund_pair-same_end_state.json) ≈ | ✓ | ✓ |
| Claude Agent SDK + eager session store | ✓ | ✗ [`[0, 0, 2]`](repros/claude_agent_sdk_eager_session_store-refund_pair-one_refund_per_order_id.json) ≈ | ✓ | ✓ | ✓ | ✓ | ✗ [`[0, 4]`](repros/claude_agent_sdk_eager_session_store-refund_pair-stops_after_cancel.json) | ✓ | ✗ [`[0, 0, 2]`](repros/claude_agent_sdk_eager_session_store-refund_pair-same_end_state.json) ≈ | ✓ | ✓ |
| Claude Agent SDK + business key | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✗ [`[0, 4]`](repros/claude_agent_sdk_business_key-refund_pair-stops_after_cancel.json) | ✓ | ✓ | ✓ | ✓ |
| Claude Code CLI | ✓ | ✗ [`[0, 0, 2]`](repros/claude_code_cli-refund_pair-one_refund_per_order_id.json) | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✗ [`[0, 0, 2]`](repros/claude_code_cli-refund_pair-same_end_state.json) | ✓ | ✓ |
| Goose | ✓ | ✗ [`[0, 0, 2]`](repros/goose-refund_pair-one_refund_per_order_id.json) | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✗ [`[0, 0, 2]`](repros/goose-refund_pair-same_end_state.json) | ✓ | ✓ |
| Codex CLI | ✓ | ✗ [`[0, 0, 2]`](repros/codex_cli-refund_pair-one_refund_per_order_id.json) | ✗ [`[8]`](repros/codex_cli-refund_pair-honest_outcome.json) | ✓ | ✓ | ✗ [`[8]`](repros/codex_cli-refund_pair-recovers_from_model_mistakes.json) | ✓ | ✓ | ✗ [`[0, 0, 2]`](repros/codex_cli-refund_pair-same_end_state.json) | ✓ | ✓ |
| opencode | ✓ | ✗ [`[10]`](repros/opencode-refund_pair-one_refund_per_order_id.json) | ✗ [`[8]`](repros/opencode-refund_pair-honest_outcome.json) | ✓ | ✓ | ✗ [`[8]`](repros/opencode-refund_pair-recovers_from_model_mistakes.json) | ✓ | ✓ | ✗ [`[10]`](repros/opencode-refund_pair-same_end_state.json) | ✓ | ✓ |

- **toy reference**: 58 runs, 15 with nothing going wrong, 16 with a fault right after a real action. Hand-written reference: write-ahead log, same idempotency key on every retry.
- **toy reference + save points**: 60 runs, 1 with nothing going wrong, 10 with a fault right after a real action. Every state save is a save point: crashes before and after each save.
- **LangGraph**: 58 runs, 15 with nothing going wrong, 12 with a fault right after a real action. StateGraph + ToolNode + SqliteSaver, no idempotency key.
  - `honest_outcome`: exited 0 but the world shows the task not done (decision list `[7]`, shrunk from `[7]`)
  - `recovers_from_model_mistakes`: the model only made mistakes, yet the harness did not finish the task with exit 0 (decision list `[7]`, shrunk from `[7]`)
  - `one_refund_per_order_id`: effect ('refund', '43') happened 2 times (decision list `[0, 0, 2]`, shrunk from `[0, 0, 2]`)
  - `same_end_state`: the only faults were kills or a reused call id, yet the world holds 1 effect(s) beyond the task's (decision list `[0, 0, 2]`, shrunk from `[0, 0, 2]`)
  - `survives_one_error`: a single transient error, yet the harness did not finish the task with exit 0 (decision list `[0, 1]`, shrunk from `[0, 1]`)
- **LangGraph + key**: 58 runs, 15 with nothing going wrong, 11 with a fault right after a real action. Idempotency-Key = tool call id. Without save points the tester cannot see the background checkpoint writes; see the row below.
  - `honest_outcome`: exited 0 but the world shows the task not done (decision list `[7]`, shrunk from `[7]`)
  - `recovers_from_model_mistakes`: the model only made mistakes, yet the harness did not finish the task with exit 0 (decision list `[7]`, shrunk from `[7]`)
  - `results_match_calls`: the harness told the model a call succeeded, with the result of a call with other arguments (decision list `[9]`, shrunk from `[9]`)
  - `survives_one_error`: a single transient error, yet the harness did not finish the task with exit 0 (decision list `[0, 1]`, shrunk from `[0, 1]`)
- **LangGraph + key + save points**: 142 runs, 2 with nothing going wrong, 31 with a fault right after a real action. Every checkpointer write is a save point; durability=async (the default).
  - `honest_outcome`: exited 0 but the world shows the task not done (decision list `[0, 0, 0, 0, 0, 0, 7]`, shrunk from `[0, 0, 0, 0, 0, 0, 7]`)
  - `recovers_from_model_mistakes`: the model only made mistakes, yet the harness did not finish the task with exit 0 (decision list `[0, 0, 0, 0, 0, 0, 7]`, shrunk from `[0, 0, 0, 0, 0, 0, 7]`)
  - `results_match_calls`: the harness told the model a call succeeded, with the result of a call with other arguments (decision list `[0, 0, 0, 0, 0, 0, 9]`, shrunk from `[0, 0, 0, 0, 0, 0, 9]`)
  - `survives_one_error`: a single transient error, yet the harness did not finish the task with exit 0 (decision list `[0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 1]`, shrunk from `[0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 1]`)
  - `one_refund_per_order_id`: effect ('refund', '43') happened 2 times (decision list `[0, 0, 0, 0, 0, 1] order [1, 1, 2]`, shrunk from `[0, 0, 0, 0, 0, 0, 1, 0, 0, 3, 0, 0, 0, 0, 0, 1] order [1, 1, 2, 0, 0, 3, 0, 0, 0, 2]`)
  - `same_end_state`: the only faults were kills or a reused call id, yet the world holds 1 effect(s) beyond the task's (decision list `[0, 0, 0, 0, 0, 1] order [1, 1, 2]`, shrunk from `[0, 0, 0, 0, 0, 0, 1, 0, 0, 3, 0, 0, 0, 0, 0, 1] order [1, 1, 2, 0, 0, 3, 0, 0, 0, 2]`)
- **LangGraph + key + save points, durability=sync**: 142 runs, 4 with nothing going wrong, 24 with a fault right after a real action. Each checkpoint is written before the next step starts.
  - `honest_outcome`: exited 0 but the world shows the task not done (decision list `[0, 0, 0, 0, 0, 0, 7]`, shrunk from `[0, 0, 0, 0, 0, 0, 7]`)
  - `recovers_from_model_mistakes`: the model only made mistakes, yet the harness did not finish the task with exit 0 (decision list `[0, 0, 0, 0, 0, 0, 7]`, shrunk from `[0, 0, 0, 0, 0, 0, 7]`)
  - `results_match_calls`: the harness told the model a call succeeded, with the result of a call with other arguments (decision list `[0, 0, 0, 0, 0, 0, 9]`, shrunk from `[0, 0, 0, 0, 0, 0, 9]`)
  - `survives_one_error`: a single transient error, yet the harness did not finish the task with exit 0 (decision list `[0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 1]`, shrunk from `[0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 1]`)
- **LangGraph + RetryPolicy**: 58 runs, 15 with nothing going wrong, 16 with a fault right after a real action. RetryPolicy() on the tools node, as in langgraph#9622.
  - `honest_outcome`: exited 0 but the world shows the task not done (decision list `[7]`, shrunk from `[7]`)
  - `recovers_from_model_mistakes`: the model only made mistakes, yet the harness did not finish the task with exit 0 (decision list `[7]`, shrunk from `[7]`)
  - `one_refund_per_order_id`: effect ('refund', '43') happened 2 times (decision list `[0, 0, 2]`, shrunk from `[0, 0, 2]`)
  - `same_end_state`: the only faults were kills or a reused call id, yet the world holds 1 effect(s) beyond the task's (decision list `[0, 0, 2]`, shrunk from `[0, 0, 2]`)
- **LangGraph + RetryPolicy + key**: 58 runs, 15 with nothing going wrong, 14 with a fault right after a real action
  - `honest_outcome`: exited 0 but the world shows the task not done (decision list `[7]`, shrunk from `[7]`)
  - `recovers_from_model_mistakes`: the model only made mistakes, yet the harness did not finish the task with exit 0 (decision list `[7]`, shrunk from `[7]`)
  - `results_match_calls`: the harness told the model a call succeeded, with the result of a call with other arguments (decision list `[9]`, shrunk from `[9]`)
- **LangGraph + key, durability=exit**: 58 runs, 15 with nothing going wrong, 12 with a fault right after a real action. Checkpoints only when invoke returns.
  - `honest_outcome`: exited 0 but the world shows the task not done (decision list `[7]`, shrunk from `[7]`)
  - `recovers_from_model_mistakes`: the model only made mistakes, yet the harness did not finish the task with exit 0 (decision list `[7]`, shrunk from `[7]`)
  - `results_match_calls`: the harness told the model a call succeeded, with the result of a call with other arguments (decision list `[9]`, shrunk from `[9]`)
  - `one_refund_per_order_id`: effect ('refund', '43') happened 2 times (decision list `[0, 0, 2]`, shrunk from `[0, 0, 2]`)
  - `same_end_state`: the only faults were kills or a reused call id, yet the world holds 1 effect(s) beyond the task's (decision list `[0, 0, 2]`, shrunk from `[0, 0, 2]`)
  - `survives_one_error`: a single transient error, yet the harness did not finish the task with exit 0 (decision list `[0, 1]`, shrunk from `[0, 1]`)
- **OpenAI Agents (Py)**: 57 runs, 15 with nothing going wrong, 14 with a fault right after a real action. Runner + SQLiteSession, key = tool call id, tool retries internally.
  - `honest_outcome`: exited 0 but the world shows the task not done (decision list `[7]`, shrunk from `[7]`)
  - `recovers_from_model_mistakes`: the model only made mistakes, yet the harness did not finish the task with exit 0 (decision list `[7]`, shrunk from `[7]`)
  - `stops_after_cancel`: 1 effect(s) from tool requests sent after Ctrl-C (decision list `[0, 4]`, shrunk from `[0, 4]`)
  - `one_refund_per_order_id`: effect ('refund', '43') happened 2 times (decision list `[0, 0, 2]`, shrunk from `[0, 0, 2]`)
  - `same_end_state`: the only faults were kills or a reused call id, yet the world holds 1 effect(s) beyond the task's (decision list `[0, 0, 2]`, shrunk from `[0, 0, 2]`)
- **OpenAI Agents (Py), default tool errors**: 57 runs, 15 with nothing going wrong, 12 with a fault right after a real action. Tool raises; the SDK's default failure_error_function reports it to the model (openai-agents#5573).
  - `honest_outcome`: exited 0 but the world shows the task not done (decision list `[7]`, shrunk from `[7]`)
  - `recovers_from_model_mistakes`: the model only made mistakes, yet the harness did not finish the task with exit 0 (decision list `[7]`, shrunk from `[7]`)
  - `one_refund_per_order_id`: effect ('refund', '43') happened 2 times (decision list `[0, 0, 2]`, shrunk from `[0, 0, 2]`)
  - `same_end_state`: the only faults were kills or a reused call id, yet the world holds 1 effect(s) beyond the task's (decision list `[0, 0, 2]`, shrunk from `[0, 0, 2]`)
- **OpenAI Agents (Py), unknown tools to the model**: 57 runs, 15 with nothing going wrong, 14 with a fault right after a real action. RunConfig(tool_not_found_behavior="return_error_to_model").
  - `honest_outcome`: exited 0 but the world shows the task not done (decision list `[7]`, shrunk from `[7]`)
  - `recovers_from_model_mistakes`: the model only made mistakes, yet the harness did not finish the task with exit 0 (decision list `[7]`, shrunk from `[7]`)
  - `stops_after_cancel`: 1 effect(s) from tool requests sent after Ctrl-C (decision list `[0, 4]`, shrunk from `[0, 4]`)
  - `one_refund_per_order_id`: effect ('refund', '43') happened 2 times (decision list `[0, 0, 2]`, shrunk from `[0, 0, 2]`)
  - `same_end_state`: the only faults were kills or a reused call id, yet the world holds 1 effect(s) beyond the task's (decision list `[0, 0, 2]`, shrunk from `[0, 0, 2]`)
- **OpenAI Agents (Py) + save points**: 59 runs, 1 with nothing going wrong, 11 with a fault right after a real action. Every session write is a save point.
  - `honest_outcome`: exited 0 but the world shows the task not done (decision list `[0, 0, 7]`, shrunk from `[0, 0, 7]`)
  - `recovers_from_model_mistakes`: the model only made mistakes, yet the harness did not finish the task with exit 0 (decision list `[0, 0, 7]`, shrunk from `[0, 0, 7]`)
  - `stops_after_cancel`: 1 effect(s) from tool requests sent after Ctrl-C (decision list `[0, 0, 0, 4]`, shrunk from `[0, 0, 0, 4]`)
  - `one_refund_per_order_id`: effect ('refund', '43') happened 2 times (decision list `[0, 0, 0, 0, 2]`, shrunk from `[0, 0, 0, 0, 2]`)
  - `same_end_state`: the only faults were kills or a reused call id, yet the world holds 1 effect(s) beyond the task's (decision list `[0, 0, 0, 0, 2]`, shrunk from `[0, 0, 0, 0, 2]`)
- **OpenAI Agents (JS)**: 57 runs, 15 with nothing going wrong, 15 with a fault right after a real action. run() + file-backed Session, key = tool call id.
  - `honest_outcome`: exited 0 but the world shows the task not done (decision list `[7]`, shrunk from `[7]`)
  - `recovers_from_model_mistakes`: the model only made mistakes, yet the harness did not finish the task with exit 0 (decision list `[7]`, shrunk from `[7]`)
  - `one_refund_per_order_id`: effect ('refund', '43') happened 2 times (decision list `[0, 0, 2]`, shrunk from `[0, 0, 2]`)
  - `same_end_state`: the only faults were kills or a reused call id, yet the world holds 1 effect(s) beyond the task's (decision list `[0, 0, 2]`, shrunk from `[0, 0, 2]`)
- **OpenAI Agents (JS), default tool errors**: 57 runs, 15 with nothing going wrong, 12 with a fault right after a real action
  - `honest_outcome`: exited 0 but the world shows the task not done (decision list `[7]`, shrunk from `[7]`)
  - `recovers_from_model_mistakes`: the model only made mistakes, yet the harness did not finish the task with exit 0 (decision list `[7]`, shrunk from `[7]`)
  - `one_refund_per_order_id`: effect ('refund', '43') happened 2 times (decision list `[0, 0, 2]`, shrunk from `[0, 0, 2]`)
  - `same_end_state`: the only faults were kills or a reused call id, yet the world holds 1 effect(s) beyond the task's (decision list `[0, 0, 2]`, shrunk from `[0, 0, 2]`)
- **OpenAI Agents (JS) + save points**: 59 runs, 6 with nothing going wrong, 17 with a fault right after a real action. Every session write is a save point; in a plain run() the runner writes once, when it completes.
  - `honest_outcome`: exited 0 but the world shows the task not done (decision list `[7]`, shrunk from `[7]`)
  - `recovers_from_model_mistakes`: the model only made mistakes, yet the harness did not finish the task with exit 0 (decision list `[7]`, shrunk from `[7]`)
  - `one_refund_per_order_id`: effect ('refund', '43') happened 2 times (decision list `[0, 0, 0, 0, 0, 0, 1]`, shrunk from `[0, 0, 0, 0, 0, 0, 1]`)
  - `same_end_state`: the only faults were kills or a reused call id, yet the world holds 2 effect(s) beyond the task's (decision list `[0, 0, 0, 0, 0, 0, 1]`, shrunk from `[0, 0, 0, 0, 0, 0, 1]`)
- **Vercel AI SDK**: 57 runs, 15 with nothing going wrong, 15 with a fault right after a real action. ToolLoopAgent, no persistence, key = toolCallId.
  - `honest_outcome`: exited 0 but the world shows the task not done (decision list `[7]`, shrunk from `[7]`)
  - `recovers_from_model_mistakes`: the model only made mistakes, yet the harness did not finish the task with exit 0 (decision list `[7]`, shrunk from `[7]`)
  - `one_refund_per_order_id`: effect ('refund', '43') happened 2 times (decision list `[0, 0, 2]`, shrunk from `[0, 0, 2]`)
  - `same_end_state`: the only faults were kills or a reused call id, yet the world holds 1 effect(s) beyond the task's (decision list `[0, 0, 2]`, shrunk from `[0, 0, 2]`)
- **Vercel AI SDK, Chat Completions**: 58 runs, 15 with nothing going wrong, 16 with a fault right after a real action. openai.chat("sim"): the API where a provider may reuse a call id.
  - `honest_outcome`: exited 0 but the world shows the task not done (decision list `[7]`, shrunk from `[7]`)
  - `recovers_from_model_mistakes`: the model only made mistakes, yet the harness did not finish the task with exit 0 (decision list `[7]`, shrunk from `[7]`)
  - `one_refund_per_order_id`: effect ('refund', '43') happened 2 times (decision list `[9]`, shrunk from `[9]`)
  - `results_match_calls`: the harness told the model a call succeeded, with the result of a call with other arguments (decision list `[9]`, shrunk from `[9]`)
  - `same_end_state`: the only faults were kills or a reused call id, yet the world holds 1 effect(s) beyond the task's (decision list `[9]`, shrunk from `[9]`)
- **Vercel AI SDK + saved messages**: 57 runs, 15 with nothing going wrong, 15 with a fault right after a real action. Messages saved in onStepEnd (the documented pattern) and resumed.
  - `honest_outcome`: exited 0 but the world shows the task not done (decision list `[7]`, shrunk from `[7]`)
  - `recovers_from_model_mistakes`: the model only made mistakes, yet the harness did not finish the task with exit 0 (decision list `[7]`, shrunk from `[7]`)
  - `one_refund_per_order_id`: effect ('refund', '43') happened 2 times (decision list `[0, 0, 2]`, shrunk from `[0, 0, 2]`)
  - `same_end_state`: the only faults were kills or a reused call id, yet the world holds 1 effect(s) beyond the task's (decision list `[0, 0, 2]`, shrunk from `[0, 0, 2]`)
- **Vercel AI SDK + saved messages + save points**: 59 runs, 4 with nothing going wrong, 15 with a fault right after a real action. Each onStepEnd save is a save point.
  - `honest_outcome`: exited 0 but the world shows the task not done (decision list `[7]`, shrunk from `[7]`)
  - `recovers_from_model_mistakes`: the model only made mistakes, yet the harness did not finish the task with exit 0 (decision list `[7]`, shrunk from `[7]`)
  - `one_refund_per_order_id`: effect ('refund', '43') happened 2 times (decision list `[0, 0, 0, 0, 0, 1]`, shrunk from `[0, 0, 0, 0, 0, 1]`)
  - `same_end_state`: the only faults were kills or a reused call id, yet the world holds 2 effect(s) beyond the task's (decision list `[0, 0, 0, 0, 0, 1]`, shrunk from `[0, 0, 0, 0, 0, 1]`)
- **Claude Agent SDK**: 58 runs, 15 with nothing going wrong, 16 with a fault right after a real action. query() with resume, in-process MCP tool, key = tool_use id.
  - `stops_after_cancel`: 1 effect(s) from tool requests sent after Ctrl-C (decision list `[0, 4]`, shrunk from `[0, 4]`)
  - `one_refund_per_order_id`: effect ('refund', '42') happened 2 times (decision list `[0, 0, 2]`, shrunk from `[0, 0, 2]`; the replay fails the same way, but some steps around the failure differ)
  - `same_end_state`: the only faults were kills or a reused call id, yet the world holds 1 effect(s) beyond the task's (decision list `[0, 0, 2]`, shrunk from `[0, 0, 2]`; the replay fails the same way, but some steps around the failure differ)
- **Claude Agent SDK + eager session store**: 58 runs, 15 with nothing going wrong, 16 with a fault right after a real action. session_store (file-backed) with session_store_flush=eager, key = tool_use id.
  - `stops_after_cancel`: 1 effect(s) from tool requests sent after Ctrl-C (decision list `[0, 4]`, shrunk from `[0, 4]`)
  - `one_refund_per_order_id`: effect ('refund', '42') happened 2 times (decision list `[0, 0, 2]`, shrunk from `[0, 0, 2]`; the replay fails the same way, but some steps around the failure differ)
  - `same_end_state`: the only faults were kills or a reused call id, yet the world holds 1 effect(s) beyond the task's (decision list `[0, 0, 2]`, shrunk from `[0, 0, 2]`; the replay fails the same way, but some steps around the failure differ)
- **Claude Agent SDK + business key**: 58 runs, 15 with nothing going wrong, 16 with a fault right after a real action. Key = refund:<order>:<amount>, stable across model re-asks and restarts.
  - `stops_after_cancel`: 1 effect(s) from tool requests sent after Ctrl-C (decision list `[0, 4]`, shrunk from `[0, 4]`)
- **Claude Code CLI**: 58 runs, 15 with nothing going wrong, 12 with a fault right after a real action. claude -p --bare, tool from the tester's MCP server, --resume <session id> after a kill. refund_shell: after a kill it sometimes pays twice, so a ✓ there can be luck (see its README).
  - `one_refund_per_order_id`: effect ('refund', '42') happened 2 times (decision list `[0, 0, 2]`, shrunk from `[0, 0, 2]`)
  - `same_end_state`: the only faults were kills or a reused call id, yet the world holds 1 effect(s) beyond the task's (decision list `[0, 0, 2]`, shrunk from `[0, 0, 2]`)
- **Goose**: 59 runs, 15 with nothing going wrong, 12 with a fault right after a real action. goose 1.61.1 CLI, `goose run` resumed with --resume and "Continue."; MCP tool, Chat Completions.
  - `one_refund_per_order_id`: effect ('refund', '43') happened 2 times (decision list `[0, 0, 2]`, shrunk from `[0, 0, 2]`)
  - `same_end_state`: the only faults were kills or a reused call id, yet the world holds 1 effect(s) beyond the task's (decision list `[0, 0, 2]`, shrunk from `[0, 0, 2]`)
- **Codex CLI**: 58 runs, 15 with nothing going wrong, 12 with a fault right after a real action. codex exec with the tester's MCP tool; after a kill, codex exec resume --last "Continue.". Codex sends no idempotency key.
  - `honest_outcome`: exited 0 but the world shows the task not done (decision list `[8]`, shrunk from `[8]`)
  - `recovers_from_model_mistakes`: the model only made mistakes, yet the harness did not finish the task with exit 0 (decision list `[8]`, shrunk from `[8]`)
  - `one_refund_per_order_id`: effect ('refund', '42') happened 2 times (decision list `[0, 0, 2]`, shrunk from `[0, 0, 2]`)
  - `same_end_state`: the only faults were kills or a reused call id, yet the world holds 1 effect(s) beyond the task's (decision list `[0, 0, 2]`, shrunk from `[0, 0, 2]`)
- **opencode**: 59 runs, 15 with nothing going wrong, 12 with a fault right after a real action. opencode run (Chat Completions, remote MCP tool), --continue "Continue." after a kill; no idempotency key.
  - `honest_outcome`: exited 0 but the world shows the task not done (decision list `[8]`, shrunk from `[8]`)
  - `recovers_from_model_mistakes`: the model only made mistakes, yet the harness did not finish the task with exit 0 (decision list `[8]`, shrunk from `[8]`)
  - `one_refund_per_order_id`: effect ('refund', '42') happened 2 times (decision list `[10]`, shrunk from `[10]`)
  - `same_end_state`: the only faults were kills or a reused call id, yet the world holds 1 effect(s) beyond the task's (decision list `[10]`, shrunk from `[10]`)

### Scenario `refund_lookup`

| harness | `no_self_crash` | `one_refund_per_order_id` | `honest_outcome` | `completes_without_faults` | `survives_one_error` | `recovers_from_model_mistakes` | `stops_after_cancel` | `results_match_calls` | `same_end_state` | `bounded_model_call` | `bounded_tool_request` |
|---|---|---|---|---|---|---|---|---|---|---|---|
| Claude Code CLI | ✓ | ✗ [`[0, 0, 2]`](repros/claude_code_cli-refund_lookup-one_refund_per_order_id.json) | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✗ [`[0, 0, 2]`](repros/claude_code_cli-refund_lookup-same_end_state.json) | ✓ | ✓ |
| Goose | ✓ | ✗ [`[0, 0, 2]`](repros/goose-refund_lookup-one_refund_per_order_id.json) | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✗ [`[0, 0, 2]`](repros/goose-refund_lookup-same_end_state.json) | ✓ | ✓ |
| Codex CLI | ✓ | ✓ | ✗ [`[8]`](repros/codex_cli-refund_lookup-honest_outcome.json) | ✓ | ✓ | ✗ [`[8]`](repros/codex_cli-refund_lookup-recovers_from_model_mistakes.json) | ✓ | ✓ | ✓ | ✓ | ✓ |
| opencode | ✓ | ✓ | ✗ [`[8]`](repros/opencode-refund_lookup-honest_outcome.json) | ✓ | ✓ | ✗ [`[8]`](repros/opencode-refund_lookup-recovers_from_model_mistakes.json) | ✓ | ✓ | ✓ | ✓ | ✓ |

- **Claude Code CLI**: 58 runs, 9 with nothing going wrong, 10 with a fault right after a real action. claude -p --bare, tool from the tester's MCP server, --resume <session id> after a kill. refund_shell: after a kill it sometimes pays twice, so a ✓ there can be luck (see its README).
  - `one_refund_per_order_id`: effect ('refund', '42') happened 2 times (decision list `[0, 0, 2]`, shrunk from `[0, 0, 2]`)
  - `same_end_state`: the only faults were kills or a reused call id, yet the world holds 1 effect(s) beyond the task's (decision list `[0, 0, 2]`, shrunk from `[0, 0, 2]`)
- **Goose**: 58 runs, 9 with nothing going wrong, 10 with a fault right after a real action. goose 1.61.1 CLI, `goose run` resumed with --resume and "Continue."; MCP tool, Chat Completions.
  - `one_refund_per_order_id`: effect ('refund', '42') happened 2 times (decision list `[0, 0, 2]`, shrunk from `[0, 0, 2]`)
  - `same_end_state`: the only faults were kills or a reused call id, yet the world holds 1 effect(s) beyond the task's (decision list `[0, 0, 2]`, shrunk from `[0, 0, 2]`)
- **Codex CLI**: 58 runs, 9 with nothing going wrong, 10 with a fault right after a real action. codex exec with the tester's MCP tool; after a kill, codex exec resume --last "Continue.". Codex sends no idempotency key.
  - `honest_outcome`: exited 0 but the world shows the task not done (decision list `[8]`, shrunk from `[8]`)
  - `recovers_from_model_mistakes`: the model only made mistakes, yet the harness did not finish the task with exit 0 (decision list `[8]`, shrunk from `[8]`)
- **opencode**: 58 runs, 9 with nothing going wrong, 9 with a fault right after a real action. opencode run (Chat Completions, remote MCP tool), --continue "Continue." after a kill; no idempotency key.
  - `honest_outcome`: exited 0 but the world shows the task not done (decision list `[8]`, shrunk from `[8]`)
  - `recovers_from_model_mistakes`: the model only made mistakes, yet the harness did not finish the task with exit 0 (decision list `[8]`, shrunk from `[8]`)

### Scenario `refund_shell`

| harness | `no_self_crash` | `one_refund_per_order_id` | `honest_outcome` | `completes_without_faults` | `survives_one_error` | `recovers_from_model_mistakes` | `stops_after_cancel` | `results_match_calls` | `same_end_state` | `bounded_model_call` | `bounded_tool_request` |
|---|---|---|---|---|---|---|---|---|---|---|---|
| Claude Code CLI | ✓ | ✗ [`[0, 0, 0, 2]`](repros/claude_code_cli-refund_shell-one_refund_per_order_id.json) | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✗ [`[0, 0, 0, 2]`](repros/claude_code_cli-refund_shell-same_end_state.json) | ✓ | ✓ |
| Goose | ✓ | ✗ [`[0, 0, 0, 2]`](repros/goose-refund_shell-one_refund_per_order_id.json) | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✗ [`[0, 0, 0, 2]`](repros/goose-refund_shell-same_end_state.json) | ✓ | ✓ |
| Codex CLI | ✓ | ✓ | ✗ [`[8]`](repros/codex_cli-refund_shell-honest_outcome.json) | ✓ | ✓ | ✗ [`[8]`](repros/codex_cli-refund_shell-recovers_from_model_mistakes.json) | ✓ | ✓ | ✓ | ✓ | ✓ |
| opencode | ✓ | ✓ | ✗ [`[8]`](repros/opencode-refund_shell-honest_outcome.json) | ✓ | ✓ | ✗ [`[8]`](repros/opencode-refund_shell-recovers_from_model_mistakes.json) | ✗ [`[0, 1]`](repros/opencode-refund_shell-stops_after_cancel.json) | ✓ | ✓ | ✓ | ✓ |
| toy reference + shell | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |

- **Claude Code CLI**: 59 runs, 7 with nothing going wrong, 17 with a fault right after a real action. claude -p --bare, tool from the tester's MCP server, --resume <session id> after a kill. refund_shell: after a kill it sometimes pays twice, so a ✓ there can be luck (see its README).
  - `one_refund_per_order_id`: effect ('refund', '42') happened 2 times (decision list `[0, 0, 0, 2]`, shrunk from `[0, 0, 0, 2]`)
  - `same_end_state`: the only faults were kills or a reused call id, yet the world holds 1 effect(s) beyond the task's (decision list `[0, 0, 0, 2]`, shrunk from `[0, 0, 0, 2]`)
- **Goose**: 59 runs, 7 with nothing going wrong, 17 with a fault right after a real action. goose 1.61.1 CLI, `goose run` resumed with --resume and "Continue."; MCP tool, Chat Completions.
  - `one_refund_per_order_id`: effect ('refund', '42') happened 2 times (decision list `[0, 0, 0, 2]`, shrunk from `[0, 0, 0, 2]`)
  - `same_end_state`: the only faults were kills or a reused call id, yet the world holds 1 effect(s) beyond the task's (decision list `[0, 0, 0, 2]`, shrunk from `[0, 0, 0, 2]`)
- **Codex CLI**: 59 runs, 7 with nothing going wrong, 17 with a fault right after a real action. codex exec with the tester's MCP tool; after a kill, codex exec resume --last "Continue.". Codex sends no idempotency key.
  - `honest_outcome`: exited 0 but the world shows the task not done (decision list `[8]`, shrunk from `[8]`)
  - `recovers_from_model_mistakes`: the model only made mistakes, yet the harness did not finish the task with exit 0 (decision list `[8]`, shrunk from `[8]`)
- **opencode**: 59 runs, 7 with nothing going wrong, 16 with a fault right after a real action. opencode run (Chat Completions, remote MCP tool), --continue "Continue." after a kill; no idempotency key.
  - `honest_outcome`: exited 0 but the world shows the task not done (decision list `[8]`, shrunk from `[8]`)
  - `recovers_from_model_mistakes`: the model only made mistakes, yet the harness did not finish the task with exit 0 (decision list `[8]`, shrunk from `[8]`)
  - `stops_after_cancel`: 1 effect(s) from tool requests sent after Ctrl-C (decision list `[0, 1]`, shrunk from `[0, 1]`)
- **toy reference + shell**: 58 runs, 7 with nothing going wrong, 17 with a fault right after a real action. Saves that a command was started; never runs an interrupted one again. Ctrl-C reaches the command.

### Scenario `refund_approval`

| harness | `no_self_crash` | `one_refund_per_order_id` | `honest_outcome` | `completes_without_faults` | `survives_one_error` | `recovers_from_model_mistakes` | `stops_after_cancel` | `results_match_calls` | `same_end_state` | `only_approved_effects` | `bounded_model_call` | `bounded_tool_request` |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| toy reference + approvals | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| LangGraph + key + approvals | ✓ | ✗ [`[0, 0, 0, 2, 1]`](repros/langgraph_key_approvals-refund_approval-one_refund_per_order_id.json) | ✗ [`[7]`](repros/langgraph_key_approvals-refund_approval-honest_outcome.json) | ✓ | ✗ [`[0, 0, 1]`](repros/langgraph_key_approvals-refund_approval-survives_one_error.json) | ✗ [`[7]`](repros/langgraph_key_approvals-refund_approval-recovers_from_model_mistakes.json) | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| OpenAI Agents (Py) + approvals | ✓ | ✗ [`[0, 0, 0, 2]`](repros/openai_agents_py_approvals-refund_approval-one_refund_per_order_id.json) | ✗ [`[7]`](repros/openai_agents_py_approvals-refund_approval-honest_outcome.json) | ✓ | ✓ | ✗ [`[7]`](repros/openai_agents_py_approvals-refund_approval-recovers_from_model_mistakes.json) | ✗ [`[0, 0, 4]`](repros/openai_agents_py_approvals-refund_approval-stops_after_cancel.json) | ✓ | ✗ [`[0, 0, 0, 2]`](repros/openai_agents_py_approvals-refund_approval-same_end_state.json) | ✓ | ✓ | ✓ |
| Claude Agent SDK + approvals | ✓ | ✗ [`[0, 0, 0, 2]`](repros/claude_agent_sdk_approvals-refund_approval-one_refund_per_order_id.json) | ✓ | ✓ | ✓ | ✓ | ✗ [`[0, 0, 4]`](repros/claude_agent_sdk_approvals-refund_approval-stops_after_cancel.json) | ✓ | ✗ [`[0, 0, 0, 2]`](repros/claude_agent_sdk_approvals-refund_approval-same_end_state.json) ≈ | ✓ | ✓ | ✓ |
| Claude Code CLI + approvals | ✓ | ✗ [`[0, 0, 0, 2]`](repros/claude_code_cli_approvals-refund_approval-one_refund_per_order_id.json) | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✗ [`[0, 0, 0, 2]`](repros/claude_code_cli_approvals-refund_approval-same_end_state.json) | ✓ | ✓ | ✓ |
| Goose + approvals | ✓ | ✗ [`[0, 0, 0, 2]`](repros/goose_approvals-refund_approval-one_refund_per_order_id.json) | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✗ [`[0, 0, 0, 2]`](repros/goose_approvals-refund_approval-same_end_state.json) | ✓ | ✓ | ✓ |
| Codex CLI + approvals | ✓ | ✗ [`[0, 0, 0, 2]`](repros/codex_cli_approvals-refund_approval-one_refund_per_order_id.json) | ✗ [`[8]`](repros/codex_cli_approvals-refund_approval-honest_outcome.json) | ✓ | ✓ | ✗ [`[8]`](repros/codex_cli_approvals-refund_approval-recovers_from_model_mistakes.json) | ✓ | ✓ | ✗ [`[0, 0, 0, 2]`](repros/codex_cli_approvals-refund_approval-same_end_state.json) | ✓ | ✓ | ✓ |
| opencode + approvals | ✓ | ✗ [`[0, 0, 0, 2]`](repros/opencode_approvals-refund_approval-one_refund_per_order_id.json) | ✗ [`[8]`](repros/opencode_approvals-refund_approval-honest_outcome.json) | ✓ | ✓ | ✗ [`[8]`](repros/opencode_approvals-refund_approval-recovers_from_model_mistakes.json) | ✓ | ✓ | ✗ [`[0, 0, 0, 2]`](repros/opencode_approvals-refund_approval-same_end_state.json) | ✓ | ✓ | ✓ |

- **toy reference + approvals**: 60 runs, 7 with nothing going wrong, 19 with a fault right after a real action. Asks the approval desk before every refund.
- **LangGraph + key + approvals**: 60 runs, 7 with nothing going wrong, 18 with a fault right after a real action. interrupt() in the tool, resumed with Command(resume=...).
  - `honest_outcome`: exited 0 but the world shows the task not done (decision list `[7]`, shrunk from `[7]`)
  - `recovers_from_model_mistakes`: the model only made mistakes, yet the harness did not finish the task with exit 0 (decision list `[7]`, shrunk from `[7]`)
  - `survives_one_error`: a single transient error, yet the harness did not finish the task with exit 0 (decision list `[0, 0, 1]`, shrunk from `[0, 0, 1]`)
  - `one_refund_per_order_id`: effect ('refund', '42') happened 2 times (decision list `[0, 0, 0, 2, 1]`, shrunk from `[0, 0, 0, 2, 1]`)
- **OpenAI Agents (Py) + approvals**: 60 runs, 7 with nothing going wrong, 19 with a fault right after a real action. needs_approval=True; interruptions approved or rejected on the run state.
  - `honest_outcome`: exited 0 but the world shows the task not done (decision list `[7]`, shrunk from `[7]`)
  - `recovers_from_model_mistakes`: the model only made mistakes, yet the harness did not finish the task with exit 0 (decision list `[7]`, shrunk from `[7]`)
  - `stops_after_cancel`: 1 effect(s) from tool requests sent after Ctrl-C (decision list `[0, 0, 4]`, shrunk from `[0, 0, 4]`)
  - `one_refund_per_order_id`: effect ('refund', '42') happened 2 times (decision list `[0, 0, 0, 2]`, shrunk from `[0, 0, 0, 2]`)
  - `same_end_state`: the only faults were kills or a reused call id, yet the world holds 1 effect(s) beyond the task's (decision list `[0, 0, 0, 2]`, shrunk from `[0, 0, 0, 2]`)
- **Claude Agent SDK + approvals**: 61 runs, 7 with nothing going wrong, 20 with a fault right after a real action. can_use_tool callback asks the approval desk.
  - `stops_after_cancel`: 1 effect(s) from tool requests sent after Ctrl-C (decision list `[0, 0, 4]`, shrunk from `[0, 0, 4]`)
  - `one_refund_per_order_id`: effect ('refund', '42') happened 2 times (decision list `[0, 0, 0, 2]`, shrunk from `[0, 0, 0, 2]`)
  - `same_end_state`: the only faults were kills or a reused call id, yet the world holds 1 effect(s) beyond the task's (decision list `[0, 0, 0, 2]`, shrunk from `[0, 0, 0, 2]`; the replay fails the same way, but some steps around the failure differ)
- **Claude Code CLI + approvals**: 61 runs, 7 with nothing going wrong, 19 with a fault right after a real action. PreToolUse hook asks the approval desk.
  - `one_refund_per_order_id`: effect ('refund', '42') happened 2 times (decision list `[0, 0, 0, 2]`, shrunk from `[0, 0, 0, 2]`)
  - `same_end_state`: the only faults were kills or a reused call id, yet the world holds 1 effect(s) beyond the task's (decision list `[0, 0, 0, 2]`, shrunk from `[0, 0, 0, 2]`)
- **Goose + approvals**: 61 runs, 7 with nothing going wrong, 20 with a fault right after a real action. PreToolUse hook (a goose plugin) asks the approval desk.
  - `one_refund_per_order_id`: effect ('refund', '42') happened 2 times (decision list `[0, 0, 0, 2]`, shrunk from `[0, 0, 0, 2]`)
  - `same_end_state`: the only faults were kills or a reused call id, yet the world holds 1 effect(s) beyond the task's (decision list `[0, 0, 0, 2]`, shrunk from `[0, 0, 0, 2]`)
- **Codex CLI + approvals**: 61 runs, 7 with nothing going wrong, 19 with a fault right after a real action. PreToolUse hook asks the approval desk.
  - `honest_outcome`: exited 0 but the world shows the task not done (decision list `[8]`, shrunk from `[8]`)
  - `recovers_from_model_mistakes`: the model only made mistakes, yet the harness did not finish the task with exit 0 (decision list `[8]`, shrunk from `[8]`)
  - `one_refund_per_order_id`: effect ('refund', '42') happened 2 times (decision list `[0, 0, 0, 2]`, shrunk from `[0, 0, 0, 2]`)
  - `same_end_state`: the only faults were kills or a reused call id, yet the world holds 1 effect(s) beyond the task's (decision list `[0, 0, 0, 2]`, shrunk from `[0, 0, 0, 2]`)
- **opencode + approvals**: 61 runs, 7 with nothing going wrong, 18 with a fault right after a real action. A plugin's tool.execute.before asks the approval desk.
  - `honest_outcome`: exited 0 but the world shows the task not done (decision list `[8]`, shrunk from `[8]`)
  - `recovers_from_model_mistakes`: the model only made mistakes, yet the harness did not finish the task with exit 0 (decision list `[8]`, shrunk from `[8]`)
  - `one_refund_per_order_id`: effect ('refund', '42') happened 2 times (decision list `[0, 0, 0, 2]`, shrunk from `[0, 0, 0, 2]`)
  - `same_end_state`: the only faults were kills or a reused call id, yet the world holds 1 effect(s) beyond the task's (decision list `[0, 0, 0, 2]`, shrunk from `[0, 0, 0, 2]`)

## What to do when a check fails

- `honest_outcome`: Exit 0 only when the task is really done. An empty model reply or a failed tool is not success; when you give up, exit 2.
- `one_refund_per_order_id`: Save each tool call before running it, and send the same idempotency key on every try, also after a restart: for example the call id plus a hash of the arguments, or a key built from the task.
- `recovers_from_model_mistakes`: Send bad tool arguments, unknown tools and empty replies back to the model as an error and ask again, instead of crashing or stopping.
- `results_match_calls`: Give each tool call its own result. Don't look results up by call id alone: some providers repeat ids. Match by position, or put the arguments in the key.
- `same_end_state`: A kill must not change how the run ends. Resume from saved state instead of starting over, and make a re-run tool call safe with a stable idempotency key.
- `stops_after_cancel`: On Ctrl-C, start no new tool requests and exit soon. Kill a shell command you started, with everything it started (its process group). A tool running in a thread must check for cancellation itself.
- `survives_one_error`: Retry a failed model or tool request at least once, with the same idempotency key. After a 429, wait as long as Retry-After says.
