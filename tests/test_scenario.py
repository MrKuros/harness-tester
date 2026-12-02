"""Declarative scenarios: scripted model logic, argument checks, and end-to-end runs."""

import json
import sys
from pathlib import Path

from harness_tester import explore, load
from harness_tester.scenario import _check_args, builtin_names

TOY = Path(__file__).resolve().parent.parent / "examples" / "toy_harness"
PAIR = load("refund_pair")


def _call(id_, order, amount):
    return {"id": id_, "name": "refund", "arguments": json.dumps({"order_id": order, "amount": amount})}


def _result(id_, ok=True):
    return {"role": "tool", "tool_call_id": id_, "content": json.dumps({"ok": True} if ok else {"error": "x"})}


def test_builtins_load():
    assert {"refund", "refund_pair"} <= set(builtin_names())
    assert load("refund").TASK == "Refund $50 for order 42."


def test_script_asks_only_for_unconfirmed_calls():
    user = {"role": "user", "content": PAIR.TASK}
    assert len(PAIR.script([user])["tool_calls"]) == 2
    asked = {"role": "assistant", "content": None, "tool_calls": [_call("c1", "42", 50), _call("c2", "43", 20)]}
    # 42 confirmed, 43 failed: ask again for 43 only
    reply = PAIR.script([user, asked, _result("c1"), _result("c2", ok=False)])
    assert reply == {"tool_calls": [{"name": "refund", "arguments": {"order_id": "43", "amount": 20}}]}
    assert PAIR.script([user, asked, _result("c1"), _result("c2")]) == {"content": "Both refunds issued."}


def test_malformed_arguments_never_confirm():
    user = {"role": "user", "content": "x"}
    bad = {"role": "assistant", "tool_calls": [{"id": "c1", "name": "refund", "arguments": '{"order_id": "4'}]}
    assert "tool_calls" in load("refund").script([user, bad, _result("c1")])


def test_check_args():
    schema = load("refund").tools["refund"]["input_schema"]
    assert _check_args(schema, {"order_id": "1", "amount": 5}) is None
    assert "missing" in _check_args(schema, {"order_id": "1"})
    assert "type" in _check_args(schema, {"order_id": 1, "amount": 5})
    assert "type" in _check_args(schema, {"order_id": "1", "amount": True})
    assert _check_args(schema, "nope") == "arguments must be an object"


def test_toy_harness_passes_parallel_tool_call_scenario():
    report = explore(PAIR, [sys.executable, str(TOY / "harness.py")], runs=40)
    assert report.failure is None, report.failure.violations


def test_bug_found_in_parallel_tool_call_scenario():
    report = explore(PAIR, ["env", "TOY_BUGS=no_idempotency", sys.executable, str(TOY / "harness.py")], runs=200)
    assert report.failure is not None
    assert report.shrunk.violations[0]["contract"] == "one_refund_per_order_id"
    assert report.deterministic


def test_scenario_from_a_json_file(tmp_path):
    spec = json.loads((Path(__file__).parent.parent / "src/harness_tester/scenarios/refund.json").read_text())
    spec["name"] = "custom"
    path = tmp_path / "custom.json"
    path.write_text(json.dumps(spec))
    assert load(str(path)).NAME == "custom"
