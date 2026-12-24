"""`harness-tester skill`: copies the built-in guide for coding agents into a project."""
import json
import re
from pathlib import Path

import pytest

import harness_tester
from harness_tester import load
from harness_tester.cli import SKILL_DIRS, main

SKILL = Path(harness_tester.__file__).parent / "skill" / "SKILL.md"
DEFAULT = [Path(d, "harness-tester", "SKILL.md") for d in SKILL_DIRS]


@pytest.fixture(autouse=True)
def project(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)


def test_writes_once_then_is_up_to_date(capsys):
    assert main(["skill"]) == 0
    out = capsys.readouterr().out
    assert all(f"written to {f}" in out and f.read_bytes() == SKILL.read_bytes() for f in DEFAULT)
    assert main(["skill"]) == 0
    out = capsys.readouterr().out
    assert "written" not in out and all(f"up to date: {f}" in out for f in DEFAULT)


def test_a_changed_file_is_kept_unless_forced(capsys):
    mine = DEFAULT[1]
    mine.parent.mkdir(parents=True)
    mine.write_text("my own notes")
    assert main(["skill"]) == 2
    err = capsys.readouterr().err
    assert str(mine) in err and "--force" in err
    assert mine.read_text() == "my own notes" and not DEFAULT[0].exists()  # nothing half done
    assert main(["skill", "--force"]) == 0
    assert mine.read_bytes() == SKILL.read_bytes()


def test_another_folder():
    assert main(["skill", "--dir", "my/skills"]) == 0
    assert [p for p in Path().rglob("*") if p.is_file()] == [Path("my/skills/harness-tester/SKILL.md")]


def test_a_folder_that_cannot_be_made_is_exit_2():
    Path("file").write_text("")
    assert main(["skill", "--dir", "file"]) == 2


def test_the_skill_is_valid():
    text = SKILL.read_text(encoding="utf-8")
    front = re.match(r"---\nname: harness-tester\ndescription: ([^\n]+)\n---\n", text)
    assert front and len(front[1]) <= 1024 and ": " not in front[1]  # ": " would break the YAML
    assert len(text.splitlines()) < 130
    load(json.loads(re.search(r"```json\n(.*?)```", text, re.S)[1]))  # the example scenario loads
    compile(re.search(r"```python\n(.*?)```", text, re.S)[1], "adapter", "exec")
