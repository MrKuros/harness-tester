"""The showdown page says what the matrix measured, and nothing else."""
import importlib.util
import shutil
from pathlib import Path

import pytest
from test_report import Page

HERE = Path(__file__).parent.parent / "conformance"
spec = importlib.util.spec_from_file_location("showdown", HERE / "showdown.py")
showdown = importlib.util.module_from_spec(spec)
spec.loader.exec_module(showdown)


def test_every_mark_comes_from_the_matrix():
    text = showdown.build(HERE / "results")
    page = Page(text)
    cells = showdown.results((HERE / "results" / "MATRIX.md").read_text())
    shown = [a["class"] for t, a in page.tags if t == "td"]
    paid = {cli: sum(e["kind"] == "effect" for e in showdown.recorded(cli)["events"]) for cli in showdown.CLIS}
    measured = [("pass" if (paid[cli] == 1 if check == showdown.LOST else cells[f"{cli} + approvals" if sc == "refund_approval" else cli, sc, check] == "✓") else "fail")
                for _, sc, check, _, _ in showdown.ROUNDS for cli in showdown.CLIS]
    assert shown == measured and len(shown) == len(showdown.ROUNDS) * 4
    inside = {link[1:] for link in page.links if link.startswith("#")}
    assert inside and inside == set(page.ids)
    assert all(link.startswith(("#", "docs/", showdown.REPO, "https://github.com/aaif-goose/goose/issues/")) for link in page.links)


def test_an_untested_cell_is_not_shown(tmp_path):
    shutil.copytree(HERE / "results", tmp_path / "r")
    matrix = tmp_path / "r" / "MATRIX.md"
    lines = matrix.read_text().splitlines()
    start = next(i for i, line in enumerate(lines) if line.startswith("### Scenario `refund_shell`"))
    row = next(i for i in range(start, len(lines)) if lines[i].startswith("| Claude Code CLI |"))
    columns = lines[row].count(" | ")
    matrix.write_text("\n".join([*lines[:row], "| Claude Code CLI | " + " | ".join(["untested"] * columns) + " |", *lines[row + 1:]]))
    with pytest.raises(SystemExit, match="untested"):
        showdown.build(tmp_path / "r")


def test_results_of_another_version_are_refused(tmp_path):
    shutil.copytree(HERE / "results", tmp_path / "r")
    matrix = tmp_path / "r" / "MATRIX.md"
    matrix.write_text(matrix.read_text().replace(showdown.version("goose"), "1.0.0"))
    with pytest.raises(SystemExit, match="Goose is now"):
        showdown.build(tmp_path / "r")
