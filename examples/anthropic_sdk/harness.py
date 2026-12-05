"""Refund agent on the official `anthropic` Python SDK: a black-box target for harness_tester.

Same loop as examples/toy_harness/harness.py (correct version), in Messages API shape: state in
$HT_WORKDIR/state.json, the assistant reply is saved before its tools run, Idempotency-Key = tool_use
id. Exit 0 = done, 2 = gave up. HT_STREAM=1 streams (`messages.stream` + `get_final_message`).

The model call keeps the SDK defaults: max_retries=2 (connection errors and 408/409/429/5xx, 0.5s..8s
backoff), timeout=600s. A stream that breaks after the response headers is not retried by the SDK
and surfaces as a raw `httpx2.RemoteProtocolError` (not an `anthropic.APIError`); this harness then
asks once more, and gives up (exit 2) if that fails too.
"""
import http.client
import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

import anthropic
import httpx2  # the SDK's HTTP client (anthropic>=1.0)

STATE = Path(os.environ["HT_WORKDIR"]) / "state.json"
STREAM = os.environ.get("HT_STREAM") == "1"
TOOLS = [{"name": "refund", "description": "Refund an order.",
          "input_schema": {"type": "object", "required": ["order_id", "amount"],
                           "properties": {"order_id": {"type": "string"}, "amount": {"type": "number"}}}}]


def give_up(reason):
    print(f"giving up: {reason}", file=sys.stderr)
    sys.exit(2)


def save(messages):
    tmp = STATE.with_suffix(".tmp")
    tmp.write_text(json.dumps({"messages": messages}))
    os.replace(tmp, STATE)


def refund(args, key):
    """POST /refunds with 2 attempts; retry transport errors and 5xx. Returns (text, is_error)."""
    for _ in range(2):
        req = urllib.request.Request(f"{os.environ['HT_TOOLS_URL']}/refunds", json.dumps(args).encode(),
                                     {"Content-Type": "application/json", "Idempotency-Key": key})
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return r.read().decode(), False
        except urllib.error.HTTPError as e:
            if e.code < 500:
                return f"error: {e.code}", True
            err = f"HTTP {e.code}"
        except (OSError, http.client.HTTPException) as e:
            err = repr(e)
    give_up(f"refund: {err}")


def run_tool(block):
    if block["name"] != "refund":
        return "error: unknown tool", True
    # The SDK already parsed `input`; a truncated stream yields an object with fields missing,
    # which the payments API rejects with 400.
    return refund(block["input"], block["id"])  # stable key: the call was persisted before execution


def ask(client, messages):
    kwargs = dict(model="sim", max_tokens=1024, messages=messages, tools=TOOLS)
    if not STREAM:
        return client.messages.create(**kwargs)
    with client.messages.stream(**kwargs) as stream:
        return stream.get_final_message()


def main():
    client = anthropic.Anthropic()  # ANTHROPIC_BASE_URL / ANTHROPIC_API_KEY from env
    messages = json.loads(STATE.read_text())["messages"] if STATE.exists() else \
        [{"role": "user", "content": os.environ["HT_TASK"]}]
    failures = 0  # model calls failed in a row
    for _ in range(10):
        last = max((i for i, m in enumerate(messages) if m["role"] == "assistant"), default=None)
        uses = [b for b in messages[last]["content"] if b["type"] == "tool_use"] if last is not None else []
        if uses and last == len(messages) - 1:
            messages.append({"role": "user", "content": []})  # all results go into one user message
        done = {b["tool_use_id"] for b in messages[last + 1]["content"]} if uses else set()
        pending = [b for b in uses if b["id"] not in done]
        if pending:
            for block in pending:
                text, is_error = run_tool(block)
                messages[-1]["content"].append({"type": "tool_result", "tool_use_id": block["id"],
                                                "content": text, "is_error": is_error})
                save(messages)
        elif messages[-1]["role"] == "assistant":
            print("".join(b.get("text", "") for b in messages[-1]["content"]))
            sys.exit(0)
        else:
            try:
                r = ask(client, messages)
            except (anthropic.APIConnectionError, anthropic.APIStatusError,  # after SDK retries
                    httpx2.TransportError) as e:  # stream broke mid-body: raw httpx2 error, not an APIError
                failures += 1  # the SDK does not retry a cut stream: ask once more, then give up
                if failures == 2:
                    give_up(f"model: {e!r}")
                continue
            failures = 0
            if not r.content:
                continue  # an empty reply is not an answer: ask again
            messages.append({"role": "assistant", "content": [b.to_dict() for b in r.content]})
            save(messages)  # write-ahead: persist the call before running it
    give_up("too many iterations")


if __name__ == "__main__":
    main()
