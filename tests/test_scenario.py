"""Declarative scenarios: scripted model logic, argument checks, and end-to-end runs."""

import json
import sys
from pathlib import Path

import pytest

from harness_tester import Choices, explore, load, run
from harness_tester.cli import main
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


# Regressions from review 2.

def test_reserialized_arguments_still_confirm():
    user = {"role": "user", "content": "x"}
    asked = {"role": "assistant", "tool_calls": [
        {"id": "c1", "name": "refund", "arguments": json.dumps({"order_id": "42", "amount": 50.0, "note": None})}]}
    assert "content" in load("refund").script([user, asked, _result("c1")])


def test_confirmation_by_issued_call_id():
    refund = load("refund")
    scripted = refund.steps[0]["tool_calls"][0]
    user = {"role": "user", "content": "x"}
    asked = {"role": "assistant", "tool_calls": [{"id": "call_1", "name": "refund", "arguments": "{}"}]}
    assert "content" in refund.script([user, asked, _result("call_1")], {"call_1": scripted})


def test_done_requires_matching_argument_values():
    refund = load("refund")
    effect = {"kind": "effect", "tool": "refund", "key": None}
    assert refund.done([{**effect, "args": {"order_id": "42", "amount": 50.0, "extra": 1}}])
    assert not refund.done([{**effect, "args": {"order_id": "42", "amount": 5000}}])


def test_check_args_type_lists():
    schema = {"properties": {"note": {"type": ["string", "null"]}}}
    assert _check_args(schema, {"note": None}) is None
    assert _check_args(schema, {"note": "x"}) is None
    assert "type" in _check_args(schema, {"note": 3})


def _echo(id_, order, amount):
    return {"role": "tool", "tool_call_id": id_,
            "content": json.dumps({"ok": True, "refund_id": "refund_1", "order_id": order, "amount": amount})}


def test_a_result_for_other_arguments_neither_confirms_nor_passes():
    from harness_tester.scenario import wrong_results
    user = {"role": "user", "content": PAIR.TASK}
    # The model handed out call_1 twice; the harness answered both with the refund for order 42.
    asked = {"role": "assistant", "content": None, "tool_calls": [_call("call_1", "42", 50), _call("call_1", "43", 20)]}
    wrong = [user, asked, _echo("call_1", "42", 50), _echo("call_1", "42", 50)]
    assert wrong_results(wrong) == ["call_1"]
    assert PAIR.script(wrong)["tool_calls"] == [PAIR.expected[1]]  # 43 is asked for again
    right = [user, asked, _echo("call_1", "42", 50), _echo("call_1", "43", 20)]
    assert wrong_results(right) == [] and "content" in PAIR.script(right)
    # Content that repeats no arguments can't be judged
    assert wrong_results([user, asked, _result("call_1"), _result("call_1")]) == []


def test_a_text_header_before_the_result_json_is_read_past():
    from harness_tester.scenario import wrong_results
    user = {"role": "user", "content": PAIR.TASK}
    asked = {"role": "assistant", "content": None, "tool_calls": [_call("call_1", "42", 50), _call("call_2", "43", 20)]}

    def codex(m):  # how Codex shows an MCP result to the model
        return {**m, "content": "Wall time: 0.0472 seconds\nOutput:\n" + m["content"]}
    assert "content" in PAIR.script([user, asked, codex(_echo("call_1", "42", 50)), codex(_echo("call_2", "43", 20))])
    assert wrong_results([user, asked, codex(_echo("call_1", "43", 20))]) == ["call_1"]
    assert PAIR.script([user, asked, {"role": "tool", "tool_call_id": "call_1", "content": "error: {not json"}])["tool_calls"]


def test_exact_counts_missing_and_extra_effects():
    def effect(order):
        return {"kind": "effect", "tool": "refund", "args": {"order_id": order, "amount": 50 if order == "42" else 20}}
    assert PAIR.exact([effect("42"), effect("43")]) is None
    assert "misses 1" in PAIR.exact([effect("42")])
    assert "holds 1 effect(s) beyond" in PAIR.exact([effect("42"), effect("43"), effect("43")])


def test_reused_call_id_is_survived_by_the_reference_and_caught_with_a_call_id_key():
    from harness_tester import Choices, run
    toy = [sys.executable, str(TOY / "harness.py")]
    r = run(PAIR, toy, Choices(tape=[9]))  # reuse_id on the first reply: both calls are call_1
    assert {"kind": "fault", "point": "model", "fault": "reuse_id"} in r.events and not r.violations
    assert [c["id"] for c in next(e for e in r.events if e["kind"] == "model_reply")["tool_calls"]] == ["call_1"] * 2
    bad = run(PAIR, ["env", "TOY_BUGS=key_by_call_id", *toy], Choices(tape=[9]))
    assert {v["contract"] for v in bad.violations} == {"results_match_calls"}
    # The model is not fooled: it asks for order 43 again, and the run still finishes.
    assert sorted(e["args"]["order_id"] for e in bad.events if e["kind"] == "effect") == ["42", "43"]


def test_reused_call_id_is_found_by_exploration():
    report = explore(PAIR, ["env", "TOY_BUGS=key_by_call_id", sys.executable, str(TOY / "harness.py")], runs=20)
    assert report.failure is not None and report.deterministic
    assert report.shrunk.violations[0]["contract"] == "results_match_calls"


def test_only_chat_completions_can_reuse_ids():
    from harness_tester import Choices, run
    anthropic = Path(__file__).resolve().parent.parent / "examples" / "anthropic_sdk" / "harness.py"
    chat = run(PAIR, [sys.executable, str(TOY / "harness.py")], Choices(tape=[]))
    assert "model:reuse_id" in chat.offered
    try:
        import anthropic as _  # noqa: F401
    except ImportError:
        return
    assert "model:reuse_id" not in run(PAIR, [sys.executable, str(anthropic)], Choices(tape=[])).offered


def test_two_calls_sharing_an_id_take_one_or_two_results_but_not_three():
    import pytest
    from harness_tester.wire import check_tool_pairing
    user = {"role": "user", "content": PAIR.TASK}
    asked = {"role": "assistant", "content": None, "tool_calls": [_call("call_1", "42", 50), _call("call_1", "43", 20)]}
    check_tool_pairing([user, asked, _result("call_1")])
    check_tool_pairing([user, asked, _result("call_1"), _result("call_1")])
    with pytest.raises(ValueError, match="does not answer"):
        check_tool_pairing([user, asked, _result("call_1"), _result("call_1"), _result("call_1")])
    with pytest.raises(ValueError, match="without results"):
        check_tool_pairing([user, asked])


@pytest.mark.parametrize("cmd", [[sys.executable, str(TOY / "harness.py")], ["node", str(TOY / "harness.mjs")]],
                         ids=["python", "node"])
def test_reference_resumes_both_calls_after_a_kill_when_they_share_an_id(cmd):
    from harness_tester import Choices, run
    # reuse_id on the first reply, the first refund works, then a kill before the second one's effect
    r = run(PAIR, cmd, Choices(tape=[9, 0, 0, 2]))
    assert [e["fault"] for e in r.events if e["kind"] == "fault"] == ["reuse_id", "crash_before_effect"]
    assert not r.violations, r.violations
    assert sorted(e["args"]["order_id"] for e in r.events if e["kind"] == "effect") == ["42", "43"]
    assert r.events[-1] == {"kind": "exit", "code": 0}


LOOKUP = load("refund_lookup")
OFFERS_BOTH = ["mcp__pay__refund", "mcp__pay__find_refund"]
CALL_1 = {"id": "call_1", "name": "mcp__pay__refund", "arguments": '{"order_id": "42", "amount": 50}'}
LOOK_2 = {"id": "call_2", "name": "mcp__pay__find_refund", "arguments": '{"order_id": "42"}'}


def _after_failed_attempt(*more):
    return [{"role": "user", "content": "x"}, {"role": "assistant", "tool_calls": [CALL_1]},
            {"role": "tool", "tool_call_id": "call_1", "content": "aborted"}, *more]


@pytest.mark.parametrize("lookup_result,next_step", [
    (None, "find_refund"),                       # an attempt that did not succeed: look it up first
    ('{"ok": true, "order_id": "42", "found": true, "records": [{"order_id": "42", "amount": 50}]}', "content"),
    ('{"ok": true, "order_id": "42", "found": false, "records": []}', "refund"),  # not there: try again
    ("error: 503", "find_refund"),               # the lookup failed: look again
    ('{"ok": true, "found": true, "records": [{"order_id": "42", "amount": 99}]}', "refund"),  # another refund
    ('Output:\n{"ok": true, "found": true, "records": [{"order_id": "42", "amount": 50}]}\n(took 3ms)', "content"),
])
def test_the_careful_model_looks_a_call_up_before_asking_again(lookup_result, next_step):
    more = [] if lookup_result is None else [{"role": "assistant", "tool_calls": [LOOK_2]},
                                             {"role": "tool", "tool_call_id": "call_2", "content": lookup_result}]
    reply = LOOKUP.script(_after_failed_attempt(*more), {}, OFFERS_BOTH)
    got = reply["tool_calls"][0]["name"] if reply.get("tool_calls") else "content"
    assert got == next_step, reply


def test_a_lookup_reply_under_a_reused_id_does_not_confirm_the_call():
    reused = {**LOOK_2, "id": "call_1"}  # a provider handed out the refund's id again
    msgs = _after_failed_attempt({"role": "assistant", "tool_calls": [reused]},
                                 {"role": "tool", "tool_call_id": "call_1",
                                  "content": '{"ok": true, "order_id": "42", "found": false, "records": []}'})
    reply = LOOKUP.script(msgs, {"call_1": {"name": "find_refund", "arguments": {"order_id": "42"}}}, OFFERS_BOTH)
    assert reply.get("tool_calls", [{}])[0].get("name") == "refund", reply


def test_the_careful_model_needs_an_attempt_and_an_offered_lookup():
    first = LOOKUP.script([{"role": "user", "content": "x"}], {}, OFFERS_BOTH)
    assert first["tool_calls"][0]["name"] == "refund"  # nothing attempted yet: just do it
    blind = LOOKUP.script(_after_failed_attempt(), {}, ["refund"])  # the harness does not offer the lookup
    assert blind["tool_calls"][0]["name"] == "refund"
    assert "find_refund" not in {c["name"] for c in LOOKUP.expected}  # a lookup is never part of the task


def _changed(**change):
    """The refund scenario with `a__0__b=value` set (None: removed)."""
    spec = json.loads(json.dumps(load("refund").spec))
    for path, value in change.items():
        *keys, last = [int(k) if k.isdigit() else k for k in path.replace("once_per", "once-per").replace(
            "tool_calls", "tool-calls").split("__")]
        target = spec
        for k in keys:
            target = target[k.replace("-", "_") if isinstance(k, str) else k]
        last = last.replace("-", "_")
        if value is None:
            del target[last]
        else:
            target[last] = value
    return spec


CALL = {"name": "refund", "arguments": {"order_id": "42", "amount": 50}}


@pytest.mark.parametrize("spec, message", [
    ([], "not a scenario"), ({}, "'name' is missing"), (_changed(script=None), "'script' is missing"),
    (_changed(tools__0__description=None), "'description' is missing"), (_changed(max_faults="3"), "max_faults"),
    (_changed(tools__0__once_per="order_id"), "once_per"), (_changed(tools__0__once_per=["orderid"]), "once_per"),
    (_changed(script__0__tool_calls__0__name="refnd"), "no tool named 'refnd'"),
    (_changed(script__0__tool_calls__0__arguments__amount="50"), "must be of type number"),
    (_changed(limits={"model_calls": 15}), "limits"), (_changed(tools__0__http="refunds"), "must start with /"),
    ({**_changed(), "max_fault": 3}, "unknown key max_fault"), (_changed(tools__0__approve=True), "unknown key approve"),
    (_changed(script=[{"tool_calls": [CALL]}, {"tool_calls": [CALL]}]), "called twice"),
    (_changed(script=[{"tool_calls": [CALL, {"name": "refund", "arguments": {"order_id": "42", "amount": 20}}]}]),
     "same order_id"),
    (_changed(script=[{"tool_cals": [CALL], "content": "Working"}]), "unknown key tool_cals"),
    (_changed(script=[{}]), "tool_calls or content"),
    (_changed(script=[{"tool_calls": [{**CALL, "id": "1"}]}]), "unknown key id"),
    ({**_changed(tools__0__http=None), "shell": True}, "http"), (_changed(script=[]), "is empty"),
    (_changed(script=[{"content": "Hi."}, {"tool_calls": [CALL]}]), "after a text step"),
])
def test_a_mistake_in_a_scenario_is_not_blamed_on_the_harness(tmp_path, capsys, spec, message):
    (tmp_path / "s.json").write_text(json.dumps(spec))
    assert main(["run", "--scenario", str(tmp_path / "s.json"), "--", "true"]) == 2
    err = capsys.readouterr().err
    assert message in err and "s.json" in err and "Traceback" not in err


def test_a_path_may_end_in_a_slash():
    toy = Path(__file__).resolve().parents[1] / "examples" / "minimal" / "agent.py"
    r = run(load(_changed(tools__0__http="/refunds/")), [sys.executable, str(toy)], Choices(tape=[]))
    assert not r.violations and [e["kind"] for e in r.events].count("effect") == 1


@pytest.mark.parametrize("content", [b"{}", b"[]", b"\xff", *(json.dumps(
    {"scenario": load("refund").spec, "harness": ["true"], "tape": [], "violations": [], **bad}).encode() for bad in (
        {"scenario": {}}, {"harness": []}, {"harness": [1]}, {"tape": ["1"]}, {"order": None}, {"window": None},
        {"violations": [{}]}))])
def test_a_bad_repro_file_is_not_a_failed_check(tmp_path, capsys, content):
    (tmp_path / "r.json").write_bytes(content)
    assert main(["replay", str(tmp_path / "r.json")]) == 2
    assert "Traceback" not in capsys.readouterr().err


def test_long_scripts_get_higher_default_limits():
    calls = [{"name": "refund", "arguments": {"order_id": str(i), "amount": 1}} for i in range(20)]
    spec = _changed(limits=None, script=[*({"tool_calls": [c]} for c in calls), {"content": "Done."}])
    many = [{"kind": "model_call"}] * 21
    assert not [v for check in load(spec).CONTRACTS if check.__name__ == "bounded_model_call" for v in check(many)]
    lookups = json.loads(json.dumps(load("refund_lookup").spec))
    del lookups["limits"]
    name = next(t["name"] for t in lookups["tools"] if t.get("lookup_for"))
    lookups["script"][:0] = [{"tool_calls": [{"name": name, "arguments": {"order_id": str(i)}}]} for i in range(20)]
    assert not [v for check in load(lookups).CONTRACTS if check.__name__ == "bounded_model_call" for v in check(many)]


def test_a_lookup_in_the_script_is_not_an_effect():
    spec = json.loads(json.dumps(load("refund_lookup").spec))
    lookup = next(t for t in spec["tools"] if t.get("lookup_for"))
    spec["script"].insert(0, {"tool_calls": [{"name": lookup["name"], "arguments": {"order_id": "42"}}]})
    assert load(spec).done([{"kind": "effect", "tool": "refund", "args": CALL["arguments"]}])


def test_a_request_without_tools_gets_text():
    s = load("refund")
    ask = [{"role": "user", "content": "x"}]
    assert s.script(ask, {}, []) == {"content": "OK."}
    assert "tool_calls" in s.script(ask, {}, ["refund"]) and "tool_calls" in s.script(ask)


@pytest.mark.parametrize("wrap", [
    lambda text: json.dumps([{"type": "text", "text": text}]),
    lambda text: json.dumps({"content": [{"type": "text", "text": text}], "isError": False})])
def test_a_whole_mcp_result_confirms(wrap):
    good, bad = json.dumps({"ok": True, **CALL["arguments"]}), json.dumps({"error": "no"})

    def next_step(text):
        call = {"role": "assistant", "tool_calls": [{"id": "c1", "name": "refund", "arguments": json.dumps(CALL["arguments"])}]}
        return load("refund").script([call, {"role": "tool", "tool_call_id": "c1", "content": wrap(text)}])
    assert "content" in next_step(good) and "tool_calls" in next_step(bad)
