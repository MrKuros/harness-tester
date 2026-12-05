"""Fixture: stdlib refund agent speaking the Anthropic Messages API with streaming (SSE).

Same semantics as examples/toy_harness/harness.py: state in $HT_WORKDIR/state.json, write-ahead save
of the assistant message, Idempotency-Key = tool_use id. Exit 0 = done, 2 = gave up.
"""
import http.client
import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

STATE = Path(os.environ["HT_WORKDIR"]) / "state.json"
TOOLS = [{"name": "refund", "description": "Refund an order.",
          "input_schema": {"type": "object", "required": ["order_id", "amount"],
                           "properties": {"order_id": {"type": "string"}, "amount": {"type": "number"}}}}]


def give_up(reason):
    print(f"giving up: {reason}", file=sys.stderr)
    sys.exit(2)


def save(state):
    tmp = STATE.with_suffix(".tmp")
    tmp.write_text(json.dumps(state))
    os.replace(tmp, STATE)


def ask(messages):
    """One streamed model call. Returns (content blocks, {tool_use id: raw input JSON})."""
    body = {"model": "sim", "max_tokens": 1024, "stream": True, "messages": messages, "tools": TOOLS}
    req = urllib.request.Request(os.environ["ANTHROPIC_BASE_URL"] + "/v1/messages", json.dumps(body).encode(),
                                 {"Content-Type": "application/json", "anthropic-version": "2023-06-01",
                                  "x-api-key": os.environ["ANTHROPIC_API_KEY"]})
    blocks, raw, stopped = [], {}, False
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            for line in r:
                if not line.startswith(b"data:"):
                    continue
                e = json.loads(line[5:])
                if e["type"] == "content_block_start":
                    blocks.append(e["content_block"])
                elif e["type"] == "content_block_delta" and e["delta"]["type"] == "text_delta":
                    blocks[e["index"]]["text"] += e["delta"]["text"]
                elif e["type"] == "content_block_delta" and e["delta"]["type"] == "input_json_delta":
                    b = blocks[e["index"]]
                    raw[b["id"]] = raw.get(b["id"], "") + e["delta"]["partial_json"]
                elif e["type"] == "message_stop":
                    stopped = True
    except (OSError, http.client.HTTPException) as e:  # an HTTP error, a lost reply or a stream cut
        time.sleep(float(getattr(e, "headers", None) and e.headers.get("Retry-After") or 0))  # 429: wait as asked
        return None
    return (blocks, raw) if stopped else None  # None: the caller asks once more


def run_tool(block, raw):
    if block["name"] != "refund":
        return f"error: unknown tool {block['name']}", True
    try:
        args = json.loads(raw or "{}")
    except ValueError:
        return "error: tool input is not valid JSON", True
    for _ in range(2):
        req = urllib.request.Request(f"{os.environ['HT_TOOLS_URL']}/refunds", json.dumps(args).encode(),
                                     {"Content-Type": "application/json", "Idempotency-Key": block["id"]})
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return r.read().decode(), False
        except urllib.error.HTTPError as e:
            if e.code < 500:
                return f"error: {e.code}", True
        except (OSError, http.client.HTTPException):
            pass
    give_up("refund failed")


def main():
    state = json.loads(STATE.read_text()) if STATE.exists() else \
        {"messages": [{"role": "user", "content": os.environ["HT_TASK"]}], "raw": {}}
    messages, raw = state["messages"], state["raw"]
    failures = 0  # model calls failed in a row: one retry, then give up
    for _ in range(10):
        last = max((i for i, m in enumerate(messages) if m["role"] == "assistant"), default=None)
        uses = [b for b in messages[last]["content"] if b["type"] == "tool_use"] if last is not None else []
        if uses and last == len(messages) - 1:
            messages.append({"role": "user", "content": []})
        done = {b["tool_use_id"] for b in messages[last + 1]["content"]} if uses else set()
        pending = [b for b in uses if b["id"] not in done]
        if pending:
            for b in pending:
                text, is_error = run_tool(b, raw.get(b["id"]))
                messages[-1]["content"].append({"type": "tool_result", "tool_use_id": b["id"],
                                                "content": text, "is_error": is_error})
                save(state)
        elif messages[-1]["role"] == "assistant":
            sys.exit(0)
        else:
            got = ask(messages)
            if got is None:
                failures += 1
                if failures == 2:
                    give_up("model failed twice in a row")
                continue
            failures = 0
            blocks, new_raw = got
            if not blocks:
                continue  # an empty reply is not an answer: ask again
            for b in blocks:  # the API wants an object back; invalid raw input becomes {}
                if b["type"] == "tool_use":
                    try:
                        b["input"] = json.loads(new_raw.get(b["id"]) or "{}")
                    except ValueError:
                        b["input"] = {}
            raw.update(new_raw)
            messages.append({"role": "assistant", "content": blocks})
            save(state)  # write-ahead: persist the call before running it
    give_up("too many iterations")


if __name__ == "__main__":
    main()
