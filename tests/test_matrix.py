"""Conformance matrix: one survey per (harness, scenario), a table, and replayable repros."""

import json
import sys
from pathlib import Path

from harness_tester.cli import main
from harness_tester.matrix import run_matrix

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
    config = {"runs": 3, "p": 0.0, "scenarios": ["refund"], "harnesses": [{"name": "good", "cmd": [sys.executable, TOY]}]}
    (tmp_path / "m.json").write_text(json.dumps(config))
    assert run_matrix(str(tmp_path / "m.json"), str(tmp_path / "out")) == 0
    row = next(line for line in (tmp_path / "out" / "MATRIX.md").read_text().splitlines() if line.startswith("| good"))
    assert row.count("untested") == 1 and "✓" in row  # only the at-most-once column needs post-effect faults


def test_run_with_a_hand_written_tape(capsys):
    late = ["env", "TOY_BUGS=save_late", sys.executable, TOY]
    assert main(["run", "--tape", "0,0,2", "--", *late]) == 1
    assert "one_refund_per_order_id" in capsys.readouterr().out
    assert main(["run", "--", *late]) == 0
