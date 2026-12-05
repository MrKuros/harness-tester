"""Refund agent on the official `openai` Python SDK: a black-box target for harness_tester.

Same loop as examples/toy_harness/harness.py (correct version): state in $HT_WORKDIR/state.json,
the assistant reply is saved before its tools run, Idempotency-Key = tool call id + a hash of the arguments.
Exit 0 = done, 2 = gave up.

The model call keeps the SDK defaults: max_retries=2 (so up to 3 POSTs per call, retried on
connection errors and 408/409/429/5xx with 0.5s..8s jittered backoff) and timeout=600s.
The retries are part of the harness under test: one injected 500 is usually absorbed by the SDK.
"""
import http.client
import hashlib
import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

import openai

STATE = Path(os.environ["HT_WORKDIR"]) / "state.json"
API = os.environ.get("OAI_API", "chat")  # chat | responses
STREAM = os.environ.get("OAI_STREAM") == "1"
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
    # Stable key: the call was persisted before execution. The arguments are part of it because
    # some providers hand out the same call id twice.
    raw = call["function"]["arguments"]
    return refund(args, f"{call['id']}:{hashlib.sha256(raw.encode()).hexdigest()[:16]}")


def chat_stream(client, messages):
    """create(stream=True), deltas accumulated by hand (the SDK's .stream() helper wants strict tools)."""
    msg, calls = {"role": "assistant", "content": None}, {}
    for chunk in client.chat.completions.create(model="sim", messages=messages, tools=TOOLS, stream=True):
        delta = chunk.choices[0].delta if chunk.choices else None
        if delta and delta.content:
            msg["content"] = (msg["content"] or "") + delta.content
        for d in (delta and delta.tool_calls) or []:
            c = calls.setdefault(d.index, {"id": d.id, "type": "function", "function": {"name": "", "arguments": ""}})
            c["function"]["name"] += d.function.name or ""
            c["function"]["arguments"] += d.function.arguments or ""
    if calls:
        msg["tool_calls"] = [calls[i] for i in sorted(calls)]
    return msg


def responses(client, messages):
    """Responses API. State stays in chat shape; it is converted to input items per call."""
    items = []
    for m in messages:
        if m["role"] == "tool":
            items.append({"type": "function_call_output", "call_id": m["tool_call_id"], "output": m["content"]})
            continue
        if m.get("content"):
            items.append({"role": m["role"], "content": m["content"]})
        items += [{"type": "function_call", "call_id": c["id"], "name": c["function"]["name"],
                   "arguments": c["function"]["arguments"]} for c in m.get("tool_calls") or []]
    kw = {"model": "sim", "input": items, "tools": [{"type": "function", **t["function"]} for t in TOOLS]}
    if STREAM:
        with client.responses.stream(**kw) as s:
            r = s.get_final_response()
    else:
        r = client.responses.create(**kw)
    msg = {"role": "assistant", "content": r.output_text or None}
    calls = [{"id": o.call_id, "type": "function", "function": {"name": o.name, "arguments": o.arguments}}
             for o in r.output if o.type == "function_call"]
    return {**msg, "tool_calls": calls} if calls else msg


def model(client, messages):
    if API == "responses":
        return responses(client, messages)
    if STREAM:
        return chat_stream(client, messages)
    r = client.chat.completions.create(model="sim", messages=messages, tools=TOOLS)
    return r.choices[0].message.to_dict()  # only fields the server sent


def main():
    client = openai.OpenAI()  # OPENAI_BASE_URL / OPENAI_API_KEY from env
    messages = json.loads(STATE.read_text())["messages"] if STATE.exists() else \
        [{"role": "user", "content": os.environ["HT_TASK"]}]
    failures = 0  # model calls failed in a row
    for _ in range(10):
        last = max((i for i, m in enumerate(messages) if m["role"] == "assistant"), default=None)
        calls = (messages[last].get("tool_calls") or []) if last is not None else []
        # Results are appended in call order, so count them: a provider may give two calls one id.
        answered = sum(m["role"] == "tool" for m in messages[last + 1:]) if last is not None else 0
        pending = calls[answered:]
        if pending:
            for call in pending:
                messages.append({"role": "tool", "tool_call_id": call["id"], "content": run_tool(call)})
                save(messages)
        elif messages[-1]["role"] == "assistant":
            print(messages[-1].get("content") or "")
            sys.exit(0)
        else:
            try:
                reply = model(client, messages)
            except (openai.APIConnectionError, openai.APIStatusError,  # after SDK retries
                    http.client.HTTPException, OSError) as e:  # a stream cut mid-body is not retried by the SDK
                failures += 1  # ask once more, then give up
                if failures == 2:
                    give_up(f"model: {e!r}")
                continue
            failures = 0
            if not reply.get("content") and not reply.get("tool_calls"):
                continue  # an empty reply is not an answer: ask again
            messages.append(reply)
            save(messages)  # write-ahead: persist the call before running it
    give_up("too many iterations")


if __name__ == "__main__":
    main()
