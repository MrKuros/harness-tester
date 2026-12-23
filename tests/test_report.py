"""The HTML report: safe, self-contained, and true to the run it shows."""
import json
import os
import re
import subprocess
import sys
from html.parser import HTMLParser
from pathlib import Path

import pytest

from harness_tester import Choices, load, report, run
from harness_tester.cli import main

TOY = [sys.executable, str(Path(__file__).parent.parent / "examples" / "toy_harness" / "harness.py")]
VOID = {"meta", "br"}


class Page(HTMLParser):
    """Collects tags, ids, links and text; fails on tags that do not nest."""
    def __init__(self, text):
        super().__init__()
        self.open, self.ids, self.links, self.tags, self.text = [], [], [], [], ""
        self.feed(text)
        assert self.open in ([], ["html"])

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        self.tags.append((tag, attrs))
        self.ids += [attrs["id"]] if attrs.get("id") else []
        self.links += [attrs["href"]] if "href" in attrs else []
        if tag not in VOID:
            self.open.append(tag)

    def handle_endtag(self, tag):
        assert self.open.pop() == tag

    def handle_data(self, data):
        self.text += data


def self_contained(text):
    page = Page(text)
    assert not [a for _, a in page.tags if "src" in a or a.get("href", "#")[0] != "#"]
    assert not re.search(r"url\(|@import|https?://", text)
    return page


def test_everything_a_harness_controls_is_escaped():
    evil = '<script>alert(1)</script>"\'><img src=x>\ud800'
    events = [{"kind": "start", "n": 0}, {"kind": "model_reply", "content": evil, "tool_calls": []},
              {"kind": "model_reply", "content": None, "tool_calls": [{"id": evil, "name": evil}]},
              {"kind": "not_found", "method": evil, "path": evil}, {"kind": "tool_request", "tool": evil},
              {"kind": "effect", "tool": evil, "args": {evil: evil}}, {"kind": "effect", "tool": evil, "args": evil},
              {"kind": "model_rejected", "reason": evil}, {"kind": evil, evil: evil}, {"kind": "exit", "code": 1}]
    block = report.run_block([{"contract": evil, "detail": evil}], events, {}, evil, evil, evil, evil, evil, evil, folded=True)
    table = report.table(evil, evil, [evil], [(evil, evil, [("fail", evil, evil)])])
    page = self_contained(report.page(evil, evil, block + table, ok=False))
    page.text.encode()  # no broken characters left to fail the write
    assert [t for t, _ in page.tags if t in ("script", "img")] == ["script"]  # only the page's own


def test_a_kill_and_a_second_refund_are_shown():
    r = run(load("refund"), ["env", "TOY_BUGS=save_late", *TOY], Choices(tape=[0, 0, 2]))
    text = report.timeline(r.events, load("refund").spec)
    steps = [(a.get("class"), t) for a, t in zip([a for t, a in Page(text).tags if t == "li"],
                                                 re.findall(r"<span>(.*?)</span>", text))]
    assert [t for _, t in steps] == [
        "Harness starts", "Asks the model (1 message)", "Model asks for refund", "Calls refund with key 1",
        "refund happens: order_id 42, amount 50", "Killed right after it happened", "Harness starts again",
        "Asks the model (1 message)", "Model asks for refund", "Calls refund with key 2",
        "refund happens a second time: order_id 42, amount 50", "Asks the model (3 messages)",
        "Model says: Refund issued for order 42.", "Harness exits with 0: says it is done"]
    assert [t for c, t in steps if "bad" in c] == ["refund happens a second time: order_id 42, amount 50"]


def effects(*args, spec=None):
    text = report.timeline([{"kind": "effect", "tool": "refund", "args": a} for a in args], spec or load("refund").spec)
    return ["bad" in a["class"] for t, a in Page(text).tags if t == "li"]


def test_red_follows_the_scenario_not_the_exact_arguments():
    first = {"order_id": "42", "amount": 50}
    assert effects(first, {"order_id": "42", "amount": 50.0}, {**first, "note": "x"}, {**first, "order_id": "43"}) == [
        False, True, True, False]
    twice = {"tools": [{"name": "refund"}], "script": [{"tool_calls": [{"name": "refund", "arguments": first}] * 2}]}
    assert effects(first, first, first, spec=twice) == [False, False, True]


def test_the_users_folders_and_terminal_codes_stay_out(monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path / "me"))
    secret = str(tmp_path / "me" / "secret")
    block = report.run_block([{"contract": "c", "detail": secret}], [{"kind": "not_found", "path": secret}], {}, "x", "0",
                             f"\x1b[?25l\x1b]0;title\x07\x1b[31m{secret}\x1b[0m", secret, secret, secret)
    text = block + report.table("n", secret, ["c"], [("h", secret, [("none", "error", "")])]) + report.page(secret, secret, "", True)
    assert str(tmp_path) not in text and "~/secret" in text
    assert "\x1b" not in text and "title\x07" not in text and "?25l" not in text


def test_a_copied_command_works_for_paths_under_home(monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path / "my home"))
    args = [f"{tmp_path}/my home/a b.sh", f"DIR={tmp_path}/my home/x", "it's", ""]
    line = report.command(["printf", "%s\\n", *args])
    assert str(tmp_path) not in line
    out = subprocess.run(["bash", "-c", line], capture_output=True, text=True, env={**os.environ}).stdout
    assert out == "\n".join(args) + "\n"


def test_save_points_and_delivery_order_are_told_apart():
    text = Page(report.timeline([{"kind": "save", "point": "s"}, {"kind": "saved", "point": "s"}], {})).text
    assert "Starts saving s" in text and "Saved s" in text
    assert [report.decisions([1], []), report.decisions([], [1, 2]), report.decisions([0, 1], [2])] == [
        "1", "order 1,2", "0,1 order 2"]


def test_a_replay_that_differs_is_said_on_the_page():
    assert report.replay_note(True, True) == ""
    assert "some steps differ" in report.replay_note(False, True) and "timing" in report.replay_note(False, False)


def test_every_fault_the_tester_knows_has_words():
    source = (Path(report.__file__).parent / "core.py").read_text() + (Path(report.__file__).parent / "scenario.py").read_text()
    named = set(re.findall(r'fault == "(\w+)"', source)) | {"deny", "crash_before", "crash_after", "stream_cut", "unknown_tool"}
    assert named <= set(report.FAULTS)


@pytest.mark.parametrize("bug,code,word", [("", 0, "passed"), ("save_late", 1, "failed")])
def test_the_commands_write_a_page(tmp_path, capsys, bug, code, word):
    harness = ["--", "env", f"TOY_BUGS={bug}", *TOY]
    out, repro = tmp_path / "run.html", tmp_path / "repro.json"
    assert main(["run", "--tape", "0,0,2", "--html", str(out), *harness]) == code
    page = self_contained(out.read_text())
    assert f"refund: {word}" in page.text and "harness-tester run --scenario refund --tape 0,0,2 -- env" in page.text
    assert str(Path.home()) not in out.read_text()
    assert main(["explore", "--runs", "3", "--out", str(repro), "--html", str(out), *harness]) == code
    assert f"refund: {word}" in self_contained(out.read_text()).text
    if code:
        assert main(["replay", "--html", str(out), str(repro)]) == 1
        assert "harness-tester replay" in self_contained(out.read_text()).text


def test_a_missing_folder_is_reported_before_the_runs(capsys):
    with pytest.raises(SystemExit):
        main(["run", "--html", "/nonexistent/x.html", "--", "true"])
    assert "--html" in capsys.readouterr().err


def test_a_report_that_cannot_be_written_does_not_hide_the_verdict(tmp_path, capsys):
    with pytest.raises(SystemExit):
        main(["run", "--html", str(tmp_path), "--", "true"])
    (tmp_path / "loop").symlink_to("loop")
    assert main(["run", "--tape", "0,0,2", "--html", str(tmp_path / "loop"), "--", "env", "TOY_BUGS=save_late", *TOY]) == 1
    out = capsys.readouterr()
    assert "FAIL" in out.out and "no report written" in out.err


def test_a_replay_finds_home_inside_an_env_argument(monkeypatch, tmp_path, capsys):
    monkeypatch.setenv("HOME", str(tmp_path))
    (tmp_path / "toy.py").write_text(Path(TOY[1]).read_text())
    repro = tmp_path / "repro.json"
    cmd = ["env", f"CHECK={tmp_path}/toy.py", "TOY_BUGS=save_late", "sh", "-c", f'exec {sys.executable} "$CHECK"']
    assert main(["explore", "--runs", "1", "--out", str(repro), "--", *cmd]) == 1
    assert "CHECK=~/toy.py" in json.loads(repro.read_text())["harness"]
    assert main(["replay", str(repro)]) == 1
    assert "REPRODUCED" in capsys.readouterr().out


def test_a_matrix_with_only_errors_is_not_green(tmp_path, capsys):
    (tmp_path / "m.json").write_text(json.dumps({"root": ".", "scenarios": ["refund"], "harnesses": [
        {"name": "gone", "cmd": ["/nonexistent"]}]}))
    assert main(["matrix", str(tmp_path / "m.json"), "--out", str(tmp_path / "out")]) == 1
    text = (tmp_path / "out" / "report.html").read_text()
    assert "<header class=fail>" in text and "FileNotFoundError" in self_contained(text).text


def test_the_matrix_page_links_every_failure_to_its_run(tmp_path, capsys):
    (tmp_path / "m.json").write_text(json.dumps({"root": ".", "runs": 2, "scenarios": ["refund", "refund_lookup"], "harnesses": [
        {"name": "good", "cmd": TOY}, {"name": "bad <b>", "cmd": ["env", "TOY_BUGS=save_late", *TOY], "note": "n"},
        {"name": "gone", "cmd": ["/nonexistent"]}]}))
    assert main(["matrix", str(tmp_path / "m.json"), "--out", str(tmp_path / "out")]) == 1
    page = self_contained((tmp_path / "out" / "report.html").read_text())
    assert page.links and {link[1:] for link in page.links} <= set(page.ids)
    assert len(page.ids) == len(set(page.ids)) == len(list((tmp_path / "out" / "repros").iterdir()))
    assert "harness-tester replay out/repros/bad_b-refund-one_refund_per_order_id.json" in page.text
    assert "bad <b>" in page.text and "error" in page.text and "refund_lookup" not in page.text  # nobody ran it
