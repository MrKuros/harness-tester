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
