"""Conformance matrix: one survey per (harness, scenario), a table, and replayable repros."""

import json
import subprocess
import sys
from collections import Counter
from pathlib import Path

import pytest

from harness_tester import load

from harness_tester.cli import main
from harness_tester.matrix import ConfigError, run_matrix

TOY = str(Path(__file__).parent.parent / "examples" / "toy_harness" / "harness.py")


def test_matrix_marks_failures_with_replayable_repros(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)  # run_matrix changes directory to the config's root
    config = {"runs": 30, "scenarios": ["refund"], "harnesses": [
        {"name": "good", "cmd": [sys.executable, TOY]},
        {"name": "late", "cmd": ["env", "TOY_BUGS=save_late", sys.executable, TOY]}]}
    (tmp_path / "m.json").write_text(json.dumps(config))
    assert run_matrix(str(tmp_path / "m.json"), str(tmp_path / "out"), jobs=2) == 1
    table = (tmp_path / "out" / "MATRIX.md").read_text()
    good = next(line for line in table.splitlines() if line.startswith("| good |"))
    late = next(line for line in table.splitlines() if line.startswith("| late |"))
    assert "✗" not in good and "untested" not in good
    assert "✗ [`[0, 0, 2]`](repros/late-refund-one_refund_per_order_id.json)" in late
    assert main(["replay", str(tmp_path / "out" / "repros" / "late-refund-one_refund_per_order_id.json")]) == 1


def test_untested_when_no_post_effect_fault_was_reached(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    # Asks the model once, then gives up: no refund ever happens, so no fault can follow one.
    quitter = ("import json, os, urllib.request\n"
               "urllib.request.urlopen(urllib.request.Request(os.environ['OPENAI_BASE_URL'] + '/chat/completions', "
               "json.dumps({'model': 'm', 'messages': [{'role': 'user', 'content': 'x'}]}).encode(), "
               "{'Content-Type': 'application/json'})).read()\nraise SystemExit(2)\n")
    config = {"runs": 3, "scenarios": ["refund"], "harnesses": [{"name": "quitter", "cmd": [sys.executable, "-c", quitter]}]}
    (tmp_path / "m.json").write_text(json.dumps(config))
    run_matrix(str(tmp_path / "m.json"), str(tmp_path / "out"))
    table = (tmp_path / "out" / "MATRIX.md").read_text().splitlines()
    header = [c.strip(" `") for c in next(line for line in table if line.startswith("| harness")).split("|")]
    row = [c.strip() for c in next(line for line in table if line.startswith("| quitter")).split("|")]
    assert row[header.index("one_refund_per_order_id")] == "untested"
    assert row[header.index("completes_without_faults")].startswith("✗")


def test_run_with_a_hand_written_tape(capsys):
    late = ["env", "TOY_BUGS=save_late", sys.executable, TOY]
    assert main(["run", "--tape", "0,0,2", "--", *late]) == 1
    assert "one_refund_per_order_id" in capsys.readouterr().out
    assert main(["run", "--", *late]) == 0


def test_out_is_relative_to_the_caller_and_cwd_is_restored(tmp_path, monkeypatch):
    (tmp_path / "cfg").mkdir()
    (tmp_path / "cfg" / "m.json").write_text(json.dumps(
        {"root": "..", "runs": 1, "p": 0.0, "scenarios": ["refund"], "harnesses": [{"name": "good", "cmd": [sys.executable, TOY]}]}))
    monkeypatch.chdir(tmp_path / "cfg")
    assert run_matrix("m.json", "here") == 0
    assert (tmp_path / "cfg" / "here" / "MATRIX.md").exists() and Path.cwd() == tmp_path / "cfg"


def test_config_errors_and_broken_cells(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    cfg = {"runs": 1, "p": 0.0, "scenarios": ["refund"], "harnesses": [
        {"name": "good", "cmd": [sys.executable, TOY]}, {"name": "missing", "cmd": ["/nonexistent/harness"]}]}
    (tmp_path / "m.json").write_text(json.dumps(cfg))
    assert main(["matrix", str(tmp_path / "m.json"), "--only", "nothing-matches"]) == 2
    assert "no harnesses" in capsys.readouterr().err
    assert run_matrix(str(tmp_path / "m.json"), str(tmp_path / "out")) == 1  # the broken cell, not a crash
    table = (tmp_path / "out" / "MATRIX.md").read_text()
    assert "| missing | error |" in table and "| good | ✓ |" in table


def test_a_failed_setup_is_an_error_in_the_table(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "m.json").write_text(json.dumps({"runs": 1, "p": 0.0, "scenarios": ["refund"], "harnesses": [
        {"name": "good", "cmd": [sys.executable, TOY]}, {"name": "bad", "cmd": ["true"], "setup": ["false"]}]}))
    assert run_matrix("m.json", "out") == 1
    table = (tmp_path / "out" / "MATRIX.md").read_text()
    assert "| bad | error |" in table and "| good | ✓ |" in table and "could not run: CalledProcessError" in table


def test_scenarios_with_the_same_file_name_are_refused(tmp_path):
    (tmp_path / "m.json").write_text(json.dumps({"scenarios": ["a-b.json", "a_b.json"], "harnesses": [{"name": "x", "cmd": ["true"]}]}))
    with pytest.raises(ConfigError, match="scenario names"):
        run_matrix(str(tmp_path / "m.json"), str(tmp_path / "out"))


def test_failed_setup_is_redone(tmp_path, monkeypatch):
    from harness_tester import matrix
    monkeypatch.chdir(tmp_path)
    (tmp_path / "req.txt").write_text("")
    calls = []

    def fake_run(cmd, **kw):
        calls.append(cmd[:2])
        if len(calls) == 2:  # the first install fails after the venv exists
            raise subprocess.CalledProcessError(1, cmd)
        if cmd[1] == "venv":
            Path(cmd[-1], "bin").mkdir(parents=True, exist_ok=True)
            Path(cmd[-1], "bin", "python").touch()

    monkeypatch.setattr(matrix.subprocess, "run", fake_run)
    monkeypatch.setattr(matrix.shutil, "which", lambda _: "/usr/bin/uv")
    with pytest.raises(subprocess.CalledProcessError):
        matrix._venv(Path("req.txt"))
    matrix._venv(Path("req.txt"))
    assert calls == [["uv", "venv"], ["uv", "pip"], ["uv", "venv"], ["uv", "pip"]]
    matrix._venv(Path("req.txt"))
    assert len(calls) == 4  # done: cached


def test_at_most_once_needs_both_post_effect_faults_of_its_own_tool():
    from harness_tester.core import Survey
    from harness_tester.matrix import tested
    scenario = load({"name": "two", "task": "t", "script": [{"content": "Done."}], "tools": [
        {"name": "a", "description": "", "input_schema": {}, "once_per": ["x"]},
        {"name": "b", "description": "", "input_schema": {}, "once_per": ["x"]}]})
    s = Survey(runs=5, contracts=[], coverage=Counter({"tool:a:lost_ack": 3, "tool:a:crash_after_effect": 1,
                                                       "tool:b:lost_ack": 2}))
    assert tested("one_a_per_x", s, scenario) and not tested("one_b_per_x", s, scenario)


def test_bad_tapes_are_rejected(capsys):
    for bad in ("-1", "0,,2", "x"):
        with pytest.raises(SystemExit):
            main(["run", f"--tape={bad}", "--", sys.executable, TOY])
    assert "expected comma-separated integers" in capsys.readouterr().err


def test_old_repro_warns(tmp_path, capsys):
    late = ["env", "TOY_BUGS=save_late", sys.executable, TOY]
    repro = {"scenario": load("refund").spec, "harness": late, "tape": [0, 0, 2],
             "violations": [{"contract": "one_refund_per_order_id", "detail": "effect ('refund', '42') happened 2 times"}]}
    (tmp_path / "old.json").write_text(json.dumps(repro))
    assert main(["replay", str(tmp_path / "old.json")]) == 1
    assert "older harness-tester" in capsys.readouterr().err


def test_replay_marks_tell_a_different_history_from_a_lost_failure():
    from types import SimpleNamespace as F

    from harness_tester.matrix import _mark
    assert _mark(F(deterministic=True, reproduced=True)) == ""
    assert _mark(F(deterministic=False, reproduced=True)) == " ≈"
    assert _mark(F(deterministic=False, reproduced=False)) == " ⚠"


def test_a_harness_can_ask_for_more_runs_and_the_cli_overrides_it(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    config = {"runs": 2, "p": 0.0, "scenarios": ["refund"], "harnesses": [
        {"name": "few", "cmd": [sys.executable, TOY]}, {"name": "more", "runs": 4, "cmd": [sys.executable, TOY]}]}
    (tmp_path / "m.json").write_text(json.dumps(config))
    run_matrix(str(tmp_path / "m.json"), str(tmp_path / "out"))
    table = (tmp_path / "out" / "MATRIX.md").read_text()
    assert "**few**: 22 runs" in table and "**more**: 24 runs" in table  # plus a clean run and 19 forced ones
    run_matrix(str(tmp_path / "m.json"), str(tmp_path / "out"), runs=1)
    assert "**more**: 21 runs" in (tmp_path / "out" / "MATRIX.md").read_text()


def test_recovery_counts_as_tested_only_when_every_injected_mistake_ran_alone():
    from collections import Counter

    from harness_tester.core import Survey
    from harness_tester.matrix import tested
    s = Survey(runs=5, contracts=[], coverage=Counter({"model:malformed_args": 2, "model:empty_reply": 1}))
    s.only_mistakes = Counter({"malformed_args": 2})
    assert not tested("recovers_from_model_mistakes", s, None)
    s.only_mistakes["empty_reply"] = 1
    assert tested("recovers_from_model_mistakes", s, None)


def test_a_harness_can_limit_its_scenarios(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    config = {"runs": 1, "p": 0.0, "scenarios": ["refund", "refund_approval"], "harnesses": [
        {"name": "plain", "cmd": [sys.executable, TOY]},  # no list: skips scenarios with approvals
        {"name": "approving", "scenarios": ["refund_approval"], "cmd": ["env", "TOY_APPROVALS=1", sys.executable, TOY]}]}
    (tmp_path / "m.json").write_text(json.dumps(config))
    run_matrix(str(tmp_path / "m.json"), str(tmp_path / "out"))
    approval = (tmp_path / "out" / "MATRIX.md").read_text().split("### Scenario `refund_approval`")[1]
    assert "| plain |" not in approval and "| approving |" in approval
    plain = (tmp_path / "out" / "MATRIX.md").read_text().split("### Scenario `refund_approval`")[0]
    assert "| plain |" in plain and "| approving |" not in plain


@pytest.mark.parametrize("bad", ["refund_approval", ["refund_pair"]])  # a string; a name not in the config
def test_a_rows_scenarios_are_checked(tmp_path, monkeypatch, bad):
    monkeypatch.chdir(tmp_path)
    config = {"scenarios": ["refund", "refund_approval"],
              "harnesses": [{"name": "x", "scenarios": bad, "cmd": [sys.executable, TOY]}]}
    (tmp_path / "m.json").write_text(json.dumps(config))
    with pytest.raises(ConfigError):
        run_matrix(str(tmp_path / "m.json"), str(tmp_path / "out"))


def test_scenarios_with_a_lookup_are_opt_in(tmp_path):
    cfg = {"root": str(Path(__file__).parent.parent), "runs": 0, "scenarios": ["refund", "refund_lookup"],
           "harnesses": [{"name": "giveup", "cmd": [sys.executable, "-c", "raise SystemExit(2)"]}]}
    (tmp_path / "m.json").write_text(json.dumps(cfg))
    run_matrix(str(tmp_path / "m.json"), str(tmp_path / "out"), jobs=1)
    text = (tmp_path / "out" / "MATRIX.md").read_text()
    assert "Scenario `refund`" in text and "Scenario `refund_lookup`" in text
    assert text.split("Scenario `refund_lookup`")[1].count("| giveup |") == 0


def test_shell_scenarios_are_opt_in(tmp_path, monkeypatch):
    from harness_tester import matrix
    spec = {**load("refund").spec, "name": "sh", "shell": True}
    (tmp_path / "sh.json").write_text(json.dumps(spec))
    (tmp_path / "m.json").write_text(json.dumps({"scenarios": [str(tmp_path / "sh.json")],
                                                 "harnesses": [{"name": "h", "cmd": ["true"]}]}))
    monkeypatch.setattr(matrix, "survey", lambda *a, **k: pytest.fail("ran"))
    with pytest.raises(ValueError, match="nothing to run"):  # not a green result for a harness that never ran
        run_matrix(str(tmp_path / "m.json"), str(tmp_path / "out"))


@pytest.mark.parametrize("extra", [{"env": {"A": "1"}}, {"scenario": ["refund"]}])
def test_unknown_keys_are_refused(tmp_path, extra):
    config = {"scenarios": ["refund"], "harnesses": [{"name": "h", "cmd": ["true"], **extra}]}
    (tmp_path / "m.json").write_text(json.dumps(config))
    with pytest.raises(ValueError, match="unknown key"):
        run_matrix(str(tmp_path / "m.json"), str(tmp_path / "out"))


def test_a_skipped_scenario_is_named_and_the_model_delay_is_used(tmp_path, monkeypatch, capsys):
    from harness_tester import matrix
    delays = []

    def survey(scenario, cmd, **kw):
        delays.append(scenario.model_delay)
        raise OSError(f"{Path.home()}/secret/agent")
    monkeypatch.setattr(matrix, "survey", survey)
    (tmp_path / "m.json").write_text(json.dumps({"scenarios": ["refund", "refund_approval"], "harnesses": [
        {"name": "h", "cmd": ["true"], "model_delay": 0.1}]}))
    assert run_matrix(str(tmp_path / "m.json"), str(tmp_path / "out")) == 1
    assert delays == [0.1] and "skipping refund_approval for h" in capsys.readouterr().err
    assert str(Path.home()) not in (tmp_path / "out" / "MATRIX.md").read_text()


def test_a_rows_setup_runs_before_its_command(monkeypatch):
    from harness_tester import matrix
    calls = []
    monkeypatch.setattr(matrix.subprocess, "run", lambda cmd, **kw: calls.append((cmd, kw.get("check"))))
    cmd = matrix._setup({"setup": ["{python}", "install.py"], "cmd": ["{python}", "harness.py"]})
    assert calls == [(["python3", "install.py"], True)] and cmd == ["python3", "harness.py"]
