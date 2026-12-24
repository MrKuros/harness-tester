"""Refund agent on LangGraph: a black-box target (see docs/reference/rules.md).

The graph LangGraph's docs build by hand: StateGraph(MessagesState) with an agent node (ChatOpenAI
with bound tools), a ToolNode, and tools_condition. A SqliteSaver in $HT_WORKDIR checkpoints every
step under a fixed thread_id; a restarted process resumes the thread with invoke(None).
Exit 0 = done, 2 = gave up.

Variants (env vars, all off by default):
  LG_KEY=1         send Idempotency-Key = the tool call id (via InjectedToolCallId)
  LG_RETRY=1       RetryPolicy() with the default retry_on on the tools node (langgraph#9622)
  LG_STREAM=1      ChatOpenAI(streaming=True)
  LG_DURABILITY=x  checkpoint durability: async (LangGraph's default), sync or exit
  LG_APPROVALS=1   the tool asks for approval with interrupt(); the harness takes each pending
                   interrupt to the tester's approval desk ($HT_APPROVAL_URL, docs/reference/
                   rules.md#approvals) and resumes with Command(resume=...), also after a restart
  LG_SAVE_POINTS=1 mark every checkpointer write (put, put_writes) as a save point
                   (docs/reference/rules.md#save-points), via harness_tester_shim.wrap_checkpointer
"""
import os
import sqlite3
import sys
import traceback
from typing import Annotated

import httpx
from langchain_core.tools import InjectedToolCallId, tool
from langchain_openai import ChatOpenAI
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import START, MessagesState, StateGraph
from langgraph.prebuilt import ToolNode, tools_condition
from langgraph.types import Command, RetryPolicy, interrupt

ON = {k for k in ("LG_KEY", "LG_RETRY", "LG_STREAM", "LG_SAVE_POINTS", "LG_APPROVALS") if os.environ.get(k) == "1"}
CONFIG = {"configurable": {"thread_id": "refund"}}


@tool
def refund(order_id: str, amount: float, tool_call_id: Annotated[str, InjectedToolCallId]) -> str:
    """Refund an order."""
    if "LG_APPROVALS" in ON:  # LangGraph's human-in-the-loop: pause here until resumed with an answer
        if not interrupt({"tool": "refund", "arguments": {"order_id": order_id, "amount": amount},
                          "call_id": tool_call_id}):
            return "error: the user denied this refund"
    headers = {"Idempotency-Key": tool_call_id} if "LG_KEY" in ON else {}
    r = httpx.post(f"{os.environ['HT_TOOLS_URL']}/refunds", json={"order_id": order_id, "amount": amount},
                   headers=headers, timeout=30)
    r.raise_for_status()  # as in #9622: a 5xx or a lost ack raises out of the ToolNode
    return r.text


def build(checkpointer):
    model = ChatOpenAI(model="sim", streaming="LG_STREAM" in ON).bind_tools([refund])
    g = StateGraph(MessagesState)
    g.add_node("agent", lambda state: {"messages": [model.invoke(state["messages"])]})
    g.add_node("tools", ToolNode([refund]), retry_policy=RetryPolicy() if "LG_RETRY" in ON else None)
    g.add_edge(START, "agent")
    g.add_conditional_edges("agent", tools_condition)
    g.add_edge("tools", "agent")
    return g.compile(checkpointer=checkpointer)


def ask_desk(request: dict) -> bool:
    r = httpx.post(os.environ["HT_APPROVAL_URL"], json=request, timeout=None)  # a human may take a while
    r.raise_for_status()
    return r.json()["approved"]


def main():
    conn = sqlite3.connect(os.path.join(os.environ["HT_WORKDIR"], "checkpoints.db"), check_same_thread=False)
    saver = SqliteSaver(conn)
    if "LG_SAVE_POINTS" in ON:
        from harness_tester_shim import wrap_checkpointer  # on PYTHONPATH under the tester
        saver = wrap_checkpointer(saver)
    graph = build(saver)
    resume = bool(graph.get_state(CONFIG).values)
    task = None if resume else {"messages": [("user", os.environ["HT_TASK"])]}
    try:
        while True:
            waiting = [i for t in graph.get_state(CONFIG).tasks for i in t.interrupts]
            if waiting:  # tools waiting for approval, also ones left from before a restart
                task = Command(resume={i.id: ask_desk(i.value) for i in waiting})
            state = graph.invoke(task, CONFIG, durability=os.environ.get("LG_DURABILITY", "async"))
            if not any(t.interrupts for t in graph.get_state(CONFIG).tasks):
                break
    except Exception:  # model errors, tool errors, cut streams: give up, never exit 1
        traceback.print_exc()
        sys.exit(2)
    last = state["messages"][-1]
    if getattr(last, "invalid_tool_calls", None):  # tools_condition ends the graph on malformed arguments
        print(f"giving up: invalid tool call {last.invalid_tool_calls}", file=sys.stderr)
        sys.exit(2)
    print(last.content)


if __name__ == "__main__":
    main()
