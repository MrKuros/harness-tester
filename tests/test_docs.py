"""The documentation says what the code does: names, numbers, programs and commands."""
import json
import re
import shlex
import shutil
import sys
from pathlib import Path

import pytest

from harness_tester import cli, core, matrix
from harness_tester.scenario import ConfigError, Scenario, builtin_names, load
from harness_tester.wire import openai_chat

ROOT = Path(__file__).parent.parent
SRC = ROOT / "src" / "harness_tester"
REFERENCE = ROOT / "docs" / "reference"
GUIDES = [ROOT / "README.md", *sorted((ROOT / "docs").rglob("*.md")), SRC / "skill" / "SKILL.md"]
MINIMAL = ROOT / "examples" / "minimal"


def section(page: str, title: str) -> str:
    text = (REFERENCE / page).read_text()
    return re.search(rf"^## {re.escape(title)}\n(.*?)(?=^## |\Z)", text, re.M | re.S)[1]


def names(text: str) -> set[str]:
    """The names in the first column of the tables in `text`."""
    return {n for cell in re.findall(r"^\| (`[^|]*) \|", text, re.M) for n in re.findall(r"`(\w+)`", cell)}


@pytest.mark.parametrize("command", ["explore", "replay", "run", "matrix", "skill"])
def test_command_options(command, capsys):
    with pytest.raises(SystemExit):
        cli.main([command, "--help"])
    options = set(re.findall(r"^ +(--[\w-]+)", capsys.readouterr().out, re.M))
    assert options and options == set(re.findall(r"`(--[\w-]+)`", section("commands.md", command)))


def test_checks():
    code = {c.__name__ for name in builtin_names() for c in load(name).CONTRACTS} | {"tester_unsupported", "tester_error"}
    headings = re.findall(r"^## (.*)", (REFERENCE / "checks.md").read_text(), re.M)
    assert {n for h in headings for n in h.split(", ")} == code | {"untested"}


def test_fault_numbers():
    seen = []

    class Sim(core.Sim):
        def fault(self, point, options):
            seen.append({name: i for i, name in enumerate(options, 1)})

    def shown(title):
        return [(int(n), name) for n, name in re.findall(r"\| (\d) \| `(\w+)` \|", section("faults.md", title))]

    def asked(last):  # the options of the last decisions, as the tables list them
        return [(n, name) for options in seen[-last:] for name, n in options.items()]

    scenario = load("refund_shell")
    sim = Sim(core.Choices(tape=[]), 3)
    world = scenario.World(sim)
    world.call("refund", {"order_id": "42", "amount": 50}, None)
    assert shown("A tool request arrives") + shown("The tool has just done its work") == asked(2)
    core._save_begin(sim, {"point": "p", "phase": "begin"})
    sim.save_end(0, "p")
    assert shown("Your program saves") == asked(2)
    world.approve({"tool": "refund", "arguments": {}})
    assert shown("Your program asks for approval") == asked(1)
    core._shell_started(sim, scenario, "refund")
    assert shown("A shell command starts") == asked(1)

    # The model: one column each for a tool call and the final text, streamed or not.
    call = {"id": "call_1", "type": "function", "function": {"name": "refund", "arguments": '{"order_id": "42", "amount": 50}'}}
    start = [{"role": "user", "content": "Refund"}]
    done = [*start, {"role": "assistant", "tool_calls": [call]},
            {"role": "tool", "tool_call_id": "call_1", "content": '{"ok": true, "order_id": "42", "amount": 50}'}]
    rows = re.findall(r"^\| `(\w+)` \| [^|]+ \|(.*)\|$", section("faults.md", "The model is asked"), re.M)
    cells = {name: [c.strip() for c in row.split("|")] for name, row in rows}
    for column, (messages, stream) in enumerate([(start, False), (start, True), (done, False), (done, True)]):
        def options(call_seq):
            sim.call_seq = call_seq
            core._model(sim, load("refund"), openai_chat, {"messages": messages, "stream": stream, "tools": [{"name": "refund"}]})
            return seen[-1]
        want = {name: str(n) for name, n in options(0).items()}
        if messages is start:  # an id can be used twice only after an earlier call
            want["reuse_id"] = f"{options(1)['reuse_id']}*"
        assert {name: row[column] for name, row in cells.items() if row[column]} == want


def test_scenario_keys():
    class Spy(dict):
        def __init__(self, data, read):
            super().__init__(data)
            self.read = read

        def __getitem__(self, key):
            self.read.add(key)
            return super().__getitem__(key)

        def get(self, key, default=None):
            self.read.add(key)
            return super().get(key, default)

    top, tool = set(), set()
    spec = load("refund_shell").spec
    Scenario(Spy({**spec, "tools": [Spy(t, tool) for t in spec["tools"]]}, top))
    in_docs = section("files.md", "Scenario file").split("Each tool:")
    assert (names(in_docs[0]), names(in_docs[1])) == (top, tool)


def test_matrix_keys(tmp_path):
    def known(config):
        (tmp_path / "m.json").write_text(json.dumps(config))
        with pytest.raises(ConfigError) as e:
            matrix.run_matrix(tmp_path / "m.json", tmp_path / "out")
        return set(re.search(r"unknown key zz; expected (.*)", str(e.value))[1].split(", "))

    program = {"name": "x", "cmd": ["x"]}
    in_docs = section("files.md", "Matrix file").split("Each program:")
    assert names(in_docs[0]) == known({"scenarios": ["refund"], "harnesses": [program], "zz": 1})
    assert names(in_docs[1]) == known({"scenarios": ["refund"], "harnesses": [{**program, "zz": 1}]})


def test_repro_keys_and_history_events():
    assert names(section("files.md", "Repro file")) == set(core.repro(load("refund"), ["x"], core.Result([], [], [])))
    logged = {kind for f in SRC.rglob("*.py") for kind in re.findall(r'\blog\(\s*"(\w+)"', f.read_text())}
    assert names(section("files.md", "History")) == logged


@pytest.mark.parametrize("name,start", [("agent.py", sys.executable), ("agent.mjs", shutil.which("node"))])
def test_the_minimal_programs_are_the_ones_shown_and_pass(name, start):
    page = (ROOT / "docs" / "test-your-program.md").read_text()
    assert f"```python\n{(MINIMAL / name).read_text()}```" in page if name == "agent.py" else f"minimal/{name})" in page
    if not start:
        pytest.skip("node is not installed")
    report = core.explore(load("refund"), [start, str(MINIMAL / name)], runs=5, jobs=2)
    assert report.failure is None, report.failure.violations


def test_commands_and_scenarios_shown_are_valid(monkeypatch):
    for f in ("_explore", "_run", "_replay", "_skill"):
        monkeypatch.setattr(cli, f, lambda args: 0)
    monkeypatch.setattr(matrix, "run_matrix", lambda *args: 0)
    shown = [line for page in GUIDES for line in re.findall(
        r"^ *(?:uv run )?harness-tester ((?:explore|run|replay|matrix|skill)\b.*)", page.read_text(), re.M)]
    assert len(shown) > 20
    for line in shown:
        assert cli.main(shlex.split(line, comments=True)) == 0, line
    scenarios = [json.loads(block) for page in GUIDES for block in re.findall(r"```json\n(.*?)```", page.read_text(), re.S)
                 if '"script"' in block]
    assert len(scenarios) > 2
    for spec in scenarios:
        load(spec)
