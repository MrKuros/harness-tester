"""Core plumbing: connection attribution, order keys, rejected requests."""

import sys
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from harness_tester import Choices, core, load, run


def test_connection_accepted_after_a_kill_belongs_to_the_killed_process():
    sim = core.Sim(Choices(tape=[]), 0)
    sim.killed = True  # between the kill and the restart
    called = []
    server = core._serve(sim, lambda *a: called.append(a) or (200, {}))
    try:
        url = f"http://127.0.0.1:{server.server_address[1]}/refunds"
        with pytest.raises((urllib.error.URLError, ConnectionError)):
            urllib.request.urlopen(urllib.request.Request(url, b"{}", {"Content-Type": "application/json"}), timeout=5)
    finally:
        server.shutdown()
        server.server_close()
    assert called == []


def test_order_key_ignores_jsonrpc_ids_and_meta():
    a = {"jsonrpc": "2.0", "id": 7, "method": "tools/call",
         "params": {"name": "refund", "arguments": {"order_id": "1"}, "_meta": {"idempotency_key": "x"}}}
    b = {**a, "id": "9f1c", "params": {**a["params"], "_meta": {"idempotency_key": "y"}}}
    assert core._stable(a) == core._stable(b)
    assert core._stable({**a, "params": {**a["params"], "arguments": {"order_id": "2"}}}) != core._stable(a)


def test_rejected_model_requests_are_in_the_history():
    script = ("import json, os, urllib.request\n"
              "url = os.environ['OPENAI_BASE_URL'] + '/chat/completions'\n"
              "req = urllib.request.Request(url, json.dumps({'messages': 'oops'}).encode(),"
              " {'Content-Type': 'application/json'})\n"
              "try:\n    urllib.request.urlopen(req)\nexcept Exception:\n    pass\n"
              "raise SystemExit(2)\n")
    r = run(load("refund"), [sys.executable, "-c", script], Choices(tape=[]))
    rejected = [e for e in r.events if e["kind"] == "model_rejected"]
    assert rejected and rejected[0]["api"] == "openai_chat" and "messages" in rejected[0]["reason"]


def test_unknown_tool_paths_are_in_the_history():
    script = ("import os, urllib.request\n"
              "try:\n    urllib.request.urlopen(urllib.request.Request(os.environ['HT_TOOLS_URL'] + '/refundz', b'{}'))\n"
              "except Exception:\n    pass\nraise SystemExit(2)\n")
    r = run(load("refund"), [sys.executable, "-c", script], Choices(tape=[]))
    assert {"kind": "not_found", "method": "POST", "path": "/refundz"} in r.events


@pytest.mark.parametrize("offered, expected", [
    (["DeferredToolPlaceholder", "mcp__pay__refund"], "mcp__pay__refund"),  # Claude Code's MCP namespacing
    (["refund", "mcp__pay__refund"], "refund"),  # an exact match wins
    (["mcp__a__refund", "mcp__b__refund"], "refund"),  # ambiguous: keep the scripted name
    (["mcp__pay__refund_all"], "refund"),
    ([], "refund"),
])
def test_tool_name_follows_the_offered_mcp_name(offered, expected):
    anthropic_style = {"tools": [{"name": n, "input_schema": {}} for n in offered]}
    chat_style = {"tools": [{"type": "function", "function": {"name": n}} for n in offered]}
    assert core._tool_name("refund", anthropic_style) == expected
    assert core._tool_name("refund", chat_style) == expected


def test_replay_uses_the_window_the_run_started_with(monkeypatch):
    # Recorded with the narrow window, the staggered requests don't batch: 43 goes first and is killed
    # after its effect. Replayed with the wide window they would batch and 42 would go first.
    monkeypatch.setattr(core, "ARRIVAL_WINDOW", 0.05)
    monkeypatch.setattr(core, "PARALLEL_WINDOW", 0.4)
    cmd = ["env", "STAGGER=0.15", sys.executable, str(Path(__file__).parent / "fixtures" / "stagger_harness.py")]
    recorded = run(load("refund"), cmd, Choices(tape=[0, 2]))
    assert not recorded.parallel
    again = core.replay(load("refund"), cmd, recorded)
    assert core.signature(again) == core.signature(recorded)
    assert core.repro(load("refund"), cmd, recorded)["parallel"] is False
