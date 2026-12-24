# Test your program

After this page, the tester can run your own program. The options and the code call your program a *harness*.

## 1. Connect it

The tester starts your program with these environment variables:

| Variable | What to do with it |
| --- | --- |
| `HT_TASK` | Use it as the first user message |
| `HT_WORKDIR` | Save everything you need after a restart in this folder |
| `OPENAI_BASE_URL` or `ANTHROPIC_BASE_URL` | Send model requests here. The official SDKs do it by themselves |
| `HT_TOOLS_URL` | Send tool requests here |

The built-in test has one tool, `refund`, with `order_id` (text) and `amount` (number). Offer it to the model, and run it with `POST $HT_TOOLS_URL/refunds`. To test your own tools, [make your own test](make-your-own-test.md).

Keep your real address as the default, so the same code works in both places:

```python
url = os.environ.get("HT_TOOLS_URL", "https://api.example.com") + "/refunds"
```

## 2. Follow the rules

- Exit with `0` when the task is done, `2` when you give up.
- Save each model reply before you run its tools. The tester kills your program and starts it again.
- Send the same `Idempotency-Key` header each time you try the same tool call. It is a label that stops the service from doing the work twice. If your program tells the model about a failed request instead of giving up, [build the key from the task](reference/rules.md#calling-the-tools).
- Retry a failed request once. After error `429`, first wait as long as the `Retry-After` header says.
- Give the service's JSON reply to the model unchanged. The fake model asks again until it sees `"ok": true`, so a text like "Done" makes it repeat the call.
- If the model sends bad arguments (broken, or one missing) or an unknown tool, send it an error. If its reply is empty, ask again.

[All rules](reference/rules.md)

## 3. Run it

```sh
harness-tester explore -- python3 agent.py
harness-tester explore -- node agent.mjs
```

Everything after `--` starts your program. Set variables with `env`: `-- env MODE=test python3 agent.py`. If your program has its own names for the tester's variables, use `sh -c` with single quotes:

```sh
harness-tester explore -- sh -c 'SHOP_URL=$HT_TOOLS_URL exec python3 agent.py "$HT_TASK"'
```

 Pass secrets through your shell instead, because a failing command is saved in `repro.json`.

- Your program uses a fixed port or a shared file: add `--jobs 1`.
- It saves in the background: add `--model-delay 0.3`. The fake model replies at once, a real one does not.

It failed? [Understand a failure](understand-a-failure.md).

## A complete program in Python

[examples/minimal/agent.py](https://github.com/MrKuros/harness-tester/blob/main/examples/minimal/agent.py), no packages:

```python
"""A refund agent that passes the tester. Standard library only."""
import hashlib
import http.client
import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

SAVED = Path(os.environ["HT_WORKDIR"]) / "messages.json"
TOOLS = [{"type": "function", "function": {
    "name": "refund", "description": "Refund an order.",
    "parameters": {"type": "object", "required": ["order_id", "amount"],
                   "properties": {"order_id": {"type": "string"}, "amount": {"type": "number"}}}}}]


def post(url, body, headers={}):
    for _ in range(2):  # one retry
        try:
            request = urllib.request.Request(url, json.dumps(body).encode(), {"Content-Type": "application/json", **headers})
            with urllib.request.urlopen(request, timeout=10) as reply:
                return reply.read().decode()
        except urllib.error.HTTPError as e:
            if e.code == 400:  # we sent something wrong: a retry won't help
                return e.read().decode()
            time.sleep(float(e.headers.get("Retry-After") or 0))
        except (OSError, http.client.HTTPException):
            pass  # no reply
    sys.exit(2)  # give up


def run_tool(call):
    name, text = call["function"]["name"], call["function"]["arguments"]
    if name != "refund":
        return f"error: no tool named {name}"
    try:
        arguments = json.loads(text)
    except ValueError:
        return "error: the arguments are not valid JSON"
    # The same call always gets the same key, also after a restart.
    key = hashlib.sha256((call["id"] + text).encode()).hexdigest()
    return post(os.environ["HT_TOOLS_URL"] + "/refunds", arguments, {"Idempotency-Key": key})


def ask_model(messages):
    reply = post(os.environ["OPENAI_BASE_URL"] + "/chat/completions", {"model": "any", "messages": messages, "tools": TOOLS},
                 {"Authorization": "Bearer " + os.environ["OPENAI_API_KEY"]})
    return json.loads(reply)["choices"][0]["message"]


def save(messages):
    new = SAVED.with_suffix(".new")
    new.write_text(json.dumps(messages))
    new.replace(SAVED)  # a kill never leaves half a file


messages = json.loads(SAVED.read_text()) if SAVED.exists() else [{"role": "user", "content": os.environ["HT_TASK"]}]
for _ in range(20):
    last = max((i for i, m in enumerate(messages) if m["role"] == "assistant"), default=0)
    calls = messages[last].get("tool_calls") or []
    finished = len(messages) - last - 1  # tool results after the model's last reply
    if finished < len(calls):
        call = calls[finished]
        messages.append({"role": "tool", "tool_call_id": call["id"], "content": run_tool(call)})
    elif messages[-1]["role"] == "assistant":
        print(messages[-1]["content"])
        sys.exit(0)  # done
    else:
        reply = ask_model(messages)
        if not reply.get("content") and not reply.get("tool_calls"):
            continue  # an empty reply is not an answer: ask again
        messages.append(reply)
    save(messages)  # before the next step, so a restart continues here
sys.exit(2)
```

The same in JavaScript, without packages: [agent.mjs](https://github.com/MrKuros/harness-tester/blob/main/examples/minimal/agent.mjs) (Node 22 or newer).

## If your tools use MCP

MCP is a standard way to offer tools to AI programs. The tester has an MCP server at `HT_MCP_URL`, with the same tools. Connect your MCP client to it over "Streamable HTTP" instead of using `HT_TOOLS_URL`.

These parts of `agent.py` change (tested with `mcp` 2.3.0):

```python
import anyio
from mcp import Client


def mcp(method, *args, **options):
    async def once():
        async with Client(os.environ["HT_MCP_URL"]) as client:
            return await getattr(client, method)(*args, **options)
    for _ in range(2):  # a new client for the retry: the old one is dead after a lost reply
        try:
            return anyio.run(once)
        except Exception as e:
            print(f"{method}: {e!r}", file=sys.stderr)
    sys.exit(2)  # give up


TOOLS = [{"type": "function", "function": {"name": t.name, "description": t.description, "parameters": t.input_schema}}
         for t in mcp("list_tools").tools]

# In run_tool, instead of the last two lines:
    key = f"refund:{arguments.get('order_id')}:{arguments.get('amount')}"
    result = mcp("call_tool", name, arguments, meta={"idempotency_key": key})
    return result.content[0].text
```

- MCP has no header for the idempotency key. Send it as `idempotency_key` in the request's `_meta`.
- Here the key comes from the order, not from the model's call id. A retry can report an error although the first, lost try paid. The model then asks again with a new id, and a key made from that id would pay twice.
- With this key, a second refund of the same amount for the same order is never paid.

Complete MCP programs in [Python](https://github.com/MrKuros/harness-tester/blob/main/examples/mcp_harness/harness.py) and [JavaScript](https://github.com/MrKuros/harness-tester/blob/main/examples/mcp_harness/harness.mjs). [MCP details](reference/apis.md#mcp).
