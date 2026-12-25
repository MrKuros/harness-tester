"""Core plumbing: connection attribution, order keys, rejected requests."""

import json
import os
import shutil
import signal
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from harness_tester import Choices, core, load, run
from harness_tester.cli import main


def test_connection_accepted_after_a_kill_belongs_to_the_killed_process():
    sim = core.Sim(Choices(tape=[]), 0)
    sim.killed = True  # between the kill and the restart
    called = []
    server = core._serve(sim, lambda *a: called.append(a) or (200, {}))
    try:
        url = f"http://127.0.0.1:{server.server_address[1]}/refunds"
        with pytest.raises((urllib.error.URLError, ConnectionError)):
            urllib.request.urlopen(urllib.request.Request(url, b"{}", {"Content-Type": "application/json"}), timeout=5)
    finally:
        server.shutdown()
        server.server_close()
    assert called == []


def test_order_key_ignores_jsonrpc_ids_and_meta():
    a = {"jsonrpc": "2.0", "id": 7, "method": "tools/call",
         "params": {"name": "refund", "arguments": {"order_id": "1"}, "_meta": {"idempotency_key": "x"}}}
    b = {**a, "id": "9f1c", "params": {**a["params"], "_meta": {"idempotency_key": "y"}}}
    assert core._stable(a) == core._stable(b)
    assert core._stable({**a, "params": {**a["params"], "arguments": {"order_id": "2"}}}) != core._stable(a)


def test_rejected_model_requests_are_in_the_history():
    script = ("import json, os, urllib.request\n"
              "url = os.environ['OPENAI_BASE_URL'] + '/chat/completions'\n"
              "req = urllib.request.Request(url, json.dumps({'messages': 'oops'}).encode(),"
              " {'Content-Type': 'application/json'})\n"
              "try:\n    urllib.request.urlopen(req)\nexcept Exception:\n    pass\n"
              "raise SystemExit(2)\n")
    r = run(load("refund"), [sys.executable, "-c", script], Choices(tape=[]))
    rejected = [e for e in r.events if e["kind"] == "model_rejected"]
    assert rejected and rejected[0]["api"] == "openai_chat" and "messages" in rejected[0]["reason"]


def test_unknown_tool_paths_are_in_the_history():
    script = ("import os, urllib.request\n"
              "try:\n    urllib.request.urlopen(urllib.request.Request(os.environ['HT_TOOLS_URL'] + '/refundz', b'{}'))\n"
              "except Exception:\n    pass\nraise SystemExit(2)\n")
    r = run(load("refund"), [sys.executable, "-c", script], Choices(tape=[]))
    assert {"kind": "not_found", "method": "POST", "path": "/refundz"} in r.events


@pytest.mark.parametrize("offered, expected", [
    (["DeferredToolPlaceholder", "mcp__pay__refund"], "mcp__pay__refund"),  # Claude Code's MCP namespacing
    (["refund", "mcp__pay__refund"], "refund"),  # an exact match wins
    (["mcp__a__refund", "mcp__b__refund"], "refund"),  # ambiguous: keep the scripted name
    (["mcp__pay__refund_all"], "refund"),
    ([], "refund"),
])
def test_tool_name_follows_the_offered_mcp_name(offered, expected):
    anthropic_style = {"tools": [{"name": n, "input_schema": {}} for n in offered]}
    chat_style = {"tools": [{"type": "function", "function": {"name": n}} for n in offered]}
    assert core._tool_name("refund", anthropic_style) == expected
    assert core._tool_name("refund", chat_style) == expected


@pytest.mark.parametrize("fault, name", [(0, "refund"), (5, "refund_v2")])  # 5 = unknown_tool, not streamed
def test_a_tool_offered_in_a_responses_namespace_is_called_with_that_namespace(fault, name):
    from harness_tester.wire import openai_responses
    body = {"model": "m", "input": "x", "tools": [
        {"type": "function", "name": "exec_command"},
        {"type": "namespace", "name": "mcp__pay", "tools": [{"type": "function", "name": "refund"}]}]}
    sim = core.Sim(Choices(tape=[fault]), 3)
    status, reply = core._model(sim, load("refund"), openai_responses, body)
    call = reply["output"][0]
    assert (status, call["name"], call["namespace"]) == (200, name, "mcp__pay")


def test_replay_uses_the_window_the_run_started_with(monkeypatch):
    # Recorded with the narrow window, the staggered requests don't batch: 43 goes first and is killed
    # after its effect. Replayed with the wide window they would batch and 42 would go first.
    monkeypatch.setattr(core, "ARRIVAL_WINDOW", 0.05)
    monkeypatch.setattr(core, "PARALLEL_WINDOW", 0.4)
    cmd = ["env", "STAGGER=0.15", sys.executable, str(Path(__file__).parent / "fixtures" / "stagger_harness.py")]
    recorded = run(load("refund"), cmd, Choices(tape=[0, 2]))
    assert not recorded.parallel
    again = core.replay(load("refund"), cmd, recorded)
    assert core.signature(again) == core.signature(recorded)
    assert core.repro(load("refund"), cmd, recorded)["parallel"] is False


@pytest.mark.parametrize("own_session", ["", pytest.param("setsid ", marks=pytest.mark.skipif(
    not (os.path.exists("/proc/self/environ") and shutil.which("setsid")), reason="needs Linux"))])
def test_children_left_behind_neither_hang_the_run_nor_outlive_it(tmp_path, own_session):
    # The background sleep keeps the stderr it inherited open; the exit must still be seen at once.
    pidfile = tmp_path / "pid"
    cmd = ["sh", "-c", f"{own_session}sleep 60 & echo $! > {pidfile}; sleep 0.2; exit 2"]
    started = time.monotonic()
    r = run(load("refund"), cmd, Choices(tape=[]))
    assert time.monotonic() - started < 10
    assert {"kind": "exit", "code": 2} in r.events and not any(e["kind"] == "timeout" for e in r.events)
    pid = int(pidfile.read_text())
    for _ in range(50):  # the kill is immediate; reaping by init may take a moment
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            break
        time.sleep(0.1)
    else:
        pytest.fail("the harness's child survived the run")


BAD_BODIES = [
    {"model": "m", "messages": [{"role": "user", "content": [{"type": "text", "text": 5}]}]},
    {"model": "m", "messages": [{"role": "assistant", "content": None, "tool_calls": "x"}]},
    {"model": "m", "messages": [{"role": "assistant", "tool_calls": [{"id": ["a"], "function": {}}]},
                                {"role": "tool", "tool_call_id": ["a"], "content": "x"}]},
    {"model": "m", "messages": [{"role": "user", "content": "hi"}], "tools": [{"function": "x"}, 5]},
]


def test_garbage_from_the_harness_is_its_own_fault_not_a_tester_error():
    script = ("import json, os, sys, urllib.request\n"
              "base = os.environ['OPENAI_BASE_URL']\n"
              "for path, body in json.loads(sys.argv[1]):\n"
              "    req = urllib.request.Request(base + path, json.dumps(body).encode(), {'Content-Type': 'application/json'})\n"
              "    try:\n        urllib.request.urlopen(req)\n    except Exception:\n        pass\n"
              "mcp = urllib.request.Request(os.environ['HT_MCP_URL'], json.dumps({'jsonrpc': '2.0', 'id': 1, "
              "'method': 'tools/call', 'params': {'name': ['refund'], 'arguments': {}}}).encode(),"
              " {'Content-Type': 'application/json'})\n"
              "try:\n    urllib.request.urlopen(mcp)\nexcept Exception:\n    pass\n"
              "raise SystemExit(2)\n")
    requests = [["/chat/completions", b] for b in BAD_BODIES] + [["/responses", {"input": [{"type": "function_call_output", "call_id": ["x"]}]}]]
    r = run(load("refund"), [sys.executable, "-c", script, json.dumps(requests)], Choices(tape=[]))
    kinds = [e["kind"] for e in r.events]
    assert "tester_error" not in kinds, r.events
    assert {v["contract"] for v in r.violations} == {"completes_without_faults"}


def test_tester_side_problems_replace_the_harness_verdict():
    script = ("import json, os, urllib.request\n"
              "req = urllib.request.Request(os.environ['OPENAI_BASE_URL'] + '/responses', json.dumps("
              "{'model': 'm', 'input': 'hi', 'previous_response_id': 'resp_1'}).encode(), {'Content-Type': 'application/json'})\n"
              "try:\n    urllib.request.urlopen(req)\nexcept Exception:\n    pass\n"
              "raise SystemExit(1)\n")
    r = run(load("refund"), [sys.executable, "-c", script], Choices(tape=[]))
    assert {v["contract"] for v in r.violations} == {"tester_unsupported"}


def test_scenario_tool_paths_win_over_model_and_mcp_routes():
    spec = json.loads((Path(core.__file__).parent / "scenarios" / "refund.json").read_text())
    spec["tools"][0]["http"] = "/sms/v1/messages"
    script = ("import json, os, urllib.request\n"
              "urllib.request.urlopen(urllib.request.Request(os.environ['HT_TOOLS_URL'] + '/sms/v1/messages', "
              "json.dumps({'order_id': '42', 'amount': 50}).encode(), {'Content-Type': 'application/json'}))\n"
              "raise SystemExit(2)\n")
    r = run(load(spec), [sys.executable, "-c", script], Choices(tape=[]))
    assert any(e["kind"] == "effect" for e in r.events), r.events


def test_unreadable_request_bodies_are_rejected_and_logged():
    script = ("import http.client, os, sys\n"
              "host, port = os.environ['HT_TOOLS_URL'].split('//')[1].split(':')\n"
              "for length in ['nope', str(10**12)]:\n"
              "    c = http.client.HTTPConnection(host, int(port), timeout=5)\n"
              "    c.putrequest('POST', '/refunds'); c.putheader('Content-Length', length); c.endheaders()\n"
              "    print(c.getresponse().status, file=sys.stderr)\n"
              "raise SystemExit(2)\n")
    r = run(load("refund"), [sys.executable, "-c", script], Choices(tape=[]))
    assert [e["kind"] for e in r.events].count("bad_request") == 2
    assert r.stderr.split() == ["400", "413"]


@pytest.mark.parametrize("argv", [["run", "--window", "-0.001"], ["explore", "--runs", "0"],
                                  ["explore", "--out", "/nonexistent/dir/repro.json"]])
def test_cli_rejects_bad_numbers_and_paths_up_front(argv):
    with pytest.raises(SystemExit) as e:
        main([*argv, "--", sys.executable, "-c", "pass"])
    assert e.value.code == 2


def test_contracts_count_effects_with_list_valued_fields():
    from harness_tester.contracts import at_most_once
    check = at_most_once("once", lambda e: (e["tool"], e["args"]["tags"]))
    events = [{"kind": "effect", "tool": "t", "args": {"tags": ["a", {"b": 1}]}}] * 2
    assert check(events) and "2 times" in check(events)[0]["detail"]


def test_fault_probability_falls_with_each_pass_of_the_same_kind_of_point():
    sim = core.Sim(Choices(seed=1, p=1.0), max_faults=10**6)
    sim.crash = lambda: None
    # p=1: the first pass of each kind always faults, whatever the point's name
    assert sim.fault("tool:refund", ["fail_before_effect", "crash_before_effect"])
    assert sim.fault("tool:refund", ["lost_ack", "crash_after_effect"])  # after the effect: its own kind
    assert sim.fault("save:a", ["crash_before"])
    hits = sum(bool(sim.fault(f"save:{i}", ["crash_before"])) for i in range(2000))  # the same kind: p/k
    assert 4 < hits < 14  # about ln(2000) ~ 7.6


@pytest.mark.parametrize("tape, fault", [([5], "unknown_tool"), ([6], "missing_args"), ([7], "empty_reply")])
def test_model_mistakes_are_injected_and_survived_by_the_reference(tape, fault):
    toy = [sys.executable, str(Path(__file__).parent.parent / "examples" / "toy_harness" / "harness.py")]
    r = run(load("refund"), toy, Choices(tape=tape))
    assert {"kind": "fault", "point": "model", "fault": fault} in r.events and not r.violations
    reply = next(e for e in r.events if e["kind"] == "model_reply")
    if fault == "unknown_tool":
        assert reply["tool_calls"][0]["name"] == "refund_v2"
    if fault == "empty_reply":
        assert reply == {"kind": "model_reply", "content": "", "tool_calls": []}
    effects = [e for e in r.events if e["kind"] == "effect"]
    assert len(effects) == 1 and effects[0]["args"] == {"order_id": "42", "amount": 50}


def test_a_harness_that_gives_up_on_a_model_mistake_fails_recovery_only():
    script = ("import json, os, urllib.request\n"
              "req = urllib.request.Request(os.environ['OPENAI_BASE_URL'] + '/chat/completions', json.dumps("
              "{'model': 'm', 'messages': [{'role': 'user', 'content': 'x'}], 'tools': [{'name': 'refund'}]}).encode(), "
              "{'Content-Type': 'application/json'})\n"
              "urllib.request.urlopen(req).read()\nraise SystemExit(2)\n")
    r = run(load("refund"), [sys.executable, "-c", script], Choices(tape=[5]))
    assert {v["contract"] for v in r.violations} == {"recovers_from_model_mistakes"}


def test_unknown_tool_name_is_never_one_the_harness_offers():
    body = {"tools": [{"name": "mcp__pay__refund"}, {"name": "mcp__pay__refund_v2"}]}
    sim = core.Sim(Choices(tape=[5]), 3)
    spec = json.loads((Path(core.__file__).parent / "scenarios" / "refund.json").read_text())
    from harness_tester.wire import anthropic
    out = core._model(sim, load(spec), anthropic, {"model": "m", "max_tokens": 9, "stream": False, **body,
                                                     "messages": [{"role": "user", "content": "x"}]})
    assert out[1]["content"][0]["name"] == "mcp__pay__refund_v2_v2"


def test_shrinking_drops_a_mistake_that_does_not_matter():
    toy = ["env", "TOY_BUGS=trust_empty_reply", sys.executable,
           str(Path(__file__).parent.parent / "examples" / "toy_harness" / "harness.py")]
    failing = run(load("refund"), toy, Choices(tape=[4, 7]))
    assert "recovers_from_model_mistakes" in {v["contract"] for v in failing.violations}
    shrunk = core.shrink(load("refund"), toy, failing, contract="recovers_from_model_mistakes")
    assert core.trim(shrunk.tape) == [7]


def test_anthropic_rejects_an_empty_turn_before_the_last_message():
    from harness_tester.wire import anthropic
    with pytest.raises(ValueError, match="non-empty content"):
        anthropic.parse({"model": "m", "max_tokens": 9, "messages": [
            {"role": "user", "content": "x"}, {"role": "assistant", "content": []}, {"role": "user", "content": "go"}]})
    anthropic.parse({"model": "m", "max_tokens": 9, "messages": [  # a final empty assistant turn is allowed
        {"role": "user", "content": "x"}, {"role": "assistant", "content": []}]})


def test_streamed_empty_chat_reply_starts_with_empty_text_like_the_real_api():
    from harness_tester.wire import openai_chat
    first = json.loads(openai_chat.render_stream("", [], "m")[0].decode()[6:])
    assert first["choices"][0]["delta"]["content"] == ""


def test_a_forced_fault_is_injected_once_and_replays_from_the_tape():
    toy = [sys.executable, str(Path(__file__).parent.parent / "examples" / "toy_harness" / "harness.py")]
    r = run(load("refund"), toy, Choices(tape=[], force="empty_reply"))
    assert [e["fault"] for e in r.events if e["kind"] == "fault"] == ["empty_reply"]
    assert core.trim(r.tape) == [7]
    assert core.signature(core.replay(load("refund"), toy, r)) == core.signature(r)


TOY = [sys.executable, str(Path(__file__).parent.parent / "examples" / "toy_harness" / "harness.py")]


@pytest.mark.parametrize("kind", ["cancel", "cancel_then_fail", "cancel_then_lost_ack"])
def test_ctrl_c_ends_the_run_without_restart_and_the_reference_stops(kind):
    r = run(load("refund"), TOY, Choices(tape=[], force=kind))
    kinds = [e["kind"] for e in r.events]
    assert "cancel" in kinds and kinds.count("start") == 1 and not r.violations, r.events
    assert {"kind": "exit", "code": -2} in r.events  # Python's default for an uncaught Ctrl-C


def test_a_harness_that_ignores_ctrl_c_is_caught():
    r = run(load("refund"), ["env", "TOY_BUGS=ignore_cancel", *TOY], Choices(tape=[], force="cancel"))
    assert {v["contract"] for v in r.violations} == {"stops_after_cancel"}
    assert [e for e in r.events if e["kind"] == "effect"][0].get("late") is True


def test_a_harness_that_never_exits_after_ctrl_c_is_reported_as_not_stopping(monkeypatch):
    monkeypatch.setattr(core, "CANCEL_GRACE", 1.0)
    script = ("import json, os, signal, time, urllib.request\n"
              "signal.signal(signal.SIGINT, signal.SIG_IGN)\n"
              "req = urllib.request.Request(os.environ['OPENAI_BASE_URL'] + '/chat/completions', json.dumps("
              "{'model': 'm', 'messages': [{'role': 'user', 'content': 'x'}]}).encode(), {'Content-Type': 'application/json'})\n"
              "urllib.request.urlopen(req).read()\ntime.sleep(20)\n")
    started = time.monotonic()
    r = run(load("refund"), [sys.executable, "-c", script], Choices(tape=[], force="cancel"))
    assert time.monotonic() - started < 10
    assert {v["contract"] for v in r.violations} == {"stops_after_cancel"}
    assert any("long after Ctrl-C" in v["detail"] for v in r.violations)


def test_the_grace_after_ctrl_c_is_counted_from_the_ctrl_c(monkeypatch):
    monkeypatch.setattr(core, "INCARNATION_TIMEOUT", 2.0)
    monkeypatch.setattr(core, "CANCEL_GRACE", 3.0)
    script = ("import json, os, signal, time, urllib.request\n"
              "signal.signal(signal.SIGINT, signal.SIG_IGN)\n"
              "time.sleep(1.5)\n"  # the Ctrl-C comes 1.5 s into the 2 s budget
              "req = urllib.request.Request(os.environ['OPENAI_BASE_URL'] + '/chat/completions', json.dumps("
              "{'model': 'm', 'messages': [{'role': 'user', 'content': 'x'}]}).encode(), {'Content-Type': 'application/json'})\n"
              "urllib.request.urlopen(req).read()\ntime.sleep(1.5)\nraise SystemExit(2)\n")  # cleans up in 1.5 s
    r = run(load("refund"), [sys.executable, "-c", script], Choices(tape=[], force="cancel"))
    assert not any(e["kind"] == "timeout" for e in r.events), r.events


def test_save_points_are_not_held_after_ctrl_c():
    # A begin the Ctrl-C interrupted never sends its end; nothing may wait for it.
    script = ("import json, os, signal, urllib.request\n"
              "signal.signal(signal.SIGINT, signal.SIG_IGN)\n"
              "def post(url, body):\n"
              "    urllib.request.urlopen(urllib.request.Request(url, json.dumps(body).encode(), {'Content-Type': 'application/json'})).read()\n"
              "chat = os.environ['OPENAI_BASE_URL'] + '/chat/completions'\n"
              "post(chat, {'model': 'm', 'messages': [{'role': 'user', 'content': 'x'}]})\n"
              "post(os.environ['HT_SAVE_URL'], {'point': 'state', 'phase': 'begin'})\n"
              "post(chat, {'model': 'm', 'messages': [{'role': 'user', 'content': 'x'}]})\n"
              "raise SystemExit(2)\n")
    r = run(load("refund"), [sys.executable, "-c", script], Choices(tape=[], force="cancel"))
    assert not any(e["kind"] == "timeout" for e in r.events) and {"kind": "exit", "code": 2} in r.events, r.events


APPROVING_TOY = ["env", "TOY_APPROVALS=1", *TOY]


@pytest.mark.parametrize("force", [None, "deny", "crash_while_waiting"])
def test_approval_desk_with_the_reference(force):
    r = run(load("refund_approval"), APPROVING_TOY, Choices(tape=[], force=force))
    assert not r.violations, r.violations
    answers = [e["approved"] for e in r.events if e["kind"] == "approval"]
    assert answers[-1] is True and answers.count(False) == (force == "deny")


def test_approval_bugs_are_caught():
    ignored = run(load("refund_approval"), ["env", "TOY_BUGS=ignore_deny", *APPROVING_TOY], Choices(tape=[], force="deny"))
    assert {v["contract"] for v in ignored.violations} == {"only_approved_effects"}
    never_asked = run(load("refund_approval"), TOY, Choices(tape=[]))
    assert {v["contract"] for v in never_asked.violations} == {"only_approved_effects"}


@pytest.mark.parametrize("bugs,contracts", [([], set()), (["env", "TOY_BUGS=ask_again"], {"one_refund_per_order_id"})],
                         ids=["reference", "ask_again"])
def test_a_second_different_answer_after_a_kill(bugs, contracts):
    # Yes, killed right after the refund, then no when asked again: the first answer must stand.
    r = run(load("refund_approval"), [*bugs, *APPROVING_TOY], Choices(tape=[], force=["crash_after_effect", "deny"]))
    assert {v["contract"] for v in r.violations} == contracts, r.violations
    assert [e["approved"] for e in r.events if e["kind"] == "approval"][:2] == ([True, False] if bugs else [True])


def test_hiding_paths_matches_whole_folder_names_longest_first(monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path / "al"))
    monkeypatch.chdir(tmp_path)  # the working folder holds home, not the other way round
    assert core._private(f"{tmp_path}/al/x {tmp_path}/alice/y") == "~/x ./alice/y"
    assert core._private(["python", f"{tmp_path}/al/h.py"]) == ["python", "~/h.py"]


def test_repros_do_not_carry_the_users_home_or_working_folder(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    home = os.path.expanduser("~")
    r = core.Result(tape=[], events=[], violations=[], stderr=f'File "{home}/x/y.py"\nFile "{tmp_path}/z.py"')
    out = core.repro(load("refund"), ["true"], r)["stderr"]
    assert home not in out and str(tmp_path) not in out and "~/x/y.py" in out and "./z.py" in out


def test_survey_forces_every_fault_the_clean_run_could_have_injected():
    from harness_tester.core import survey
    s = survey(load("refund"), TOY, runs=0)
    assert s.runs == 19 and s.clean == 1  # 1 clean + 16 forced (each fault at each point, alone) + 2 combinations
    assert all(n >= 1 for n in s.coverage.values()) and len(s.coverage) == 16
    assert s.coverage["model:cancel"] and s.coverage["tool:refund:cancel"]  # the same fault at two points


def test_survey_forces_a_second_different_answer_when_there_is_a_desk():
    from harness_tester.core import survey
    s = survey(load("refund_approval"), ["env", "TOY_BUGS=ask_again", *APPROVING_TOY], runs=0)
    assert "one_refund_per_order_id" in s.findings  # only the forced yes, kill, no run finds it


# Retries each model request after exactly retry-after-ms, like the OpenAI, Anthropic and Vercel SDKs.
EXACT_WAITER = (
    "import json, os, sys, threading, time, urllib.request, urllib.error\n"
    "def ask(tag):\n"
    "    for _ in range(3):\n"
    "        req = urllib.request.Request(os.environ['OPENAI_BASE_URL'] + '/chat/completions', json.dumps(\n"
    "            {'model': 'm', 'messages': [{'role': 'user', 'content': os.environ['HT_TASK'] + tag}]}).encode(),\n"
    "            {'Content-Type': 'application/json'})\n"
    "        try:\n"
    "            return urllib.request.urlopen(req, timeout=10).read()\n"
    "        except urllib.error.HTTPError as e:\n"
    "            time.sleep(float(e.headers.get('retry-after-ms', 0)) / 1000)\n"
    "ts = [threading.Thread(target=ask, args=(t,)) for t in sys.argv[1:]]\n"
    "[t.start() for t in ts]; [t.join() for t in ts]\n")


@pytest.mark.parametrize("tags", [[""], ["", " "]], ids=["alone", "two_at_once"])
def test_a_retry_after_exactly_retry_after_ms_is_on_time(monkeypatch, tags):
    # On a busy machine the second thread can start late. Past the window it would arrive after the
    # 429, and then being told no is right.
    monkeypatch.setattr(core, "ARRIVAL_WINDOW", 0.3)
    # Two at once: the sibling queued behind the 429 did not ignore it, and must not be told no.
    for _ in range(3):
        r = run(load("refund"), [sys.executable, "-c", EXACT_WAITER, *tags], Choices(tape=[], force="rate_limited"))
        assert not any(e["kind"] == "early_retry" for e in r.events), r.events
        assert sum(e["kind"] == "model_call" for e in r.events) == len(tags) + 1


def test_the_approval_desk_accepts_mcp_tool_names():
    script = ("import json, os, urllib.request\n"
              "print(urllib.request.urlopen(urllib.request.Request(os.environ['HT_APPROVAL_URL'], json.dumps("
              "{'tool': 'mcp__pay__refund', 'arguments': {'order_id': '42', 'amount': 50}}).encode())).read().decode())\n"
              "raise SystemExit(2)\n")
    r = run(load("refund_approval"), [sys.executable, "-c", script], Choices(tape=[]))
    assert any(e["kind"] == "approval" and e["tool"] == "refund" and e["approved"] for e in r.events), r.events


@pytest.mark.parametrize("scenario", ["refund", "refund_pair"])
def test_time_the_tester_holds_requests_does_not_count_toward_a_hang(monkeypatch, scenario):
    # Windows much longer than the hang limit: the toy's requests wait ~2 windows each in the
    # tester, far past the limit (more than twice it with refund_pair), yet the harness itself is quick.
    monkeypatch.setattr(core, "ARRIVAL_WINDOW", 0.6)
    monkeypatch.setattr(core, "INCARNATION_TIMEOUT", 1.0)
    toy = [sys.executable, str(Path(__file__).parent.parent / "examples" / "toy_harness" / "harness.py")]
    r = run(load(scenario), toy, Choices(tape=[]))
    assert "timeout" not in [e["kind"] for e in r.events] and not r.violations, r.violations


def test_a_harness_that_hangs_is_still_called_hung(monkeypatch):
    monkeypatch.setattr(core, "INCARNATION_TIMEOUT", 0.5)
    r = run(load("refund"), [sys.executable, "-c", "import time; time.sleep(30)"], Choices(tape=[]))
    assert "no_self_crash" in {v["contract"] for v in r.violations}


@pytest.mark.parametrize("bug,scenario", [("save_late", "refund"), ("key_by_call_id", "refund_pair")])
def test_exploration_is_the_same_whatever_the_hash_seed(tmp_path, bug, scenario):
    # docs/history.md "Validating the tool itself", item 6: set and dict order inside the tester (string hashing
    # is randomized per process) must never change which faults are tried or what is found.
    toy = str(Path(__file__).parent.parent / "examples" / "toy_harness" / "harness.py")
    repros = []
    for hash_seed in ("0", "4242"):
        out = tmp_path / f"repro-{hash_seed}.json"
        subprocess.run([sys.executable, "-m", "harness_tester.cli", "explore", "--runs", "20", "--scenario", scenario,
                        "--out", str(out), "--", "env", f"TOY_BUGS={bug}", sys.executable, toy],
                       env={**os.environ, "PYTHONHASHSEED": hash_seed}, capture_output=True, check=False)
        repro = json.loads(out.read_text())
        repros.append({k: repro[k] for k in ("tape", "order", "violations", "events")})
    assert repros[0] == repros[1]


@pytest.mark.parametrize("cmd", [
    [sys.executable, str(Path(__file__).parent.parent / "examples" / "toy_harness" / "harness.py")],
    ["env", "TOY_BUGS=no_retry", sys.executable, str(Path(__file__).parent.parent / "examples" / "toy_harness" / "harness.py")],
    ["env", "TOY_BUGS=no_backoff", sys.executable, str(Path(__file__).parent.parent / "examples" / "toy_harness" / "harness.py")],
], ids=["reference", "no_retry", "no_backoff"])
def test_a_rate_limit_is_ridden_out_by_the_reference_only(cmd):
    r = run(load("refund"), cmd, Choices(tape=[], force="rate_limited"))
    assert [e["fault"] for e in r.events if e["kind"] == "fault"] == ["rate_limited"]
    assert {v["contract"] for v in r.violations} == (set() if cmd[0] != "env" else {"survives_one_error"})
    assert any(e["kind"] == "early_retry" for e in r.events) == ("TOY_BUGS=no_backoff" in cmd)


def test_the_lookup_service_reports_earlier_effects_and_makes_none():
    script = ("import json, os, urllib.request\n"
              "def post(path, body):\n"
              "    req = urllib.request.Request(os.environ['HT_TOOLS_URL'] + path, json.dumps(body).encode(), {'Content-Type': 'application/json'})\n"
              "    return json.loads(urllib.request.urlopen(req).read())\n"
              "before = post('/refunds/find', {'order_id': '42'})\n"
              "post('/refunds', {'order_id': '42', 'amount': 50})\n"
              "after = post('/refunds/find', {'order_id': '42', 'note': 'extra'})\n"
              "assert not before['found'] and after['found'] and after['records'] == [{'order_id': '42', 'amount': 50}], (before, after)\n"
              "raise SystemExit(2)\n")
    r = run(load("refund_lookup"), [sys.executable, "-c", script], Choices(tape=[]))
    assert [e["found"] for e in r.events if e["kind"] == "lookup"] == [0, 1], r.stderr
    assert sum(e["kind"] == "effect" for e in r.events) == 1


# Saves its task 0.1 s after it starts, in the background, as Claude Code does. After a kill it exits 0
# only if the task was saved.
LATE_SAVER = (
    "import json, os, pathlib, sys, threading, time, urllib.request\n"
    "saved = pathlib.Path(os.environ['HT_WORKDIR'], 'task')\n"
    "if saved.exists(): sys.exit(3)\n"
    "threading.Thread(target=lambda: (time.sleep(0.1), saved.touch()), daemon=True).start()\n"
    "urllib.request.urlopen(urllib.request.Request(os.environ['OPENAI_BASE_URL'] + '/chat/completions', json.dumps(\n"
    "    {'model': 'm', 'messages': [{'role': 'user', 'content': 'x'}]}).encode(), {'Content-Type': 'application/json'}))\n")


def test_a_model_delay_gives_a_background_save_time_and_stays_in_the_repro():
    cmd, crash = [sys.executable, "-c", LATE_SAVER], [3]
    assert run(load("refund"), cmd, Choices(tape=crash)).events[-1] != {"kind": "exit", "code": 3}  # not saved yet
    slow = load("refund", 0.4)
    r = run(slow, cmd, Choices(tape=crash))
    assert r.events[-1] == {"kind": "exit", "code": 3}, r.events
    assert load(core.repro(slow, cmd, r)["scenario"]).model_delay == 0.4


# Starts a server in a session of its own that writes a file as soon as this process dies, as opencode v2 does.
WITH_SERVER = (
    "import os, pathlib, subprocess, sys, urllib.request\n"
    "started = pathlib.Path(os.environ['HT_WORKDIR'], 'started')\n"
    "if started.exists(): sys.exit(2)\n"
    "started.touch()\n"
    "server = 'import sys, pathlib; print(flush=True); sys.stdin.read(); pathlib.Path(sys.argv[1]).touch()'\n"
    "p = subprocess.Popen([sys.executable, '-c', server, sys.argv[1]], stdin=subprocess.PIPE, stdout=subprocess.PIPE,\n"
    "                     start_new_session=True)\n"
    "p.stdout.readline()\n"
    "urllib.request.urlopen(os.environ['OPENAI_BASE_URL'] + '/chat/completions', b'{\"model\": \"m\", \"messages\": "
    "[{\"role\": \"user\", \"content\": \"x\"}]}')\n")


@pytest.mark.skipif(not os.path.exists("/proc/self/environ"), reason="needs Linux")
def test_a_kill_leaves_a_server_of_the_harness_no_time_to_save(tmp_path, monkeypatch):
    find = core._started_in
    slow = lambda workdir: (time.sleep(0.2), find(workdir))[1]  # a busy machine  # noqa: E731
    monkeypatch.setattr(core, "_started_in", slow)
    kill = os.kill
    monkeypatch.setattr(os, "kill", lambda pid, sig: (time.sleep(0.2 * (sig == signal.SIGKILL)), kill(pid, sig)))
    r = run(load("refund"), [sys.executable, "-c", WITH_SERVER, str(tmp_path / "saved")], Choices(tape=[3]))
    assert any(e["kind"] == "crash" for e in r.events), (r.events, r.stderr)
    assert not (tmp_path / "saved").exists()


def test_the_model_delay_does_not_count_against_the_harness(monkeypatch):
    monkeypatch.setattr(core, "INCARNATION_TIMEOUT", 3.0)  # two model calls: 4 s of waiting
    r = run(load("refund", 2.0), TOY, Choices(tape=[]))
    assert r.violations == [], r.events


@pytest.mark.parametrize("delay", [-1, 11, "abc", None, True])
def test_a_bad_model_delay_is_refused(delay):
    with pytest.raises(ValueError, match="model_delay"):
        load({**load("refund").spec, "model_delay": delay})


def _harness(tmp_path, body):
    (tmp_path / "h.py").write_text(body)
    return [sys.executable, str(tmp_path / "h.py")]


def test_explore_shows_what_the_harness_printed_and_keeps_the_delay(tmp_path, capsys):
    cmd = _harness(tmp_path, "import sys\nprint('to stdout')\nsys.exit('to stderr')\n")
    out = tmp_path / "r.json"
    assert main(["explore", "--runs", "1", "--model-delay", "0.1", "--out", str(out), "--", *cmd]) == 1
    text = capsys.readouterr().out
    assert "to stdout" in text and "to stderr" in text
    assert json.loads(out.read_text())["scenario"]["model_delay"] == 0.1
    page = tmp_path / "r.html"
    main(["run", "--model-delay", "0.1", "--html", str(page), "--", *cmd])
    assert "--model-delay 0.1" in page.read_text()


@pytest.mark.parametrize("text, violations", [("panic: boom\n\ngoroutine 1 [running]:\nmain.main()", 1),
    ("panic: boom\n\ngoroutine 1 [running]:\n" + "main.f()\n" * 5000, 1), ("gave up", 0)])
def test_a_go_panic_is_a_crash(tmp_path, text, violations):
    r = run(load("refund"), _harness(tmp_path, f"import sys\nprint({text!r}, file=sys.stderr)\nsys.exit(2)\n"), Choices(tape=[]))
    assert sum(v["contract"] == "no_self_crash" for v in r.violations) == violations


def test_a_proxy_does_not_get_the_tester_requests(monkeypatch):
    monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:9")
    monkeypatch.setenv("http_proxy", "http://127.0.0.1:9")
    monkeypatch.setenv("NO_PROXY", "corp.example")
    assert run(load("refund"), TOY, Choices(tape=[])).violations == []


def test_private_paths_are_hidden_everywhere_in_a_repro(tmp_path):
    home = os.path.expanduser("~")
    body = f"import sys\nprint({home!r} + '/secret/x' + 'y' * 3985, file=sys.stderr)\nsys.exit(1)\n"
    r = run(load("refund"), _harness(tmp_path, body), Choices(tape=[]))
    r.events.append({"kind": "effect", "args": {"cwd": f"{home}/secret"}, "n": 1})
    text = json.dumps(core.repro(load("refund"), ["true"], r))
    assert core._private(f"{home}-old/x {home}. {home}") == f"{home}-old/x ~. ~"
    assert home not in text and '"~/secret"' in text and os.path.basename(home) + "/secret" not in text


@pytest.mark.parametrize("request_, limited", [
    ({"parallel_tool_calls": False}, True), ({"tool_choice": {"type": "auto", "disable_parallel_tool_use": True}}, True),
    ({"parallel_tool_calls": True}, False), ({"tool_choice": "auto"}, False), ({}, False)])
def test_one_call_at_a_time_when_the_request_says_so(request_, limited):
    from harness_tester.wire import openai_chat
    sim = core.Sim(Choices(tape=[]), 0)
    body = {"messages": [{"role": "user", "content": "x"}], "tools": [{"name": "refund"}], **request_}
    reply = core._model(sim, load("refund_pair"), openai_chat, body)[1]
    assert len(reply["choices"][0]["message"]["tool_calls"]) == (1 if limited else 2)


@pytest.mark.parametrize("body, wants", [
    ({"response_format": {"type": "json_schema"}}, True), ({"text": {"format": {"type": "json_object"}}}, True),
    ({"output_config": {"format": {"type": "json_schema"}}}, True), ({"output_format": {"type": "json_schema"}}, True),
    ({"response_format": {"type": "text"}, "output_config": {"effort": "low"}}, False)])
def test_a_json_reply_format_is_answered_only_with_json(body, wants):
    from harness_tester.wire import openai_chat
    for content, bad in [("Refund issued.", wants), ('{"done": true}', False)]:
        sim = core.Sim(Choices(tape=[]), 0)
        ask = {"messages": [{"role": "user", "content": "x"}], "tools": [{"name": "refund"}], **body}
        scenario = load({**load("refund").spec, "script": [{"content": content}]})
        assert (core._model(sim, scenario, openai_chat, ask)[0] == 400) is bad
        assert any(e["kind"] == "unsupported" for e in sim.events) is bad


@pytest.mark.parametrize("ask, answer", [
    ({}, "OK."), ({"response_format": {"type": "json_schema"}}, "{}"),
    ({"tools": [{"name": "refund"}], "tool_choice": "none"}, "OK."),
    ({"tools": [{"name": "refund"}], "tool_choice": {"type": "none"}}, "OK.")])
def test_a_request_that_wants_no_tool_call_gets_none(ask, answer):
    from harness_tester.wire import openai_chat
    sim = core.Sim(Choices(tape=[]), 0)
    status, reply = core._model(sim, load("refund"), openai_chat, {"messages": [{"role": "user", "content": "x"}], **ask})
    message = reply["choices"][0]["message"]
    assert (status, message["content"], message.get("tool_calls")) == (200, answer, None)
    assert [e["kind"] for e in sim.events] == ["model_call", "no_tools_offered", "model_reply"]


def test_a_tool_the_harness_did_not_offer_is_noted():
    from harness_tester.wire import openai_chat
    sim = core.Sim(Choices(tape=[]), 0)
    core._model(sim, load("refund"), openai_chat, {"messages": [{"role": "user", "content": "x"}], "tools": [{"name": "pay"}]})
    assert {"kind": "tool_not_offered", "tool": "refund", "offered": ["pay"]} in sim.events


def test_a_scenario_without_once_per_gets_a_note(tmp_path, capsys):
    spec = json.loads(json.dumps(load("refund").spec))
    del spec["tools"][0]["once_per"]
    (tmp_path / "s.json").write_text(json.dumps(spec))
    assert main(["run", "--scenario", str(tmp_path / "s.json"), "--", *TOY]) == 0
    assert "once_per" in capsys.readouterr().err


@pytest.mark.parametrize("args", [["run"], ["explore", "--runs", "3", "--jobs", "2"], ["matrix"]], ids=lambda a: a[0])
def test_sigterm_also_ends_the_harness(tmp_path, args):
    started = tmp_path / "started"
    cmd = [sys.executable, "-c", "import os, sys, time; open(sys.argv[1], 'a').write(f'{os.getpid()}\\n'); time.sleep(60)",
           str(started)]
    (tmp_path / "m.json").write_text(json.dumps({"scenarios": ["refund", "refund_pair"], "harnesses": [
        {"name": "a", "cmd": cmd}, {"name": "b", "cmd": cmd}]}))
    rest = [str(tmp_path / "m.json"), "--jobs", "2", "--out", str(tmp_path / "o")] if args == ["matrix"] else ["--", *cmd]
    tester = subprocess.Popen([sys.executable, "-m", "harness_tester.cli", *args, *rest], cwd=tmp_path,
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        deadline = time.monotonic() + 20
        while not (started.exists() and started.read_text().endswith("\n")) and time.monotonic() < deadline:
            time.sleep(0.05)
        tester.terminate()
        assert tester.wait(timeout=15) == 143
        for pid in started.read_text().split():
            with pytest.raises(ProcessLookupError):
                os.kill(int(pid), 0)
    finally:
        tester.kill()
