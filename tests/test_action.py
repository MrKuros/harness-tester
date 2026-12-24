"""The script behind the GitHub Action, run the way the action runs it."""
import os
import re
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

ROOT = Path(__file__).parent.parent
TOY = ROOT / "examples" / "toy_harness" / "harness.py"


def run_action(tmp_path, stub, command, jobs="", delay=""):
    work, temp, summary = tmp_path / "work", tmp_path / "temp", tmp_path / "summary.md"
    tester = temp / "ht" / "bin" / "harness-tester"
    tester.write_text(f"#!/bin/sh\necho \"$@\" > '{temp}/args'\n{stub}\n")
    tester.chmod(0o755)
    return subprocess.run(["bash", str(ROOT / ".github" / "action-run.sh")], cwd=work, capture_output=True, text=True, env={
        **os.environ, "RUNNER_TEMP": str(temp), "GITHUB_STEP_SUMMARY": str(summary), "HT_ACTION_COMMAND": command,
        "HT_ACTION_SCENARIO": "refund", "HT_ACTION_RUNS": "2", "HT_ACTION_JOBS": jobs, "HT_ACTION_MODEL_DELAY": delay})


@pytest.mark.parametrize("command,code,said", [
    (f"{sys.executable} '{TOY}'", 0, "passed"),
    (f"env TOY_BUGS=save_late \\\n {sys.executable} '{TOY}'", 1, "found a failure"),
    (f"{sys.executable} '{TOY}'\n# a note", 0, "passed"),
    ("/nonexistent/harness", 2, "could not run"),
    ("", 2, "could not run"),
    ("echo 'unclosed", 2, "could not run"),
], ids=["passes", "fails", "comment", "missing", "empty", "bad_quotes"])
def test_the_action_reports_each_outcome(tmp_path, command, code, said):
    work, temp, summary = tmp_path / "work", tmp_path / "temp", tmp_path / "summary.md"
    work.mkdir(), (temp / "ht" / "bin").mkdir(parents=True), (temp / "ht" / "out").mkdir()
    (temp / "ht" / "out" / "report.html").write_text("from an earlier use")
    (work / "harness-tester-repro.json").write_text("mine")
    r = run_action(tmp_path, f"exec {sys.executable} -m harness_tester.cli \"$@\"", command,
                   *(("2", "0.1") if code else ()))
    assert r.returncode == code, r.stdout + r.stderr
    assert f"### harness-tester: {said}" in summary.read_text()
    options = "--scenario refund --runs 2" + (" --jobs 2 --model-delay 0.1" if code else "")
    assert (temp / "args").read_text().startswith(f"explore {options} --out ")
    # The user's checkout is as it was, also a file with the name we would use.
    assert [f.read_text() for f in work.iterdir()] == ["mine"]
    if "unclosed" in command:
        assert "unexpected EOF" in summary.read_text()
    files = {f.name for f in (temp / "ht" / "out").iterdir()}
    assert files == {0: {"report.html"}, 1: {"report.html", "harness-tester-repro-2.json"}, 2: set()}[code]
    if code == 1:
        assert "harness-tester replay harness-tester-repro-2.json" in (temp / "ht" / "out" / "report.html").read_text()
        assert "uv tool install git+https" in summary.read_text()


def test_no_replay_line_without_a_repro(tmp_path):
    (tmp_path / "work").mkdir(), (tmp_path / "temp" / "ht" / "bin").mkdir(parents=True)
    assert run_action(tmp_path, "exit 1", "true").returncode == 1
    assert "replay" not in (tmp_path / "summary.md").read_text()


def test_action_yml_passes_every_option_to_the_script():
    text = (ROOT / "action.yml").read_text()
    for name in ("command", "scenario", "runs", "jobs", "model-delay"):
        assert f"HT_ACTION_{name.upper().replace('-', '_')}: ${{{{ inputs.{name} }}}}\n" in text


def test_version_pins_match_the_release():
    """A release bumps pyproject.toml and these pins together."""
    version = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["version"]
    for name in ("README.md", ".github/action-run.sh", "docs/get-started.md", "docs/many-programs-and-ci.md"):
        assert set(re.findall(r"harness-tester@v(\d+\.\d+\.\d+)", (ROOT / name).read_text())) == {version}, name
