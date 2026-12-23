"""The script behind the GitHub Action, run the way the action runs it."""
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).parent.parent
TOY = ROOT / "examples" / "toy_harness" / "harness.py"


@pytest.mark.parametrize("command,code,said", [
    (f"{sys.executable} '{TOY}'", 0, "passed"),
    (f"env TOY_BUGS=save_late \\\n {sys.executable} '{TOY}'", 1, "found a failure"),
    ("/nonexistent/harness", 2, "could not run"),
    ("", 2, "could not run"),
    ("echo 'unclosed", 2, "could not run"),
], ids=["passes", "fails", "missing", "empty", "bad_quotes"])
def test_the_action_reports_each_outcome(tmp_path, command, code, said):
    work, temp, summary = tmp_path / "work", tmp_path / "temp", tmp_path / "summary.md"
    work.mkdir(), (temp / "ht" / "bin").mkdir(parents=True), (temp / "ht" / "out").mkdir()
    (temp / "ht" / "out" / "report.html").write_text("from an earlier use")
    (work / "harness-tester-repro.json").write_text("mine")
    tester = temp / "ht" / "bin" / "harness-tester"
    tester.write_text(f"#!/bin/sh\nexec {sys.executable} -m harness_tester.cli \"$@\"\n")
    tester.chmod(0o755)
    r = subprocess.run(["bash", str(ROOT / ".github" / "action-run.sh")], cwd=work, capture_output=True, text=True, env={
        **os.environ, "RUNNER_TEMP": str(temp), "GITHUB_STEP_SUMMARY": str(summary), "HT_ACTION_COMMAND": command,
        "HT_ACTION_SCENARIO": "refund", "HT_ACTION_RUNS": "2", "HT_ACTION_JOBS": "2" if code else ""})
    assert r.returncode == code, r.stdout + r.stderr
    assert f"### harness-tester: {said}" in summary.read_text()
    # The user's checkout is as it was, also a file with the name we would use.
    assert [f.read_text() for f in work.iterdir()] == ["mine"]
    if "unclosed" in command:
        assert "unexpected EOF" in summary.read_text()
    files = {f.name for f in (temp / "ht" / "out").iterdir()}
    assert files == {0: {"report.html"}, 1: {"report.html", "harness-tester-repro-2.json"}, 2: set()}[code]
    if code == 1:
        assert "harness-tester replay harness-tester-repro-2.json" in (temp / "ht" / "out" / "report.html").read_text()
