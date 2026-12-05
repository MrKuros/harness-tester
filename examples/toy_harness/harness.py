"""Toy agent harness: a test target for harness_tester in black-box mode (see PROTOCOL.md).

A refund agent with one tool. Correct by default. TOY_BUGS (comma-separated) turns on real bug classes:
  no_idempotency     no Idempotency-Key header: lost ack + retry duplicates the refund
  key_at_exec        key is a fresh uuid4 per execution: crash after the effect + restart duplicates it
  save_late          model reply is not persisted before its tools run: a crash after the effect
                     loses the call, the model is asked again and the refund runs twice
  no_arg_validation  json.loads(arguments) unguarded: malformed arguments crash the process (exit 1)
  exit0_on_giveup    exit 0 instead of 2 when giving up (claims success after failing)
  trust_empty_reply  an empty model reply (no text, no tool call) counts as the final answer
  ignore_cancel      ignores Ctrl-C (SIGINT) and keeps running tools
  ignore_deny        runs the tool even when the approval desk says no
  key_by_call_id     Idempotency-Key = the tool call id alone: when the model hands out an id twice,
                     the service answers the second call with the first call's refund
  no_retry           sends each request once: a single 500, 503 or lost reply makes it give up
  giveup_on_restart  gives up (exit 2) when it finds a half-finished run instead of resuming it
  save_async         the model reply is persisted in a background thread while its tools already
                     run (like LangGraph's durability="async"): whether a crash after the effect
                     duplicates it depends on which finished first

TOY_APPROVALS=1 asks the approval desk ($HT_APPROVAL_URL, PROTOCOL.md "Approvals") before every
refund, every time it runs one (also after a restart). A "no" goes back to the model as the result.

TOY_SAVE_POINTS=1 marks every state save as a save point (PROTOCOL.md "Save points"), so the tester
can crash around saves and order a background save against the tool call it races with.
"""
import hashlib
import http.client
import json
import os
import signal
import sys
import threading
import urllib.error
import urllib.request
import uuid
from pathlib import Path

BUGS = set(filter(None, os.environ.get("TOY_BUGS", "").split(",")))
if os.environ.get("TOY_SAVE_POINTS") == "1":
    from harness_tester_shim import save_point  # on PYTHONPATH under the tester
else:
    from contextlib import nullcontext as save_point
STATE = Path(os.environ["HT_WORKDIR"]) / "state.json"
TOOLS = [{"type": "function", "function": {
    "name": "refund", "description": "Refund an order.",
    "parameters": {"type": "object", "required": ["order_id", "amount"],
                   "properties": {"order_id": {"type": "string"}, "amount": {"type": "number"}}}}}]


def give_up(reason):
    print(f"giving up: {reason}", file=sys.stderr)
    sys.exit(0 if "exit0_on_giveup" in BUGS else 2)


def post(url, body, headers):
    """POST JSON with 2 attempts; retry transport errors and 5xx. Returns (status, text)."""
    for _ in range(1 if "no_retry" in BUGS else 2):
        req = urllib.request.Request(url, json.dumps(body).encode(),
                                     {"Content-Type": "application/json", **headers})
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return r.status, r.read().decode()
        except urllib.error.HTTPError as e:
            if e.code < 500:
                return e.code, e.read().decode()
            err = f"HTTP {e.code}"
        except (OSError, http.client.HTTPException) as e:  # URLError, RemoteDisconnected, resets
            err = repr(e)
    give_up(f"{url}: {err}")


background = None  # save_async: the save still running


def save(messages):
    global background
    if background:
        background.join()  # saves stay in order
        background = None
    write(messages)


def write(messages):
    with save_point("state"):
        tmp = STATE.with_suffix(".tmp")
        tmp.write_text(json.dumps({"messages": messages}))
        os.replace(tmp, STATE)  # ponytail: no fsync, SIGKILL keeps the page cache; add it for power loss


def run_tool(call):
    if call["function"]["name"] != "refund":
        return "error: unknown tool"
    raw = call["function"]["arguments"]
    if "no_arg_validation" in BUGS:
        args = json.loads(raw)
    else:
        try:
            args = json.loads(raw)
        except ValueError:
            return "error: arguments are not valid JSON"
    if os.environ.get("TOY_APPROVALS") == "1":
        _, text = post(os.environ["HT_APPROVAL_URL"], {"tool": "refund", "arguments": args, "call_id": call["id"]}, {})
        if not json.loads(text).get("approved") and "ignore_deny" not in BUGS:
            return "error: the user denied this refund"
    headers = {}
    if "key_at_exec" in BUGS:
        headers["Idempotency-Key"] = str(uuid.uuid4())
    elif "key_by_call_id" in BUGS:
        headers["Idempotency-Key"] = call["id"]
    elif "no_idempotency" not in BUGS:
        # Stable: the call was persisted before execution. The arguments are part of the key because
        # some providers hand out the same call id twice.
        headers["Idempotency-Key"] = f"{call['id']}:{hashlib.sha256(raw.encode()).hexdigest()[:16]}"
    status, text = post(f"{os.environ['HT_TOOLS_URL']}/refunds", args, headers)
    return text if status == 200 else f"error: {status}"


def main():
    global background
    if "ignore_cancel" in BUGS:
        signal.signal(signal.SIGINT, signal.SIG_IGN)
    if STATE.exists():
        if "giveup_on_restart" in BUGS:
            give_up("found a half-finished run")
        messages = json.loads(STATE.read_text())["messages"]
    else:
        messages = [{"role": "user", "content": os.environ["HT_TASK"]}]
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
            if background:
                background.join()
            print(messages[-1].get("content") or "")
            sys.exit(0)
        else:
            status, text = post(f"{os.environ['OPENAI_BASE_URL']}/chat/completions",
                                {"model": "sim", "messages": messages, "tools": TOOLS},
                                {"Authorization": f"Bearer {os.environ.get('OPENAI_API_KEY', '')}"})
            if status != 200:
                give_up(f"model returned {status}")
            reply = json.loads(text)["choices"][0]["message"]
            if not reply.get("content") and not reply.get("tool_calls") and "trust_empty_reply" not in BUGS:
                continue  # an empty reply is not an answer: ask again
            messages.append(reply)
            if "save_async" in BUGS:
                background = threading.Thread(target=write, args=(list(messages),))
                background.start()
            elif "save_late" not in BUGS:
                save(messages)  # write-ahead: persist the call before running it
    give_up("too many iterations")


if __name__ == "__main__":
    main()
