"""Refund agent on the OpenAI Agents SDK (`pip install openai-agents`): a black-box target.

Uses the framework's own pieces: Runner (Responses API by default), a function tool, and an
SQLiteSession in $HT_WORKDIR for persistence across kills. Idempotency-Key = tool call id.
AGENTS_STREAM=1 uses Runner.run_streamed. Exit 0 = done, 2 = gave up.
AGENTS_TOOL_ERRORS=default: the tool tries once and raises on a 5xx or transport error, so the SDK's
default failure_error_function turns the exception into the tool result (upstream issue #5573).
AGENTS_KEY=0 sends no Idempotency-Key.
AGENTS_SAVE_POINTS=1 makes every session write a save point (docs/reference/rules.md#save-points).
AGENTS_APPROVALS=1: the tool has needs_approval=True. Each interruption goes to the tester's approval
desk ($HT_APPROVAL_URL, docs/reference/rules.md#approvals); the run state is approved or rejected and resumed.
AGENTS_TOOL_NOT_FOUND=return_error_to_model: an unknown tool name goes back to the model instead of
ending the run (RunConfig.tool_not_found_behavior; the default is "raise_error").
"""
import asyncio
import json
import os
import sys
import urllib.error
import urllib.request

import openai
from agents import Agent, RunConfig, Runner, SQLiteSession, function_tool, set_tracing_disabled
from agents.exceptions import AgentsException
from agents.tool_context import ToolContext

SDK_ERRORS = os.environ.get("AGENTS_TOOL_ERRORS") == "default"
APPROVALS = os.environ.get("AGENTS_APPROVALS") == "1"
USE_KEY = os.environ.get("AGENTS_KEY") != "0"
set_tracing_disabled(True)  # otherwise traces are uploaded to api.openai.com
RUN_CONFIG = RunConfig(tool_not_found_behavior=os.environ.get("AGENTS_TOOL_NOT_FOUND", "raise_error"))


def give_up(reason):
    print(f"giving up: {reason}", file=sys.stderr)
    os._exit(2)  # also from inside a tool, where the SDK would turn an exception into model input


@function_tool(needs_approval=APPROVALS)
def refund(ctx: ToolContext, order_id: str, amount: float) -> str:
    """Refund an order."""
    body = json.dumps({"order_id": order_id, "amount": amount}).encode()
    headers = {"Content-Type": "application/json"}
    if USE_KEY:
        headers["Idempotency-Key"] = ctx.tool_call_id
    for _ in range(1 if SDK_ERRORS else 2):
        req = urllib.request.Request(f"{os.environ['HT_TOOLS_URL']}/refunds", body, headers)
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return r.read().decode()
        except urllib.error.HTTPError as e:
            if e.code < 500:
                return f"error: {e.code}"
            err = e
        except OSError as e:
            err = e
    if SDK_ERRORS:
        raise err  # the SDK's default failure_error_function answers the model
    give_up(f"refund: {err!r}")


def ask_desk(item) -> bool:
    raw = item.raw_item
    try:  # the SDK asks for approval before it checks the arguments
        args = json.loads(getattr(raw, "arguments", None) or raw.get("arguments") or "{}")
    except ValueError:
        return False  # nothing a human can approve; the rejection goes back to the model
    call_id = getattr(raw, "call_id", None) or raw.get("call_id")
    body = json.dumps({"tool": item.tool_name, "arguments": args, "call_id": call_id}).encode()
    req = urllib.request.Request(os.environ["HT_APPROVAL_URL"], body, {"Content-Type": "application/json"})
    with urllib.request.urlopen(req) as r:  # no timeout: a human may take a while
        return json.loads(r.read())["approved"]


async def go(agent, task, session):
    """One Runner call, streamed or not."""
    if os.environ.get("AGENTS_STREAM") == "1":
        result = Runner.run_streamed(agent, task, session=session, max_turns=10, run_config=RUN_CONFIG)
        async for _ in result.stream_events():
            pass
        return result
    return await Runner.run(agent, task, session=session, max_turns=10, run_config=RUN_CONFIG)


async def main():
    session = SQLiteSession("refund", os.path.join(os.environ["HT_WORKDIR"], "session.db"))
    if os.environ.get("AGENTS_SAVE_POINTS") == "1":
        from harness_tester_shim import wrap_methods  # on PYTHONPATH under the tester
        wrap_methods(session, {"add_items": "session.add_items", "pop_item": "session.pop_item",
                               "clear_session": "session.clear"})
    task = [] if await session.get_items() else os.environ["HT_TASK"]  # resume: history is in the session
    agent = Agent(name="refunds", instructions="Issue refunds.", tools=[refund], model="sim")
    try:
        result = await go(agent, task, session)
        while result.interruptions:  # tools waiting for approval (AGENTS_APPROVALS=1)
            state = result.to_state()
            for item in result.interruptions:
                if await asyncio.to_thread(ask_desk, item):
                    state.approve(item)
                else:
                    state.reject(item)
            result = await go(agent, state, session)
    except (openai.OpenAIError, AgentsException) as e:
        give_up(repr(e))
    print(result.final_output)


if __name__ == "__main__":
    asyncio.run(main())
