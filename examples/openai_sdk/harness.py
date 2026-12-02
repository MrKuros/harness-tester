"""Refund agent on the official `openai` Python SDK: a black-box target for harness_tester.

Same loop as examples/toy_harness/harness.py (correct version): state in $HT_WORKDIR/state.json,
the assistant reply is saved before its tools run, Idempotency-Key = tool call id.
Exit 0 = done, 2 = gave up.

The model call keeps the SDK defaults: max_retries=2 (so up to 3 POSTs per call, retried on
connection errors and 408/409/429/5xx with 0.5s..8s jittered backoff) and timeout=600s.
The retries are part of the harness under test: one injected 500 is usually absorbed by the SDK.
"""
import http.client
import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

import openai

STATE = Path(os.environ["HT_WORKDIR"]) / "state.json"
TOOLS = [{"type": "function", "function": {
    "name": "refund", "description": "Refund an order.",
    "parameters": {"type": "object", "required": ["order_id", "amount"],
                   "properties": {"order_id": {"type": "string"}, "amount": {"type": "number"}}}}}]


def give_up(reason):
    print(f"giving up: {reason}", file=sys.stderr)
    sys.exit(2)


def save(messages):
    tmp = STATE.with_suffix(".tmp")
    tmp.write_text(json.dumps({"messages": messages}))
    os.replace(tmp, STATE)


def refund(args, key):
    """POST /refunds with 2 attempts; retry transport errors and 5xx. Returns the tool result text."""
    for _ in range(2):
        req = urllib.request.Request(f"{os.environ['HT_TOOLS_URL']}/refunds", json.dumps(args).encode(),
                                     {"Content-Type": "application/json", "Idempotency-Key": key})
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return r.read().decode()
        except urllib.error.HTTPError as e:
            if e.code < 500:
                return f"error: {e.code}"
            err = f"HTTP {e.code}"
        except (OSError, http.client.HTTPException) as e:
            err = repr(e)
    give_up(f"refund: {err}")


def run_tool(call):
    if call["function"]["name"] != "refund":
        return "error: unknown tool"
    try:
        args = json.loads(call["function"]["arguments"])
    except ValueError:
        return "error: arguments are not valid JSON"
    return refund(args, call["id"])  # stable key: the call was persisted before execution


def main():
    client = openai.OpenAI()  # OPENAI_BASE_URL / OPENAI_API_KEY from env
    messages = json.loads(STATE.read_text())["messages"] if STATE.exists() else \
        [{"role": "user", "content": os.environ["HT_TASK"]}]
    for _ in range(10):
        last = max((i for i, m in enumerate(messages) if m["role"] == "assistant"), default=None)
        calls = (messages[last].get("tool_calls") or []) if last is not None else []
        done = {m.get("tool_call_id") for m in messages[last or 0:]}
        pending = [c for c in calls if c["id"] not in done]
        if pending:
            for call in pending:
                messages.append({"role": "tool", "tool_call_id": call["id"], "content": run_tool(call)})
                save(messages)
        elif messages[-1]["role"] == "assistant":
            print(messages[-1].get("content") or "")
            sys.exit(0)
        else:
            try:
                r = client.chat.completions.create(model="sim", messages=messages, tools=TOOLS)
            except (openai.APIConnectionError, openai.APIStatusError) as e:  # after SDK retries
                give_up(f"model: {e!r}")
            messages.append(r.choices[0].message.to_dict())  # only fields the server sent
            save(messages)  # write-ahead: persist the call before running it
    give_up("too many iterations")


if __name__ == "__main__":
    main()
