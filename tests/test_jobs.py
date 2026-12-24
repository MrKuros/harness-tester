"""Runs side by side give the same answer as one by one, and reused results are never stale."""
import json
import os
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from harness_tester import explore, load
from harness_tester.cli import main
from harness_tester import core, matrix as matrix_module
from harness_tester.core import Result, _ahead, signature, survey

TOY = [sys.executable, str(Path(__file__).parent.parent / "examples" / "toy_harness" / "harness.py")]


def test_ahead_keeps_order_and_leaves_nothing_running():
    running, most, lock = 0, 0, threading.Lock()

    def work(n, stop=None):
        nonlocal running, most
        with lock:
            running += 1
            most = max(most, running)
        time.sleep(0.05 if n % 2 else 0.01)
        with lock:
            running -= 1
        return n

    assert list(_ahead(work, range(10), 3)) == list(range(10)) and most == 3
    started = []
    results = _ahead(lambda n, stop: (started.append(n), work(n))[1], range(100), 3)
    assert next(results) == 0
    results.close()
    assert running == 0 and len(started) <= 5
    assert list(_ahead(work, [], 3)) == []


@pytest.mark.parametrize("bug", ["", "save_late", "trust_empty_reply"])
def test_side_by_side_finds_the_same_as_one_by_one(bug):
    cmd = ["env", f"TOY_BUGS={bug}", *TOY]
    one, four = (survey(load("refund"), cmd, runs=12, jobs=j) for j in (1, 4))
    assert (one.runs, one.coverage, one.clean, one.offered) == (four.runs, four.coverage, four.clean, four.offered)
    assert list(one.findings) == list(four.findings) and bool(bug) == bool(one.findings)
    for name in one.findings:
        assert signature(one.findings[name].shrunk) == signature(four.findings[name].shrunk)
    one, four = (explore(load("refund"), cmd, runs=12, jobs=j) for j in (1, 4))
    assert one.runs == four.runs and (one.failure and one.failure.tape) == (four.failure and four.failure.tape)


def test_runs_that_get_in_each_others_way_are_redone_one_by_one(tmp_path, capsys):
    # Like a fixed port: the harness dies when another copy of it is running.
    guard = ("import fcntl, os, sys\n"
             f"f = open({str(tmp_path / 'lock')!r}, 'w'); os.set_inheritable(f.fileno(), True)\n"
             "fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)\n"
             "os.execv(sys.executable, [sys.executable, *sys.argv[1:]])\n")
    cmd = [sys.executable, "-c", guard, TOY[1]]
    report = explore(load("refund"), cmd, runs=8, jobs=4)
    assert report.failure is None and report.unconfirmed.violations
    assert main(["explore", "--runs", "8", "--jobs", "4", "--", *cmd]) == 0
    out = capsys.readouterr().out
    assert "--jobs 1" in out and "? no_self_crash" in out and "PASS" in out


def test_parallel_requests_seen_late_change_the_runs_after_them_only(monkeypatch):
    # The fifth run is the first to show parallel requests: the later ones need the wide window,
    # also those already started without it.
    def fake(scenario, cmd, choices, parallel=False, stop=None):
        n = choices.rng_seed
        time.sleep(0.02 if n == 4 else 0.001)
        fault = {"kind": "fault", "point": f"seed{n}", "fault": "wide" if parallel else "narrow"}
        return Result([], [fault], [], overlap=n == 4, parallel=parallel)

    class Seeded(core.Choices):
        def __init__(self, seed=None, **kwargs):
            super().__init__(seed=seed, **kwargs)
            self.rng_seed = seed
    monkeypatch.setattr(core, "run", fake)
    monkeypatch.setattr(core, "Choices", Seeded)
    one, four = (survey(load("refund"), [], runs=10, jobs=j) for j in (1, 4))
    assert one.coverage == four.coverage and four.overlap
    assert four.coverage["seed4:narrow"] == four.coverage["seed5:wide"] == four.coverage["seed9:wide"] == 1


def test_ctrl_c_stops_all_runs_at_once(tmp_path):
    hang = f"import os, time; open({str(tmp_path)!r} + f'/{{os.getpid()}}', 'w'); time.sleep(60)"
    script = ("import sys; from harness_tester import load\n"
              "from harness_tester.core import _ahead, run, Choices\n"
              "list(_ahead(lambda n, stop: run(load('refund'), sys.argv[1:], Choices(tape=[]), False, stop), range(9), 3))\n")
    env = {**os.environ, "TMPDIR": str(tmp_path / "tmp")}
    (tmp_path / "tmp").mkdir()
    tester = subprocess.Popen([sys.executable, "-c", script, sys.executable, "-c", hang], env=env, stderr=subprocess.DEVNULL)
    deadline = time.monotonic() + 15
    while len(pids := [p.name for p in tmp_path.iterdir() if p.name.isdigit()]) < 3 and time.monotonic() < deadline:
        time.sleep(0.05)
    tester.send_signal(signal.SIGINT)
    tester.wait(timeout=8)
    assert len(pids) == 3 and not [p for p in pids if Path(f"/proc/{p}").exists()]
    assert not list((tmp_path / "tmp").iterdir())


@pytest.fixture
def matrix(tmp_path, capsys):
    harness = tmp_path / "h" / "harness.py"
    harness.parent.mkdir()
    harness.write_text(Path(TOY[1]).read_text())

    def go(*flags, **entry):
        (tmp_path / "m.json").write_text(json.dumps({"root": ".", "runs": 1, "scenarios": ["refund"], "harnesses": [
            {"name": "toy", "cmd": ["env", "TOY_BUGS=save_late", sys.executable, "h/harness.py"], **entry}]}))
        code = main(["matrix", str(tmp_path / "m.json"), "--out", str(tmp_path / "out"), *flags])
        err = capsys.readouterr().err
        return code, "reusing" in err, (tmp_path / "out" / "MATRIX.md").read_text() if code != 2 else err
    go.harness = harness
    return go


def test_a_result_is_reused_only_while_nothing_changed(matrix):
    first = matrix("--reuse", inputs=["h"])
    assert first[:2] == (1, False)
    assert matrix("--reuse", inputs=["h"]) == (1, True, first[2])  # the same table, repro links and all
    assert matrix(inputs=["h"])[1] is False  # only when asked
    assert matrix("--reuse", inputs=["h"], note="only words")[1] is True
    assert matrix("--reuse", "--runs", "2", inputs=["h"])[1] is False
    assert matrix("--reuse", inputs=["h"], cmd=["env", "A=1", sys.executable, "h/harness.py"])[1] is False
    matrix.harness.write_text(matrix.harness.read_text() + "\n# changed\n")
    assert matrix("--reuse", inputs=["h"])[1] is False


def test_a_run_without_reuse_is_kept_for_the_next_one_with_it(matrix, monkeypatch):
    first = matrix(inputs=["h"])
    assert first[1] is False and matrix("--reuse", inputs=["h"]) == (first[0], True, first[2])

    def racy(*args, **kwargs):
        s = survey(*args, **kwargs)
        for f in s.findings.values():
            f.reproduced = f.deterministic = False
        return s
    monkeypatch.setattr(matrix_module, "survey", racy)
    matrix(inputs=["h"])
    assert matrix("--reuse", inputs=["h"])[1] is False  # the older result is gone, not shown again
    assert matrix(inputs=["nowhere"])[0] == 1  # without --reuse, a wrong input is no error


def test_a_new_environment_or_a_damaged_file_means_testing_again(matrix, monkeypatch, tmp_path):
    entry = {"inputs": ["h"], "cmd": [sys.executable, "h/harness.py"]}
    assert matrix("--reuse", **entry)[:2] == (0, False)
    monkeypatch.setenv("TOY_BUGS", "save_late")
    assert matrix("--reuse", **entry)[:2] == (1, False)
    for f in (tmp_path / ".harness-tester" / "results").iterdir():
        f.write_bytes(f.read_bytes()[:50])
    assert matrix("--reuse", **entry)[:2] == (1, False)
    assert matrix("--reuse", **entry)[:2] == (1, True)


def test_a_file_that_changes_during_the_runs_is_not_trusted(matrix, monkeypatch):
    def edited(*args, **kwargs):
        s = survey(*args, **kwargs)
        matrix.harness.write_text(matrix.harness.read_text() + "\n# edited\n")
        return s
    monkeypatch.setattr(matrix_module, "survey", edited)
    matrix("--reuse", inputs=["h"])
    assert not (matrix.harness.parent.parent / ".harness-tester" / "results").exists()


def test_what_counts_as_an_input(tmp_path):
    digest = matrix_module._digest
    package, linked = tmp_path / "node_modules" / "p", tmp_path / "linked"
    package.mkdir(parents=True), linked.mkdir()
    (package / "a.js").write_text("1"), (linked / "b").write_text("1")
    folder = tmp_path / "h"
    folder.mkdir()
    (folder / "link").symlink_to(linked), (folder / "loop").symlink_to(folder), (folder / "gone").symlink_to("nowhere")
    before = digest([package]), digest([folder])
    (package / "a.js").write_text("2"), (linked / "b").write_text("2")
    assert digest([package]) != before[0] and digest([folder]) != before[1]


def test_npm_packages_are_installed_again_when_the_lock_changes(tmp_path, monkeypatch):
    calls = []

    def npm(cmd, cwd, check):
        calls.append(cmd)
        (cwd / "node_modules").mkdir(exist_ok=True)
    monkeypatch.setattr(matrix_module.subprocess, "run", npm)
    for lock in ("1", "1", "2", "2"):
        (tmp_path / "package-lock.json").write_text(lock)
        matrix_module._npm(tmp_path)
    assert len(calls) == 2


def test_reuse_needs_declared_inputs_that_exist(matrix):
    assert [matrix("--reuse")[1] for _ in range(2)] == [False, False]
    code, _, err = matrix("--reuse", inputs=["nowhere"])
    assert code == 2 and "nowhere does not exist" in err and "running" not in err


def test_errors_and_races_are_not_kept(matrix, monkeypatch):
    broken = {"cmd": ["/nonexistent"], "inputs": ["h"]}
    assert [matrix("--reuse", **broken)[1] for _ in range(2)] == [False, False]

    def racy(*args, **kwargs):
        s = survey(*args, **kwargs)
        for f in s.findings.values():
            f.reproduced = f.deterministic = False
        return s
    monkeypatch.setattr(matrix_module, "survey", racy)
    assert [matrix("--reuse", inputs=["h"])[1] for _ in range(2)] == [False, False]
