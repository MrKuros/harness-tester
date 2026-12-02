"""Refund agent on the OpenAI Agents SDK (`pip install openai-agents`): a black-box target.

Uses the framework's own pieces: Runner (Responses API by default), a function tool, and an
SQLiteSession in $HT_WORKDIR for persistence across kills. Idempotency-Key = tool call id.
AGENTS_STREAM=1 uses Runner.run_streamed. Exit 0 = done, 2 = gave up.
"""
import asyncio
import json
import os
import sys
import urllib.error
import urllib.request

import openai
from agents import Agent, Runner, SQLiteSession, function_tool, set_tracing_disabled
from agents.exceptions import AgentsException
from agents.tool_context import ToolContext

set_tracing_disabled(True)  # otherwise traces are uploaded to api.openai.com


def give_up(reason):
    print(f"giving up: {reason}", file=sys.stderr)
    os._exit(2)  # also from inside a tool, where the SDK would turn an exception into model input


@function_tool
def refund(ctx: ToolContext, order_id: str, amount: float) -> str:
    """Refund an order."""
    body = json.dumps({"order_id": order_id, "amount": amount}).encode()
    for _ in range(2):
        req = urllib.request.Request(f"{os.environ['HT_TOOLS_URL']}/refunds", body,
                                     {"Content-Type": "application/json", "Idempotency-Key": ctx.tool_call_id})
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return r.read().decode()
        except urllib.error.HTTPError as e:
            if e.code < 500:
                return f"error: {e.code}"
            err = e
        except OSError as e:
            err = e
    give_up(f"refund: {err!r}")


async def main():
    session = SQLiteSession("refund", os.path.join(os.environ["HT_WORKDIR"], "session.db"))
    task = [] if await session.get_items() else os.environ["HT_TASK"]  # resume: history is in the session
    agent = Agent(name="refunds", instructions="Issue refunds.", tools=[refund], model="sim")
    try:
        if os.environ.get("AGENTS_STREAM") == "1":
            result = Runner.run_streamed(agent, task, session=session, max_turns=10)
            async for _ in result.stream_events():
                pass
        else:
            result = await Runner.run(agent, task, session=session, max_turns=10)
    except (openai.OpenAIError, AgentsException) as e:
        give_up(repr(e))
    print(result.final_output)


if __name__ == "__main__":
    asyncio.run(main())
