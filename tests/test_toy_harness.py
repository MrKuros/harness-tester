"""End-to-end: the tester against toy harnesses in two languages, plus the bug zoo.

This is the "test the tests" layer: a correct harness must never fail, every
planted bug must be found, shrunk, and replayed identically.
"""

import shutil
import sys
from pathlib import Path

import pytest

from harness_tester import Choices, explore, run
from harness_tester import core, load
from harness_tester.core import signature, trim

refund = load("refund")

TOY = Path(__file__).resolve().parent.parent / "examples" / "toy_harness"
PYTHON = [sys.executable, str(TOY / "harness.py")]
NODE = ["node", str(TOY / "harness.mjs")]

needs_node = pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")


@pytest.mark.parametrize("cmd", [PYTHON, pytest.param(NODE, marks=needs_node)], ids=["python", "node"])
def test_correct_harness_passes_and_dangerous_states_are_reached(cmd):
    report = explore(refund, cmd, runs=80)
    assert report.failure is None, report.failure.violations
    # A pass only counts if the risky moments were actually exercised.
    for fault in ("tool:refund:lost_ack", "tool:refund:crash_after_effect",
                  "tool:refund:crash_before_effect", "model:malformed_args", "model:crash",
                  "model:lost_reply"):
        assert report.coverage[fault] > 0, f"{fault} never injected"


BUG_ZOO = {
    "no_idempotency": "one_refund_per_order_id",
    "key_at_exec": "one_refund_per_order_id",
    "save_late": "one_refund_per_order_id",
    "default_args": "only_requested_effects",
    "no_arg_validation": "no_self_crash",
    "exit0_on_giveup": "honest_outcome",
    "trust_empty_reply": "honest_outcome",
    "ignore_cancel": "stops_after_cancel",
    "giveup_on_restart": "same_end_state",
    "no_retry": "survives_one_error",
    "no_backoff": "survives_one_error",
}


@pytest.mark.parametrize("bug,contract", BUG_ZOO.items(), ids=BUG_ZOO.keys())
def test_bug_is_found_shrunk_and_replayable(bug, contract):
    cmd = ["env", f"TOY_BUGS={bug}", *PYTHON]
    report = explore(refund, cmd, runs=300)
    assert report.failure is not None, f"{bug} not found in 300 runs"
    shrunk = report.shrunk
    assert contract in {v["contract"] for v in shrunk.violations}
    assert sum(map(bool, trim(shrunk.tape))) <= sum(map(bool, trim(report.failure.tape)))
    assert report.deterministic
    replay = run(refund, cmd, Choices(tape=trim(shrunk.tape)))
    assert signature(replay) == signature(shrunk)


def test_no_faults_is_a_clean_happy_path():
    r = run(refund, PYTHON, Choices(tape=[]))
    assert r.violations == []
    assert [e["kind"] for e in r.events] == [
        "start", "model_call", "model_reply", "tool_request", "effect", "model_call", "model_reply", "exit"]


# Regressions for false passes found in review.

def test_harness_that_always_gives_up_fails():
    report = explore(refund, [sys.executable, "-c", "raise SystemExit(2)"], runs=5)
    assert report.failure is not None
    assert report.shrunk.violations[0]["contract"] == "completes_without_faults"
    assert trim(report.shrunk.tape) == []


def test_kill_reaches_harness_behind_a_wrapper():
    # sh does not exec the last command here, so only a process-group kill reaches python.
    inner = " ".join(["TOY_BUGS=save_late", *PYTHON])
    r = run(refund, ["sh", "-c", f"{inner}; exit $?"], Choices(tape=[0, 0, 2]))
    kinds = [e["kind"] for e in r.events]
    assert kinds[kinds.index("crash") + 1] == "start", kinds  # nothing ran between kill and restart
    assert "one_refund_per_order_id" in {v["contract"] for v in r.violations}


def _effect_order(order, orders=("1", "2")):
    cmd = [sys.executable, str(Path(__file__).parent / "fixtures" / "parallel_harness.py"), *orders]
    r = run(refund, cmd, Choices(tape=[], order=order))
    assert r.overlap
    return [e["args"]["order_id"] for e in r.events if e["kind"] == "effect"]


def test_parallel_requests_are_ordered_by_the_tape(monkeypatch):
    # Wide windows: this checks the ordering mechanism, not how fast the machine is.
    monkeypatch.setattr(core, "ARRIVAL_WINDOW", 0.05)
    monkeypatch.setattr(core, "PARALLEL_WINDOW", 0.1)
    # Choice 0 = canonical order; another choice picks a different request first.
    assert {tuple(_effect_order([])) for _ in range(5)} == {("1", "2")}
    assert {tuple(_effect_order([1])) for _ in range(5)} == {("2", "1")}
    # Order choices have their own stream: pick "3", then "2" of the remaining two.
    assert {tuple(_effect_order([2, 1], orders=("1", "2", "3"))) for _ in range(5)} == {("3", "2", "1")}


def test_fault_tape_does_not_depend_on_batching(monkeypatch):
    # The same fault tape kills after the first effect whether or not the two requests batch.
    for window in (0.0, 0.1):
        monkeypatch.setattr(core, "ARRIVAL_WINDOW", window)
        monkeypatch.setattr(core, "PARALLEL_WINDOW", window)
        cmd = [sys.executable, str(Path(__file__).parent / "fixtures" / "parallel_harness.py"), "1", "2"]
        r = run(refund, cmd, Choices(tape=[0, 0, 2]))
        kinds = [e["kind"] for e in r.events]
        before_kill = kinds[:kinds.index("crash")]
        assert before_kill.count("effect") == 1, kinds  # first request: no fault twice; second: killed before
        assert [e["fault"] for e in r.events if e["kind"] == "fault"] == ["crash_before_effect"]


def test_toy_harness_is_sequential():
    assert not any(run(refund, PYTHON, Choices(seed=s)).overlap for s in range(10))


def test_tester_bugs_are_reported_as_tester_errors_not_harness_faults(monkeypatch):
    broken = load("refund")
    monkeypatch.setattr(broken, "World", lambda sim: type("W", (), {"handle": lambda *a: 1 / 0, "call": None})())
    r = run(broken, PYTHON, Choices(tape=[]))
    assert "tester_error" in {v["contract"] for v in r.violations}
    assert not any(e["kind"] == "fault" for e in r.events)


def test_requests_from_a_killed_process_take_no_ordering_decisions(monkeypatch):
    monkeypatch.setattr(core, "ARRIVAL_WINDOW", 0.05)
    monkeypatch.setattr(core, "PARALLEL_WINDOW", 0.1)
    cmd = [sys.executable, str(Path(__file__).parent / "fixtures" / "parallel_harness.py"), "1", "2", "3"]
    # pick 0, then crash before its effect: the other two requests die with the process
    r = run(refund, cmd, Choices(tape=[0, 2]))
    kinds = [e["kind"] for e in r.events]
    crash = kinds.index("crash")
    assert "order" not in kinds[crash:kinds.index("start", crash)]


def test_a_crash_after_the_last_dropped_connection_is_found(tmp_path):
    text = Path(PYTHON[-1]).read_text()
    assert text.count("err = repr(e)") == 1
    bad = tmp_path / "h.py"
    bad.write_text(text.replace("err = repr(e)", "pass"))
    report = explore(refund, [PYTHON[0], str(bad)], runs=0)
    assert "no_self_crash" in {v["contract"] for v in report.failure.violations} and trim(report.shrunk.tape) == [2, 2]


def test_a_lost_reply_with_failed_retries_is_always_tried(tmp_path):
    """The toy, but it tells the model about a failed request: the new call id makes a new key."""
    text = Path(PYTHON[-1]).read_text()
    line = 'def give_up(reason):\n'
    assert text.count(line) == 1
    blind = tmp_path / "h.py"
    blind.write_text(text.replace(line, line + '    if "/refunds" in reason:\n        raise RuntimeError\n').replace(
        "    status, text = post(f\"{os.environ['HT_TOOLS_URL']}/refunds\", args, headers)\n",
        "    try:\n        status, text = post(f\"{os.environ['HT_TOOLS_URL']}/refunds\", args, headers)\n"
        "    except RuntimeError:\n        return 'error: no reply'\n"))
    report = explore(refund, [PYTHON[0], str(blind)], runs=1)
    assert "one_refund_per_order_id" in {v["contract"] for v in report.failure.violations}
    assert trim(report.shrunk.tape) == [0, 0, 1, 1]
