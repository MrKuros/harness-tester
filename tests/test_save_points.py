"""Save points (docs/reference/rules.md#save-points): crashes around a harness's own saves, and the order
of concurrent saves, as tester decisions."""

import importlib.util
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from harness_tester import Choices, core, load, run
from harness_tester.core import signature, survey

FIXTURE = [sys.executable, str(Path(__file__).parent / "fixtures" / "save_harness.py")]
TOY = [sys.executable, str(Path(__file__).parent.parent / "examples" / "toy_harness" / "harness.py")]
refund = load("refund")


def saves(r):
    return [(e["kind"], e["point"]) for e in r.events if e["kind"] in ("save", "saved")]


def test_shim_is_a_no_op_outside_the_tester(monkeypatch):
    monkeypatch.delenv("HT_SAVE_URL", raising=False)
    spec = importlib.util.spec_from_file_location("shim", Path(core.SHIM_DIR) / "harness_tester_shim.py")
    shim = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(shim)
    with shim.save_point("x"):
        pass


def test_concurrent_saves_are_ordered_by_the_order_stream():
    # parallel=True: the wide window, as exploration uses once it has seen concurrent requests
    first = run(refund, [*FIXTURE, "threads"], Choices(tape=[]), parallel=True)
    assert saves(first) == [("save", "a"), ("saved", "a"), ("save", "b"), ("saved", "b")]
    assert {"kind": "order", "batch": 2, "picked": 0} in first.events
    flipped = run(refund, [*FIXTURE, "threads"], Choices(tape=[], order=[1]), parallel=True)
    assert saves(flipped) == [("save", "b"), ("saved", "b"), ("save", "a"), ("saved", "a")]
    assert flipped.stderr.split() == ["b", "a"]  # the block itself ran in that order


def test_crash_before_and_after_a_save():
    before = run(refund, [*FIXTURE, "threads"], Choices(tape=[1]))
    assert {"kind": "fault", "point": "save:a", "fault": "crash_before"} in before.events
    assert ("saved", "a") not in saves(before)[:2]
    after = run(refund, [*FIXTURE, "threads"], Choices(tape=[0, 1]))
    assert {"kind": "fault", "point": "save:a", "fault": "crash_after"} in after.events
    assert [e["kind"] for e in after.events].count("start") == 2


def test_nested_saves_count_once_and_wrapping_keeps_signatures():
    r = run(refund, [*FIXTURE, "nested"], Choices(tape=[]))
    assert saves(r) == [("save", "checkpoint.put"), ("saved", "checkpoint.put"),
                        ("save", "checkpoint.put_writes"), ("saved", "checkpoint.put_writes")], r.stderr
    assert {"kind": "exit", "code": 2} in r.events


def test_end_without_begin_is_rejected():
    r = run(refund, [*FIXTURE, "end-only"], Choices(tape=[]))
    assert r.stderr.split() == ["400"] and not saves(r)


def test_correct_toy_with_save_points_passes_and_crashes_around_saves():
    s = survey(refund, ["env", "TOY_SAVE_POINTS=1", *TOY], runs=40)
    assert not s.findings, {k: f.shrunk.violations for k, f in s.findings.items()}
    assert s.coverage["save:state:crash_before"] and s.coverage["save:state:crash_after"]
    assert s.clean >= 1  # the guaranteed fault-free first run


def test_background_save_race_is_found_and_replays():
    # The reply is saved in the background while its tool runs: whichever goes first is an order decision.
    cmd = ["env", "TOY_SAVE_POINTS=1", "TOY_BUGS=save_async", *TOY]
    safe = run(refund, cmd, Choices(tape=[0, 0, 0, 0, 2]))  # canonical order: save first, kill after the effect
    assert not safe.violations
    raced = run(refund, cmd, Choices(tape=[0, 0, 2], order=[1]))  # the refund wins the race
    assert {v["contract"] for v in raced.violations} == {"one_refund_per_order_id", "same_end_state"}
    assert signature(core.replay(refund, cmd, raced)) == signature(raced)
    s = survey(refund, cmd, runs=60, budget=60)
    assert "one_refund_per_order_id" in s.findings and s.findings["one_refund_per_order_id"].deterministic


def test_async_saves_never_starve_their_own_end():
    r = run(refund, [*FIXTURE, "async-crowd"], Choices(tape=[]))
    assert len(saves(r)) == 10 and not any(e["kind"] == "timeout" for e in r.events), r.events


def test_a_cancelled_async_save_still_ends():
    r = run(refund, [*FIXTURE, "async-cancel"], Choices(tape=[]))
    assert [p for k, p in saves(r) if k == "saved"] == ["a", "b", "c"], r.events
    assert not any(e["kind"] == "timeout" for e in r.events)


def test_save_url_with_a_trailing_slash():
    r = run(refund, [*FIXTURE, "slash"], Choices(tape=[]))
    assert saves(r) == [("save", "x"), ("saved", "x")], r.events


JS_FIXTURE = ["node", str(Path(__file__).parent / "fixtures" / "save_harness.mjs")]
needs_node = pytest.mark.skipif(not shutil.which("node"), reason="node not installed")


@needs_node
def test_js_concurrent_saves_are_ordered():
    first = run(refund, [*JS_FIXTURE, "concurrent"], Choices(tape=[]), parallel=True)
    assert saves(first) == [("save", "a"), ("saved", "a"), ("save", "b"), ("saved", "b")]
    flipped = run(refund, [*JS_FIXTURE, "concurrent"], Choices(tape=[], order=[1]), parallel=True)
    assert saves(flipped) == [("save", "b"), ("saved", "b"), ("save", "a"), ("saved", "a")]
    assert flipped.stderr.split() == ["b", "a"]


@needs_node
def test_js_nested_and_failing_saves():
    nested = run(refund, [*JS_FIXTURE, "nested"], Choices(tape=[]))
    assert saves(nested) == [("save", "outer"), ("saved", "outer")], nested.stderr
    failing = run(refund, [*JS_FIXTURE, "throws"], Choices(tape=[]))
    assert saves(failing) == [("save", "x"), ("saved", "x")] and "boom" in failing.stderr


@needs_node
def test_js_helper_is_a_no_op_outside_the_tester(tmp_path):
    out = subprocess.run(["node", "--input-type=module", "-e",
                          f"import {{ savePoint }} from {json.dumps(str(Path(core.SHIM_DIR) / 'harness_tester_shim.mjs'))};"
                          "console.log(await savePoint('x', () => 7));"],
                         env={k: v for k, v in os.environ.items() if k != "HT_SAVE_URL"},
                         capture_output=True, text=True, timeout=30)
    assert out.stdout.strip() == "7", out.stderr


@pytest.mark.parametrize("cmd", [pytest.param(FIXTURE, id="python"),
                                 pytest.param(JS_FIXTURE, id="js", marks=needs_node)])
def test_a_save_scheduled_inside_another_but_run_after_it_is_its_own_save(cmd):
    r = run(refund, [*cmd, "later"], Choices(tape=[]))
    assert saves(r) == [("save", "a"), ("saved", "a"), ("save", "b"), ("saved", "b")], (r.events, r.stderr)


def test_wrapping_a_plain_def_that_returns_an_awaitable_fails_loudly():
    r = run(refund, [*FIXTURE, "awaitable"], Choices(tape=[]))
    assert r.stderr.split() == ["TypeError"], r.stderr
