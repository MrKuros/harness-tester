"""The fake MCP server: pure unit tests of `mcp.handle`, then end to end against MCP harnesses."""

import base64
import importlib.util
import shutil
import sys
from http.client import HTTPMessage
from pathlib import Path

import pytest

from harness_tester import explore, mcp, refund

ROOT = Path(__file__).resolve().parent.parent
MODERN = "2026-07-28"
ARGS = {"order_id": "42", "amount": 50}
TOOL_FAULTS = ("lost_ack", "crash_after_effect", "crash_before_effect", "fail_before_effect")


class World:
    def __init__(self, out=(200, {"refund_id": "rf_1", **ARGS})):
        self.out, self.calls = out, []

    def call(self, tool, args, key):
        self.calls.append((tool, args, key))
        return self.out


def headers(**items):
    h = HTTPMessage()  # case-insensitive, like the real request headers
    for k, v in items.items():
        h[k.replace("_", "-")] = v
    return h


def rpc(method, params=None, world=None, hdrs=None, http="POST"):
    body = {"jsonrpc": "2.0", "id": 7, "method": method, **({} if params is None else {"params": params})}
    return mcp.handle(None, refund, world or World(), http, hdrs or headers(), body)


def modern(method, params, world=None, **hdrs):
    params = {**params, "_meta": {**params.get("_meta", {}), "io.modelcontextprotocol/protocolVersion": MODERN,
                                  "io.modelcontextprotocol/clientCapabilities": {}}}
    h = {"MCP_Protocol_Version": MODERN, "Mcp_Method": method, **({"Mcp_Name": params["name"]} if "name" in params else {})}
    return rpc(method, params, world, headers(**{**h, **hdrs}))


def test_initialize_negotiates_handshake_versions():
    status, body = rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}})
    assert status == 200 and body["id"] == 7
    assert body["result"]["protocolVersion"] == "2025-06-18"
    assert body["result"]["capabilities"] == {"tools": {}}
    assert rpc("initialize", {"protocolVersion": "1999-01-01"})[1]["result"]["protocolVersion"] == "2025-11-25"


def test_notifications_get_202_and_no_body():
    out = mcp.handle(None, refund, World(), "POST", headers(), {"jsonrpc": "2.0", "method": "notifications/initialized"})
    assert out == (202, None)


def test_discover_and_list_tools():
    status, body = modern("server/discover", {})
    assert status == 200 and MODERN in body["result"]["supportedVersions"]
    tools = rpc("tools/list")[1]["result"]["tools"]
    assert tools == [{"name": "refund", "description": "Refund an order.",
                      "inputSchema": refund.TOOLS[0]["input_schema"]}]


def test_tools_call_maps_world_results():
    world = World()
    status, body = rpc("tools/call", {"name": "refund", "arguments": ARGS, "_meta": {"idempotency_key": "call_1"}}, world)
    assert status == 200 and world.calls == [("refund", ARGS, "call_1")]
    result = body["result"]
    assert result["isError"] is False and result["structuredContent"]["refund_id"] == "rf_1"
    assert '"refund_id": "rf_1"' in result["content"][0]["text"]

    status, body = rpc("tools/call", {"name": "refund", "arguments": ARGS}, World((503, {"error": "unavailable"})))
    assert status == 200 and body["result"]["isError"] is True and "503" in body["result"]["content"][0]["text"]

    world = World(None)  # lost ack or kill: drop the connection
    assert rpc("tools/call", {"name": "refund", "arguments": ARGS}, world) is None
    assert world.calls == [("refund", ARGS, None)]


def test_modern_requests_have_headers_validated():
    world = World()
    assert modern("tools/call", {"name": "refund", "arguments": ARGS}, world)[0] == 200
    encoded = "=?base64?" + base64.b64encode(b"refund").decode() + "?="
    assert modern("tools/call", {"name": "refund", "arguments": ARGS}, world, Mcp_Name=encoded)[0] == 200
    for bad in ({"Mcp_Name": "other"}, {"Mcp_Method": "tools/list"}, {"MCP_Protocol_Version": "2025-11-25"},
                {"Mcp_Name": "=?base64?!!?="}):
        status, body = modern("tools/call", {"name": "refund", "arguments": ARGS}, world, **bad)
        assert (status, body["error"]["code"]) == (400, -32020), bad
    status, body = rpc("tools/list", {"_meta": {"io.modelcontextprotocol/protocolVersion": MODERN}})  # no headers
    assert (status, body["error"]["code"]) == (400, -32020)
    assert len(world.calls) == 2


def test_unsupported_protocol_version():
    status, body = rpc("tools/list", {"_meta": {"io.modelcontextprotocol/protocolVersion": "2099-01-01"}})
    assert (status, body["error"]["code"]) == (400, -32022)
    assert MODERN in body["error"]["data"]["supported"]


def test_errors():
    world = World()
    assert rpc("tools/call", {"name": "nope", "arguments": {}}, world)[1]["error"]["code"] == -32602
    assert world.calls == []
    assert rpc("resources/list")[0:1] == (404,) and rpc("resources/list")[1]["error"]["code"] == -32601
    assert rpc("ping")[1]["result"]["resultType"] == "complete"
    for body, code in (("{not json", -32700), (None, -32700), ([{"jsonrpc": "2.0"}], -32600),
                       ({"jsonrpc": "1.0", "id": 1, "method": "ping"}, -32600),
                       ({"jsonrpc": "2.0", "id": 1, "method": "ping", "params": []}, -32600)):
        status, reply = mcp.handle(None, refund, World(), "POST", headers(), body)
        assert (status, reply["error"]["code"]) == (400, code), body
    for http in ("GET", "DELETE"):
        assert rpc("ping", http=http)[0] == 405


def assert_passes_with_tool_faults(cmd, runs=80):  # model mistakes share the fault budget
    report = explore(refund, cmd, runs=runs)
    assert report.failure is None, report.failure.violations
    for fault in TOOL_FAULTS:
        assert report.coverage[f"tool:refund:{fault}"] > 0, f"{fault} never injected"


def test_stdlib_mcp_harness_passes():
    assert_passes_with_tool_faults([sys.executable, str(ROOT / "tests" / "fixtures" / "mcp_harness.py")])


# Official MCP SDK clients, unmodified. Skipped unless installed (see examples/mcp_harness/README.md).
EX = ROOT / "examples" / "mcp_harness"
PY_SDK = pytest.param([sys.executable, str(EX / "harness.py")], id="python-sdk",
                      marks=pytest.mark.skipif(importlib.util.find_spec("mcp") is None, reason="mcp not installed"))
TS_SDK = pytest.param(["node", str(EX / "harness.mjs")], id="ts-sdk", marks=pytest.mark.skipif(
    shutil.which("node") is None or not (EX / "node_modules").exists(), reason="npm install not run"))


@pytest.mark.parametrize("cmd", [PY_SDK, TS_SDK])
def test_sdk_harness_passes(cmd):
    assert_passes_with_tool_faults(cmd)


@pytest.mark.parametrize("cmd", [PY_SDK, TS_SDK])
def test_sdk_harness_without_idempotency_key_refunds_twice(cmd):
    report = explore(refund, ["env", "MCP_BUGS=no_idempotency", *cmd], runs=100)
    assert report.failure is not None
    assert report.shrunk.violations[0]["contract"] == "one_refund_per_order_id"
    assert report.deterministic
