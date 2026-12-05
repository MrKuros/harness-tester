"""Fixture: the toy harness, with its tools listed and called over MCP (2026-07-28 JSON-RPC, stdlib only)."""
import importlib.util
import json
import os
from pathlib import Path

spec = importlib.util.spec_from_file_location("toy", Path(__file__).parents[2] / "examples" / "toy_harness" / "harness.py")
toy = importlib.util.module_from_spec(spec)
spec.loader.exec_module(toy)
VERSION = "2026-07-28"


def rpc(method, params):
    meta = {**params.get("_meta", {}), "io.modelcontextprotocol/protocolVersion": VERSION,
            "io.modelcontextprotocol/clientCapabilities": {}}
    headers = {"Accept": "application/json, text/event-stream", "MCP-Protocol-Version": VERSION, "Mcp-Method": method}
    if "name" in params:
        headers["Mcp-Name"] = params["name"]
    body = {"jsonrpc": "2.0", "id": 1, "method": method, "params": {**params, "_meta": meta}}
    status, text = toy.post(os.environ["HT_MCP_URL"], body, headers)  # retries dropped connections once
    reply = json.loads(text)
    if status != 200 or "error" in reply:
        toy.give_up(f"mcp {method}: {status} {text}")
    return reply["result"]


def run_tool(call, messages):  # the toy's signature; messages is only for its approval saves
    try:
        args = json.loads(call["function"]["arguments"])
    except ValueError:
        return "error: arguments are not valid JSON"
    if call["function"]["name"] not in {t["function"]["name"] for t in toy.TOOLS}:
        return "error: unknown tool"
    for _ in range(2):  # one retry, same key: the service runs it at most once
        result = rpc("tools/call", {"name": call["function"]["name"], "arguments": args,
                                    "_meta": {"idempotency_key": call["id"]}})
        if not result["isError"]:
            return result["content"][0]["text"]
        if json.loads(result["content"][0]["text"]).get("status") == 400:  # rejected arguments: nothing happened
            return f"error: {result['content'][0]['text']}"
    # ponytail: may follow a lost ack, so never tell the model "failed"; just give up
    toy.give_up(f"tool error: {result['content'][0]['text']}")


toy.TOOLS = [{"type": "function", "function": {"name": t["name"], "description": t["description"],
                                               "parameters": t["inputSchema"]}}
             for t in rpc("tools/list", {})["tools"]]
toy.run_tool = run_tool
toy.main()
