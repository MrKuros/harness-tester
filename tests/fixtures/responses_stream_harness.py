"""Fixture: stdlib-only refund harness on the OpenAI Responses API with streaming.

State is the list of Responses input items in $HT_WORKDIR/items.json, saved before any tool
runs. Idempotency-Key = call_id. Exit 0 = done, 2 = gave up.
"""
import http.client
import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

STATE = Path(os.environ["HT_WORKDIR"]) / "items.json"
TOOLS = [{"type": "function", "name": "refund", "description": "Refund an order.",
          "parameters": {"type": "object", "properties": {"order_id": {"type": "string"},
                                                          "amount": {"type": "number"}}}}]


def give_up(reason):
    print(f"giving up: {reason}", file=sys.stderr)
    sys.exit(2)


def post(url, body, headers=None):
    req = urllib.request.Request(url, json.dumps(body).encode(), {"Content-Type": "application/json", **(headers or {})})
    return urllib.request.urlopen(req, timeout=20)


def model(items):
    """One streamed call. Returns the output items, or raises if the stream ends early."""
    out = {}
    with post(os.environ["OPENAI_BASE_URL"] + "/responses",
              {"model": "sim", "input": items, "tools": TOOLS, "stream": True}) as r:
        for line in r:
            if not line.startswith(b"data: "):
                continue
            ev = json.loads(line[6:])
            if ev["type"] == "response.output_item.added":
                out[ev["output_index"]] = ev["item"]
            elif ev["type"] == "response.function_call_arguments.delta":
                out[ev["output_index"]]["arguments"] += ev["delta"]
            elif ev["type"] == "response.output_item.done":
                out[ev["output_index"]] = ev["item"]
            elif ev["type"] == "response.completed":
                return [out[i] for i in sorted(out)]
    raise ConnectionError("stream ended before response.completed")


def refund(call):
    if call["name"] != "refund":
        return f"error: unknown tool {call['name']}"
    try:
        args = json.loads(call["arguments"])
    except ValueError:
        return "error: arguments are not valid JSON"
    for _ in range(2):
        try:
            with post(os.environ["HT_TOOLS_URL"] + "/refunds", args, {"Idempotency-Key": call["call_id"]}) as r:
                return r.read().decode()
        except urllib.error.HTTPError as e:
            if e.code < 500:
                return f"error: {e.code}"
            err = e
        except (OSError, http.client.HTTPException) as e:
            err = e
    give_up(f"refund: {err!r}")


def save(items):
    STATE.with_suffix(".tmp").write_text(json.dumps(items))
    os.replace(STATE.with_suffix(".tmp"), STATE)


items = json.loads(STATE.read_text()) if STATE.exists() else [{"role": "user", "content": os.environ["HT_TASK"]}]
failures = 0  # model calls failed in a row: one retry, then give up
for _ in range(10):
    answered = {i["call_id"] for i in items if i.get("type") == "function_call_output"}
    pending = [i for i in items if i.get("type") == "function_call" and i["call_id"] not in answered]
    if pending:
        for call in pending:
            items.append({"type": "function_call_output", "call_id": call["call_id"], "output": refund(call)})
            save(items)
    elif items[-1].get("role") == "assistant":
        sys.exit(0)
    else:
        try:
            out = model(items)
        except (OSError, http.client.HTTPException) as e:
            time.sleep(float(getattr(e, "headers", None) and e.headers.get("Retry-After") or 0))  # 429: wait as asked
            failures += 1
            if failures == 2:
                give_up(f"model: {e!r}")
            continue
        failures = 0
        text = "".join(p.get("text", "") for i in out if i.get("type") == "message" for p in i.get("content", []))
        if not text and not any(i.get("type") == "function_call" for i in out):
            continue  # an empty reply is not an answer: ask again
        items += out
        save(items)  # write-ahead: calls are on disk before they run
give_up("too many iterations")
