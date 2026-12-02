"""End-to-end: the tester against toy harnesses in two languages, plus the bug zoo.

This is the "test the tests" layer: a correct harness must never fail, every
planted bug must be found, shrunk, and replayed identically.
"""

import shutil
import sys
from pathlib import Path

import pytest

from harness_tester import Choices, explore, run
from harness_tester import refund
from harness_tester.core import signature, trim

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
    "no_idempotency": "one_refund_per_order",
    "key_at_exec": "one_refund_per_order",
    "save_late": "one_refund_per_order",
    "no_arg_validation": "no_self_crash",
    "exit0_on_giveup": "honest_outcome",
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
    assert "one_refund_per_order" in {v["contract"] for v in r.violations}


def test_overlapping_requests_are_detected():
    cmd = [sys.executable, str(Path(__file__).parent / "fixtures" / "parallel_harness.py")]
    assert any(run(refund, cmd, Choices(tape=[])).overlap for _ in range(10))


def test_toy_harness_is_sequential():
    assert not any(run(refund, PYTHON, Choices(seed=s)).overlap for s in range(10))
