"""Refund harness whose tools come from an MCP server, via the official `mcp` Python SDK (unmodified).

Same semantics as examples/toy_harness/harness.py: state in $HT_WORKDIR/state.json, the model's
reply is saved before its tools run, and the idempotency key is the tool call id plus a hash of the arguments, sent in
`params._meta.idempotency_key`. MCP_BUGS=no_idempotency leaves the key out.

Each MCP operation opens its own client: after a dropped connection the SDK's client is dead
(see README.md), so one client per call is the simple way to retry.
"""
import http.client
import hashlib
import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

import anyio
from mcp import Client

BUGS = set(filter(None, os.environ.get("MCP_BUGS", "").split(",")))
STATE = Path(os.environ["HT_WORKDIR"]) / "state.json"
MCP_URL = os.environ["HT_MCP_URL"]


def give_up(reason):
    print(f"giving up: {reason}", file=sys.stderr)
    sys.exit(2)


def mcp(op, *args, **kwargs):
    """One MCP operation with 2 attempts. Any exception means the outcome is unknown: retry."""
    for _ in range(2):
        try:
            return anyio.run(lambda: _mcp(op, *args, **kwargs))
        except Exception as e:  # dropped connection surfaces as an ExceptionGroup from the client
            err = repr(e)
    give_up(f"mcp {op}: {err}")


async def _mcp(op, *args, **kwargs):
    async with Client(MCP_URL) as client:
        return await getattr(client, op)(*args, **kwargs)


def post(url, body):
    """POST JSON with 2 attempts; retry transport errors, 429 and 5xx. Returns (status, text)."""
    for _ in range(2):
        req = urllib.request.Request(url, json.dumps(body).encode(), {"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return r.status, r.read().decode()
        except urllib.error.HTTPError as e:
            if e.code < 500 and e.code != 429:
                return e.code, e.read().decode()
            err = f"HTTP {e.code}"
            time.sleep(min(float(e.headers.get("Retry-After") or 0), 5))  # rate limited: wait as asked
        except (OSError, http.client.HTTPException) as e:
            err = repr(e)
    give_up(f"{url}: {err}")


def save(messages):
    tmp = STATE.with_suffix(".tmp")
    tmp.write_text(json.dumps({"messages": messages}))
    os.replace(tmp, STATE)


def run_tool(call, unknown):
    """`unknown`: a previous incarnation may already have run this call."""
    try:
        args = json.loads(call["function"]["arguments"])
    except ValueError:
        return "error: arguments are not valid JSON"
    # Call id + a hash of the arguments: some providers hand out the same call id twice.
    digest = hashlib.sha256(call["function"]["arguments"].encode()).hexdigest()[:16]
    meta = None if "no_idempotency" in BUGS else {"idempotency_key": f"{call['id']}:{digest}"}
    for _ in range(2):
        try:
            result = anyio.run(lambda: _mcp("call_tool", call["function"]["name"], args, meta=meta))
        except Exception:  # dropped connection: the refund may or may not have happened
            unknown = True
            continue
        text = "".join(c.text for c in result.content if c.type == "text")
        if not result.is_error:
            return text
        if not unknown:
            return f"error: {text}"
        # After a lost response or a restart, an error proves nothing: telling the model "failed"
        # makes it ask again under a new call id (a new key), which would refund twice.
    give_up("refund outcome unknown")


def main():
    tools = [{"type": "function", "function": {"name": t.name, "description": t.description or "",
                                               "parameters": t.input_schema}}
             for t in mcp("list_tools").tools]
    if STATE.exists():
        messages = json.loads(STATE.read_text())["messages"]
    else:
        messages = [{"role": "user", "content": os.environ["HT_TASK"]}]
    for step in range(10):
        last = max((i for i, m in enumerate(messages) if m["role"] == "assistant"), default=None)
        calls = (messages[last].get("tool_calls") or []) if last is not None else []
        # Results are appended in call order, so count them: a provider may give two calls one id.
        answered = sum(m["role"] == "tool" for m in messages[last + 1:]) if last is not None else 0
        pending = calls[answered:]
        if pending:
            for call in pending:
                known = call["function"]["name"] in {t["function"]["name"] for t in tools}
                content = run_tool(call, step == 0) if known else f"error: unknown tool {call['function']['name']}"
                messages.append({"role": "tool", "tool_call_id": call["id"], "content": content})
                save(messages)
        elif messages[-1]["role"] == "assistant":
            print(messages[-1].get("content") or "")
            sys.exit(0)
        else:
            status, text = post(f"{os.environ['OPENAI_BASE_URL']}/chat/completions",
                                {"model": "sim", "messages": messages, "tools": tools})
            if status != 200:
                give_up(f"model returned {status}")
            reply = json.loads(text)["choices"][0]["message"]
            if not reply.get("content") and not reply.get("tool_calls"):
                continue  # an empty reply is not an answer: ask again
            messages.append(reply)
            save(messages)  # write-ahead: persist the call before running it
    give_up("too many iterations")


if __name__ == "__main__":
    main()
