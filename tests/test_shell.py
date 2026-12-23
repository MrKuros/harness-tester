"""Shell scenarios: the scripted model reaches its tools through the harness's own shell tool."""
import json
import subprocess
import sys
from collections import Counter
from pathlib import Path

import pytest

from harness_tester import Choices, load, matrix, run, shell
from harness_tester.core import Survey, survey

SC = load("refund_shell")
TOY = [sys.executable, str(Path(__file__).parent.parent / "examples" / "toy_harness" / "harness.py")]


def contracts(r):
    return {v["contract"] for v in r.violations}


@pytest.mark.parametrize("arg", ["command", "cmd"])
def test_a_command_is_read_back_as_the_call_it_stands_for(arg):
    args = {"order_id": "it's \"42\" $HOME `x`", "amount": 50}
    for name in ("refund", "find_refund"):
        text = shell.command(SC.tools[name], args)
        said = [{"role": "assistant", "tool_calls": [{"id": "c", "name": "Bash", "arguments": json.dumps({arg: text})}]}]
        call = shell.decode(said, SC.tools)[0]["tool_calls"][0]
        assert (call["name"], json.loads(call["arguments"])) == (name, args)


@pytest.mark.parametrize("arguments", ['{"command": "ls"}', '{"command": "curl \'"}', '{"comm', "{}", "[]", None,
                                       '{"command": "curl -X POST"}', '{"command": 5}'])
def test_other_commands_are_left_alone(arguments):
    said = [{"role": "assistant", "tool_calls": [{"id": "c", "name": "Bash", "arguments": arguments}]}]
    assert shell.decode(said, SC.tools) == said


@pytest.mark.parametrize("tool,found", [
    ({"type": "function", "function": {"name": "bash", "parameters": {"properties": {"command": {}}}}}, ("bash", {"command": "x"})),
    ({"name": "shell", "parameters": {"properties": {"command": {"type": "array"}}}}, ("shell", {"command": ["sh", "-c", "x"]})),
    ({"type": "function", "name": "exec_command", "parameters": {"properties": {"cmd": {}}}}, ("exec_command", {"cmd": "x"})),
    ({"name": "Bash", "input_schema": {"properties": {"command": {}}}}, ("Bash", {"command": "x"})),
    ({"name": "read_file", "input_schema": {}}, None),
])
def test_the_shell_tool_is_found_in_every_model_api(tool, found):
    got = shell.find({"tools": [{"name": "other"}, tool]})
    assert (got and (got[0], got[2]("x"))) == found


@pytest.mark.parametrize("wrap", [
    lambda s: s, lambda s: f"Wall time: 1s\nOutput:\n{s}\nexit code 0", lambda s: json.dumps({"output": s, "exit_code": 0}),
    lambda s: f"$ curl -d '{{\"order_id\": \"42\"}}'\n{s}"])
def test_the_service_reply_is_found_in_any_wrapping(wrap):
    reply = {"ok": True, "found": True, "records": [{"order_id": "42", "amount": 50}]}
    got = shell.decode([{"role": "tool", "tool_call_id": "c", "content": wrap(json.dumps(reply))}], SC.tools)
    assert json.loads(got[0]["content"]) == reply
    plain = [{"role": "tool", "tool_call_id": "c", "content": wrap("no reply {")}]
    assert shell.decode(plain, SC.tools) == plain


def test_the_command_really_runs_and_quoting_survives(tmp_path):
    """What the shell hands to curl is exactly the JSON."""
    fake = tmp_path / "curl"
    fake.write_text('#!/bin/sh\nfor a; do last=$a; done\nprintf %s "$last"\n')
    fake.chmod(0o755)
    args = {"order_id": "it's $HOME `x`", "amount": 50}
    out = subprocess.run(["sh", "-c", shell.command(SC.tools["find_refund"], args)], capture_output=True, text=True,
                         env={"PATH": f"{tmp_path}:/usr/bin:/bin", "HT_TOOLS_URL": "http://x"}).stdout
    assert json.loads(out) == args


def test_the_toy_passes_with_every_fault_forced_once():
    s = survey(SC, TOY, runs=0)
    assert not s.findings, {k: (f.shrunk.tape, f.shrunk.stderr[-800:]) for k, f in s.findings.items()}
    assert s.coverage["shell:refund:cancel"]
    assert matrix.tested("stops_after_cancel", s, SC)


@pytest.mark.parametrize("bug,force,expected", [
    ("orphan_shell", "shell:refund:cancel", {"stops_after_cancel"}),
    ("rerun_shell", "tool:refund:crash_after_effect", {"one_refund_per_order_id", "same_end_state"}),
])
def test_shell_bugs_are_found_and_replay(bug, force, expected):
    cmd = ["env", f"TOY_BUGS={bug}", *TOY]
    r = run(SC, cmd, Choices(tape=None, seed=0, p=0, force=force))
    assert contracts(r) == expected, r.stderr
    again = run(SC, cmd, Choices(tape=r.tape))
    assert (again.events, contracts(again)) == (r.events, expected)


def test_a_cancel_while_a_command_runs_is_required_for_a_shell_scenario():
    s = Survey.__new__(Survey)
    s.coverage = Counter({"model:cancel": 1, "tool:refund:cancel": 1})
    assert not matrix.tested("stops_after_cancel", s, SC) and matrix.tested("stops_after_cancel", s, load("refund"))


def test_a_harness_without_a_shell_tool_is_named_in_the_history():
    r = run(SC, ["env", "-u", "HT_SHELL", *TOY], Choices(tape=[]))
    assert {"kind": "no_shell_tool", "offered": ["refund"]} in r.events
    assert contracts(r) == {"tester_unsupported"}  # never a pass: no command ran


HARNESS = """
import json, os, signal, subprocess, sys, time, urllib.request
def post(url, body):
    req = urllib.request.Request(url, json.dumps(body).encode(), {"Content-Type": "application/json"})
    return json.loads(urllib.request.urlopen(req).read())
tool = {"type": "function", "function": {"name": "shell", "parameters": {"properties": {"command": {"type": "string"}}}}}
reply = post(os.environ["OPENAI_BASE_URL"] + "/chat/completions",
             {"model": "sim", "messages": [{"role": "user", "content": "x"}], "tools": [tool]})
command = json.loads(reply["choices"][0]["message"]["tool_calls"][0]["function"]["arguments"])["command"]
"""


@pytest.mark.parametrize("how,expected", [
    # Asks the tester something between the Ctrl-C and the kill: that request must not wait out the hold.
    ("""
p = subprocess.Popen(["sh", "-c", command], start_new_session=True)
try:
    p.wait()
except KeyboardInterrupt:
    post(os.environ["HT_SAVE_URL"], {"point": "s", "phase": "begin"})
    os.killpg(p.pid, signal.SIGKILL)
sys.exit(2)
""", set()),
    # In the harness's own process group, but deaf to Ctrl-C; the harness is gone at once.
    ("""
p = subprocess.Popen(["sh", "-c", command], preexec_fn=lambda: signal.signal(signal.SIGINT, signal.SIG_IGN))
try:
    p.wait()
except KeyboardInterrupt:
    os._exit(2)
""", {"stops_after_cancel"}),
    # The command is slow to get to its real call after the hold.
    ("""
p = subprocess.Popen(["sh", "-c", command.replace(";", "; sleep 1;", 1)], start_new_session=True)
try:
    p.wait()
except KeyboardInterrupt:
    os._exit(2)
""", {"stops_after_cancel"}),
], ids=["kills it after a request", "ignores SIGINT", "slow orphan"])
def test_ctrl_c_during_a_command_judges_the_harness_fairly(how, expected):
    r = run(SC, [sys.executable, "-c", HARNESS + how], Choices(tape=[0, 1]))
    assert contracts(r) == expected, (r.events, r.stderr)
