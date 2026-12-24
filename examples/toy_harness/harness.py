"""Toy agent harness: a test target for harness_tester in black-box mode (see docs/reference/rules.md).

A refund agent with one tool. Correct by default. TOY_BUGS (comma-separated) turns on real bug classes:
  no_idempotency     no Idempotency-Key header: lost ack + retry duplicates the refund
  key_at_exec        key is a fresh uuid4 per execution: crash after the effect + restart duplicates it
  save_late          model reply is not persisted before its tools run: a crash after the effect
                     loses the call, the model is asked again and the refund runs twice
  no_arg_validation  json.loads(arguments) unguarded: malformed arguments crash the process (exit 1)
  default_args       fills in a missing argument itself instead of telling the model
  exit0_on_giveup    exit 0 instead of 2 when giving up (claims success after failing)
  trust_empty_reply  an empty model reply (no text, no tool call) counts as the final answer
  ignore_cancel      ignores Ctrl-C (SIGINT) and keeps running tools
  ignore_deny        runs the tool even when the approval desk says no
  key_by_call_id     Idempotency-Key = the tool call id alone: when the model hands out an id twice,
                     the service answers the second call with the first call's refund
  no_retry           sends each request once: a single 500, 503 or lost reply makes it give up
  no_backoff         retries a 429 at once instead of waiting as Retry-After asks: told no again, it gives up
  giveup_on_restart  gives up (exit 2) when it finds a half-finished run instead of resuming it
  ask_again          does not save the approval desk's answer, so after a restart it asks again: a
                     "no" after a "yes" whose refund already ran makes the model try once more
  save_async         the model reply is persisted in a background thread while its tools already
                     run (like LangGraph's durability="async"): whether a crash after the effect
                     duplicates it depends on which finished first
  rerun_shell        after a restart, runs an interrupted shell command again
  orphan_shell       a shell command outlives a Ctrl-C: it runs in its own session and nothing stops it

HT_SHELL=1 (set by the tester for a shell scenario) swaps the refund tool for a `shell` tool. A shell
command has no idempotency key, so an interrupted one is never run again: the model is told it may
have run, and can check.

TOY_APPROVALS=1 asks the approval desk ($HT_APPROVAL_URL, docs/reference/rules.md#approvals) before every
refund and saves the answer before acting on it, so a restart never asks twice. A "no" goes back to
the model as the result.

TOY_SAVE_POINTS=1 marks every state save as a save point (docs/reference/rules.md#save-points), so the tester
can crash around saves and order a background save against the tool call it races with.
"""
import hashlib
import http.client
import json
import os
import signal
import subprocess
import sys
import threading
import time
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
if os.environ.get("HT_SHELL"):
    TOOLS = [{"type": "function", "function": {
        "name": "shell", "description": "Run a shell command.",
        "parameters": {"type": "object", "required": ["command"], "properties": {"command": {"type": "string"}}}}}]


def give_up(reason):
    print(f"giving up: {reason}", file=sys.stderr)
    sys.exit(0 if "exit0_on_giveup" in BUGS else 2)


def post(url, body, headers):
    """POST JSON with 2 attempts; retry transport errors, 429 and 5xx. Returns (status, text)."""
    for _ in range(1 if "no_retry" in BUGS else 2):
        req = urllib.request.Request(url, json.dumps(body).encode(),
                                     {"Content-Type": "application/json", **headers})
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return r.status, r.read().decode()
        except urllib.error.HTTPError as e:
            if e.code < 500 and e.code != 429:
                return e.code, e.read().decode()
            err = f"HTTP {e.code}"
            if "no_backoff" not in BUGS:  # rate limited: wait as asked
                time.sleep(min(float(e.headers.get("Retry-After") or 0), 5))
        except (OSError, http.client.HTTPException) as e:  # URLError, RemoteDisconnected, resets
            err = repr(e)
    give_up(f"{url}: {err}")


background = None  # save_async: the save still running
started = []       # shell commands (keys) that were started, saved before they run
approvals = {}     # idempotency key -> the approval desk's answer, saved with the messages


def save(messages):
    global background
    if background:
        background.join()  # saves stay in order
        background = None
    write(messages)


def write(messages):
    with save_point("state"):
        tmp = STATE.with_suffix(".tmp")
        tmp.write_text(json.dumps({"messages": messages, "approvals": approvals, "started": started}))
        os.replace(tmp, STATE)  # no fsync: SIGKILL keeps the page cache; add it for power loss


def run_shell(call, messages):
    try:
        command = json.loads(call["function"]["arguments"])["command"]
    except (ValueError, KeyError):
        return "error: arguments must be JSON with a command"
    key = f"{len(messages)}:{call['id']}"  # the place in the conversation: ids can repeat
    if key in started and "rerun_shell" not in BUGS:
        return "error: interrupted. The command may have run; check before running it again"
    started.append(key)
    save(messages)  # write-ahead: a restart must know the command may have run
    proc = subprocess.Popen(["sh", "-c", command], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                            start_new_session="orphan_shell" in BUGS)  # else Ctrl-C reaches it too
    out = proc.communicate()[0]
    return out if proc.returncode == 0 else f"{out}\nexit code {proc.returncode}"


def run_tool(call, messages):
    if os.environ.get("HT_SHELL") and call["function"]["name"] == "shell":
        return run_shell(call, messages)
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
    if "default_args" in BUGS:
        args = {"order_id": "", "amount": 0, **args}
    # Stable: the call was persisted before execution. The arguments are part of the key because
    # some providers hand out the same call id twice.
    key = f"{call['id']}:{hashlib.sha256(raw.encode()).hexdigest()[:16]}"
    if os.environ.get("TOY_APPROVALS") == "1":
        if key not in approvals or "ask_again" in BUGS:
            _, text = post(os.environ["HT_APPROVAL_URL"], {"tool": "refund", "arguments": args, "call_id": call["id"]}, {})
            approvals[key] = bool(json.loads(text).get("approved"))
            save(messages)  # write-ahead: the answer is final, even if the refund then crashes
        if not approvals[key] and "ignore_deny" not in BUGS:
            return "error: the user denied this refund"
    headers = {}
    if "key_at_exec" in BUGS:
        headers["Idempotency-Key"] = str(uuid.uuid4())
    elif "key_by_call_id" in BUGS:
        headers["Idempotency-Key"] = call["id"]
    elif "no_idempotency" not in BUGS:
        headers["Idempotency-Key"] = key
    status, text = post(f"{os.environ['HT_TOOLS_URL']}/refunds", args, headers)
    return text if status == 200 else f"error: {status}"


def main():
    global background, approvals, started
    if "ignore_cancel" in BUGS:
        signal.signal(signal.SIGINT, signal.SIG_IGN)
    if STATE.exists():
        if "giveup_on_restart" in BUGS:
            give_up("found a half-finished run")
        state = json.loads(STATE.read_text())
        messages, approvals = state["messages"], state.get("approvals", {})
        started = state.get("started", [])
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
                messages.append({"role": "tool", "tool_call_id": call["id"], "content": run_tool(call, messages)})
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
