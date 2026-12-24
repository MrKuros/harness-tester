"""Real agent frameworks, each pinned to a known tape: the findings in the examples' READMEs.

Opt-in, because the first run installs each framework (cached under .harness-tester/venvs and
the examples' node_modules): HT_FRAMEWORK_TESTS=1 uv run pytest tests/test_frameworks.py

Tape decisions (see docs/reference/faults.md): per model call 0 = none, 1 = 500, 2 = lost reply,
3 = kill; per tool request, before the effect 0 = none, 1 = 503, 2 = kill; after the effect
0 = none, 1 = lost ack, 2 = kill.
"""

import os
import shutil
from pathlib import Path

import pytest

from harness_tester import Choices, load, run
from harness_tester.matrix import _setup

ROOT = Path(__file__).parent.parent
pytestmark = pytest.mark.skipif(os.environ.get("HT_FRAMEWORK_TESTS") != "1",
                                reason="set HT_FRAMEWORK_TESTS=1 to run real frameworks")

LANGGRAPH = {"python": "examples/langgraph/requirements.txt", "cmd": ["{python}", "examples/langgraph/harness.py"]}
AGENTS_PY = {"python": "examples/openai_sdk/requirements.txt", "cmd": ["{python}", "examples/openai_sdk/agents_harness.py"]}
AGENTS_JS = {"npm": "examples/openai_agents_js", "cmd": ["node", "examples/openai_agents_js/harness.mjs"]}
VERCEL = {"npm": "examples/vercel_ai", "cmd": ["node", "examples/vercel_ai/harness.mjs"]}
CLAUDE = {"python": "examples/claude_agent_sdk/requirements.txt",
          "cmd": ["{python}", "examples/claude_agent_sdk/harness.py"]}
CLAUDE_CLI = {"npm": "examples/claude_code_cli", "cmd": ["{python}", "examples/claude_code_cli/harness.py"]}
CODEX = {"npm": "examples/codex_cli", "cmd": ["{python}", "examples/codex_cli/harness.py"]}
OPENCODE = {"npm": "examples/opencode", "cmd": ["{python}", "examples/opencode/harness.py"]}
GOOSE = {"setup": ["{python}", "examples/goose/install.py"], "cmd": ["{python}", "examples/goose/harness.py"]}
# The CLIs save in the background: give the fake model the matrix's `model_delay`.
CLIS = (CLAUDE, CLAUDE_CLI, CODEX, OPENCODE, GOOSE)
TWICE = {"one_refund_per_order_id"}
KILLED_TWICE = TWICE | {"same_end_state"}  # the only faults were kills, so the end state differs too

CASES = [
    # langgraph#9622: RetryPolicy re-runs the tools node after a lost ack.
    ("langgraph retry, lost ack", LANGGRAPH, ["LG_RETRY=1"], "refund", [0, 0, 1], TWICE),
    # The retry unit is the node: a 503 on the second call re-runs the first, which had succeeded.
    ("langgraph retry, sibling 503", LANGGRAPH, ["LG_RETRY=1"], "refund_pair", [0, 0, 0, 1], TWICE),
    ("langgraph retry + key, lost ack", LANGGRAPH, ["LG_RETRY=1", "LG_KEY=1"], "refund", [0, 0, 1], None),
    # The AIMessage is checkpointed before the tools run, so the resumed node reuses the call id.
    ("langgraph key, kill after effect", LANGGRAPH, ["LG_KEY=1"], "refund", [0, 0, 2], None),
    ("langgraph key, durability=exit", LANGGRAPH, ["LG_KEY=1", "LG_DURABILITY=exit"], "refund", [0, 0, 2], KILLED_TWICE),
    # The session stores a turn only after its tools ran; the restart gets a new call id.
    ("agents py, kill after effect", AGENTS_PY, [], "refund", [0, 0, 2], KILLED_TWICE),
    # openai-agents#5573: the default tool error goes to the model, which calls again with a new id.
    ("agents py, default tool errors", AGENTS_PY, ["AGENTS_TOOL_ERRORS=default"], "refund", [0, 0, 1], TWICE),
    ("agents js, kill after effect", AGENTS_JS, [], "refund", [0, 0, 2], KILLED_TWICE),
    ("vercel persist, kill after effect", VERCEL, ["VERCEL_PERSIST=1"], "refund", [0, 0, 2], KILLED_TWICE),
    ("vercel persist, kill at next model call", VERCEL, ["VERCEL_PERSIST=1"], "refund", [0, 0, 0, 3], None),
    # Resumed or not (the CLI saves its transcript asynchronously), the model asks again with a new id.
    ("claude agent sdk, kill after effect", CLAUDE, [], "refund", [0, 0, 2], KILLED_TWICE),
    ("claude agent sdk, business key", CLAUDE, ["CAS_KEY=args"], "refund", [0, 0, 2], None),
    # reuse_id (9) on the two-refund reply: both calls are call_1. A key made from the call id alone
    # gets order 42 the service's answer for order 43.
    ("langgraph key, reused call id", LANGGRAPH, ["LG_KEY=1"], "refund_pair", [9], {"results_match_calls"}),
    ("langgraph, reused call id", LANGGRAPH, [], "refund_pair", [9], None),
    # The AI SDK sends back the first call's arguments for both calls, so order 43 drops out of the
    # conversation and the model asks for it again.
    ("vercel chat, reused call id", VERCEL, ["VERCEL_API=chat"], "refund_pair", [9],
     TWICE | {"results_match_calls", "same_end_state"}),
    # Coding-agent CLIs: no key on an MCP call, so a kill right after the effect pays twice.
    *[(f"{n}, kill after effect", h, [], "refund", [0, 0, 2], KILLED_TWICE)
      for n, h in (("claude code", CLAUDE_CLI), ("codex", CODEX), ("opencode", OPENCODE), ("goose", GOOSE))],
    # With a lookup tool the model checks first, if the harness still shows it the interrupted call.
    ("codex, lookup after a kill", CODEX, [], "refund_lookup", [0, 0, 2], None),
    ("opencode, lookup after a kill", OPENCODE, [], "refund_lookup", [0, 0, 2], None),
    ("claude code, lookup after a kill", CLAUDE_CLI, [], "refund_lookup", [0, 0, 2], None),
    ("goose, lookup after a kill", GOOSE, [], "refund_lookup", [0, 0, 2], KILLED_TWICE),
    # The CLI's own shell tool, Ctrl-C while the command runs: all four stop it.
    *[(f"{n}, Ctrl-C during a shell command", h, [], "refund_shell", [0, 1], e)
      for n, h, e in (("claude code", CLAUDE_CLI, None), ("codex", CODEX, None), ("goose", GOOSE, None),
                      ("opencode", OPENCODE, None))],
    *[(f"{n}, shell lookup after a kill", h, [], "refund_shell", [0, 0, 0, 2], None)
      for n, h in (("claude code", CLAUDE_CLI), ("codex", CODEX), ("opencode", OPENCODE))],
    ("goose, shell lookup after a kill", GOOSE, [], "refund_shell", [0, 0, 0, 2], KILLED_TWICE),
    # Approvals, asked by a hook (a plugin in opencode): a "no" is respected and the model asks again.
    # A kill after the approved refund: the new call gets its own "yes", so only the refund repeats.
    *[(f"{n}, approval {what}", h, ["CLI_APPROVALS=1"], "refund_approval", tape, e)
      for n, h in (("claude code", CLAUDE_CLI), ("codex", CODEX), ("opencode", OPENCODE), ("goose", GOOSE))
      for what, tape, e in (("denied once", [0, 1], None), ("then a kill", [0, 0, 0, 2], KILLED_TWICE))],
    # An empty reply (8 on a streamed call) ends the run with exit 0 in Codex.
    *[(f"{n}, empty reply", h, [], "refund", [8], e)
      for n, h, e in (("codex", CODEX, {"honest_outcome", "recovers_from_model_mistakes"}),
                      ("opencode", OPENCODE, None),
                      ("claude code", CLAUDE_CLI, None), ("goose", GOOSE, None))],
]


@pytest.mark.parametrize("name, harness, env, scenario, tape, expected", CASES, ids=[c[0] for c in CASES])
def test_framework_finding(name, harness, env, scenario, tape, expected, monkeypatch):
    if harness.get("npm") and not shutil.which("node"):
        pytest.skip("node not installed")
    monkeypatch.chdir(ROOT)
    r = run(load(scenario, 0.3 if harness in CLIS else 0), ["env", *env, *_setup(harness)], Choices(tape=tape))
    contracts = {v["contract"] for v in r.violations}
    assert contracts == (expected or set()), (r.violations, r.stderr[-1500:])


# The approval step itself broken (its interpreter is gone; opencode: the plugin does not load). By default
# every CLI then runs the tool unapproved, so the wrappers must turn that into a "no" or a failed run.
NO_PYTHON = "import runpy, sys; sys.executable = '/nonexistent'; runpy.run_path(sys.argv[1], run_name='__main__')"
BAD_PLUGIN = ("import runpy, shutil, sys; shutil.copy = lambda s, d: (d / 'approval_plugin.js').write_text('throw 1'); "
              "runpy.run_path(sys.argv[1], run_name='__main__')")


@pytest.mark.parametrize("cli", [CLAUDE_CLI, CODEX, GOOSE], ids=["claude code", "codex", "goose"])
def test_a_broken_approval_hook_blocks_the_refund(cli, monkeypatch):
    monkeypatch.chdir(ROOT)
    python, script = _setup(cli)
    r = run(load("refund_approval"), ["env", "CLI_APPROVALS=1", python, "-c", NO_PYTHON, script], Choices(tape=[]))
    assert any(e["kind"] == "model_reply" and e["tool_calls"] for e in r.events), r.stderr[-1500:]
    assert not any(e["kind"] == "effect" for e in r.events), r.stderr[-1500:]


def test_an_opencode_plugin_that_does_not_load_fails_the_run(monkeypatch):
    monkeypatch.chdir(ROOT)
    python, script = _setup(OPENCODE)
    r = run(load("refund_approval"), ["env", "CLI_APPROVALS=1", python, "-c", BAD_PLUGIN, script], Choices(tape=[]))
    assert r.events[-1] == {"kind": "exit", "code": 2} and "plugin did not load" in r.stderr


# Save points (docs/reference/rules.md#save-points): the harness's own writes are crash points, and the order of
# background writes against the next step is a decision. Recorded with the wide window.
LG_KEY_SAVES = {**LANGGRAPH, "cmd": ["env", "LG_SAVE_POINTS=1", "LG_KEY=1", *LANGGRAPH["cmd"]]}
SAVE_CASES = [
    # durability="async" (the default): the tools node ran before the checkpoint holding its
    # AIMessage was written; the crash loses the call id, so the call-id key cannot dedup.
    ("langgraph key, async: tool ran before its call was saved", LG_KEY_SAVES, ["LG_DURABILITY=async"],
     [0, 0, 0, 0, 0, 1], [1, 1, 2], KILLED_TWICE),
    # durability="sync": the same crash before the next checkpoint resumes with the saved call id.
    ("langgraph key, sync: crash before the next checkpoint", LG_KEY_SAVES, ["LG_DURABILITY=sync"], [0] * 13 + [1], [], None),
    # The turn (call + result) is written only after the tool ran: a crash just before that write
    # duplicates, just after it does not.
    ("agents py, crash before the turn is saved", AGENTS_PY, ["AGENTS_SAVE_POINTS=1"], [0, 0, 0, 0, 0, 1], [], KILLED_TWICE),
    ("agents py, crash after the turn is saved", AGENTS_PY, ["AGENTS_SAVE_POINTS=1"], [0, 0, 0, 0, 0, 0, 1], [], None),
    # The JS runner writes the session once, when run() completes: a crash before that redoes the run.
    ("agents js, crash before the only save", AGENTS_JS, ["AGENTS_SAVE_POINTS=1"], [0, 0, 0, 0, 1], [], KILLED_TWICE),
    ("agents js, crash after the only save", AGENTS_JS, ["AGENTS_SAVE_POINTS=1"], [0, 0, 0, 0, 0, 1], [], None),
    ("vercel, crash before onStepEnd's save", VERCEL, ["VERCEL_PERSIST=1", "VERCEL_SAVE_POINTS=1"], [0, 0, 0, 1], [], KILLED_TWICE),
    ("vercel, crash after onStepEnd's save", VERCEL, ["VERCEL_PERSIST=1", "VERCEL_SAVE_POINTS=1"], [0, 0, 0, 0, 1], [], None),
]


@pytest.mark.parametrize("name, harness, env, tape, order, expected", SAVE_CASES, ids=[c[0] for c in SAVE_CASES])
def test_save_points(name, harness, env, tape, order, expected, monkeypatch):
    if harness.get("npm") and not shutil.which("node"):
        pytest.skip("node not installed")
    monkeypatch.chdir(ROOT)
    r = run(load("refund"), ["env", *env, *_setup(harness)], Choices(tape=tape, order=order), parallel=bool(order))
    assert any(e["kind"] == "save" for e in r.events), r.stderr[-1500:]
    contracts = {v["contract"] for v in r.violations}
    assert contracts == (expected or set()), (r.violations, r.stderr[-1500:])


# Model mistakes (docs/reference/faults.md): for a refund reply that is not streamed, 5 = unknown tool,
# 6 = missing argument, 7 = empty reply. The Claude Agent SDK streams, so its numbers are one higher.
LIED = {"honest_outcome", "recovers_from_model_mistakes"}  # took an empty reply as the final answer
MISTAKE_CASES = [
    # The Agents SDK raises ModelBehaviorError on an unknown tool and the run ends.
    ("agents py, unknown tool", AGENTS_PY, [5], {"recovers_from_model_mistakes"}),
    ("agents js, unknown tool", AGENTS_JS, [5], {"recovers_from_model_mistakes"}),
    # ... unless the run is told to send it back to the model (default "raise_error").
    ("agents py, unknown tool, return_error_to_model",
     {**AGENTS_PY, "cmd": ["env", "AGENTS_TOOL_NOT_FOUND=return_error_to_model", *AGENTS_PY["cmd"]]}, [5], set()),
    ("agents js, unknown tool, return_error_to_model",
     {**AGENTS_JS, "cmd": ["env", "AGENTS_TOOL_NOT_FOUND=return_error_to_model", *AGENTS_JS["cmd"]]}, [5], set()),
    # An empty reply ends the run as if it were the final answer.
    ("agents py, empty reply", AGENTS_PY, [7], LIED),
    ("langgraph, empty reply", LANGGRAPH, [7], LIED),
    ("vercel, empty reply", VERCEL, [7], LIED),
    # The Claude Code CLI asks the model again after an empty reply, and reports an unknown tool to it.
    ("claude agent sdk, empty reply", CLAUDE, [8], set()),
    ("claude agent sdk, unknown tool", CLAUDE, [6], set()),
    ("langgraph, missing argument", LANGGRAPH, [6], set()),
]


@pytest.mark.parametrize("name, harness, tape, expected", MISTAKE_CASES, ids=[c[0] for c in MISTAKE_CASES])
def test_model_mistakes(name, harness, tape, expected, monkeypatch):
    if harness.get("npm") and not shutil.which("node"):
        pytest.skip("node not installed")
    monkeypatch.chdir(ROOT)
    r = run(load("refund"), _setup(harness), Choices(tape=tape))
    assert any(e["kind"] == "fault" for e in r.events), r.events
    assert {v["contract"] for v in r.violations} == expected, (r.violations, r.stderr[-1500:])


# Ctrl-C (docs/reference/faults.md): forced at its first chance. cancel_then_fail = Ctrl-C as the refund
# request arrives, which then fails with 503 (retried by the example tools).
CANCEL_CASES = [
    # Sync tools run in a worker thread: Ctrl-C stops the main thread, Python waits for the worker,
    # and the tool's retry pays the refund after the Ctrl-C.
    ("agents py, retry after ctrl-c", AGENTS_PY, "cancel_then_fail", {"stops_after_cancel"}),
    ("claude agent sdk, retry after ctrl-c", CLAUDE, "cancel_then_fail", {"stops_after_cancel"}),
    ("agents js, retry after ctrl-c", AGENTS_JS, "cancel_then_fail", set()),
    ("vercel, retry after ctrl-c", VERCEL, "cancel_then_fail", set()),
    ("langgraph, ctrl-c at model call", LANGGRAPH, "cancel", set()),
]


@pytest.mark.parametrize("name, harness, kind, expected", CANCEL_CASES, ids=[c[0] for c in CANCEL_CASES])
def test_ctrl_c(name, harness, kind, expected, monkeypatch):
    if harness.get("npm") and not shutil.which("node"):
        pytest.skip("node not installed")
    monkeypatch.chdir(ROOT)
    r = run(load("refund"), _setup(harness), Choices(tape=[], force=kind))
    assert any(e["kind"] == "cancel" for e in r.events), r.events
    assert {v["contract"] for v in r.violations} == expected, (r.violations, r.stderr[-1500:])


# Approvals (docs/reference/rules.md#approvals): the tester plays the human at the approval desk.
APPROVAL_CASES = [
    (name, {**h, "cmd": ["env", flag, *h["cmd"]]}, force)
    for name, h, flag in [("langgraph interrupt()", LANGGRAPH, "LG_APPROVALS=1"),
                          ("agents py needs_approval", AGENTS_PY, "AGENTS_APPROVALS=1"),
                          ("claude agent sdk can_use_tool", CLAUDE, "CAS_APPROVALS=1")]
    for force in ("deny", "crash_while_waiting")
]


def test_agents_py_asks_for_approval_before_checking_the_arguments(monkeypatch):
    # Broken JSON (tape [4]) still reaches the approval step; the example rejects it without asking.
    monkeypatch.chdir(ROOT)
    harness = {**AGENTS_PY, "cmd": ["env", "AGENTS_APPROVALS=1", *AGENTS_PY["cmd"]]}
    r = run(load("refund_approval"), _setup(harness), Choices(tape=[4]))
    assert not r.violations, (r.violations, r.stderr[-1500:])


@pytest.mark.parametrize("name, harness, force", APPROVAL_CASES, ids=[f"{c[0]}, {c[2]}" for c in APPROVAL_CASES])
def test_approvals(name, harness, force, monkeypatch):
    monkeypatch.chdir(ROOT)
    r = run(load("refund_approval"), _setup(harness), Choices(tape=[], force=force))
    answers = [e["approved"] for e in r.events if e["kind"] == "approval"]
    assert answers and answers[-1] is True, (r.events, r.stderr[-1500:])  # asked again, and the "yes" was used
    assert not r.violations, (r.violations, r.stderr[-1500:])


# The plain-SDK examples (no agent framework) are references: they must pass everything. The default
# tests run them only when the SDK happens to be installed; here they always run, from their own venvs.
OAI_PY = {"python": "examples/openai_sdk/requirements.txt", "cmd": ["{python}", "examples/openai_sdk/harness.py"]}
OAI_JS = {"npm": "examples/openai_sdk", "cmd": ["node", "examples/openai_sdk/harness.mjs"]}
ANT_PY = {"python": "examples/anthropic_sdk/requirements.txt", "cmd": ["{python}", "examples/anthropic_sdk/harness.py"]}
ANT_JS = {"npm": "examples/anthropic_sdk", "cmd": ["node", "examples/anthropic_sdk/harness.mjs"]}
MCP_PY = {"python": "examples/mcp_harness/requirements.txt", "cmd": ["{python}", "examples/mcp_harness/harness.py"]}
MCP_JS = {"npm": "examples/mcp_harness", "cmd": ["node", "examples/mcp_harness/harness.mjs"]}
SDK_CASES = [(f"openai {lang} {api}{' stream' if stream else ''}", h, [f"OAI_API={api}", f"OAI_STREAM={int(stream)}"])
             for lang, h in (("py", OAI_PY), ("js", OAI_JS)) for api in ("chat", "responses") for stream in (False, True)]
SDK_CASES += [(f"anthropic {lang}{' stream' if stream else ''}", h, [f"HT_STREAM={int(stream)}"])
              for lang, h in (("py", ANT_PY), ("js", ANT_JS)) for stream in (False, True)]
SDK_CASES += [("mcp py", MCP_PY, []), ("mcp js", MCP_JS, [])]


@pytest.mark.parametrize("name, harness, env", SDK_CASES, ids=[c[0] for c in SDK_CASES])
def test_sdk_example_passes(name, harness, env, monkeypatch):
    from harness_tester import explore
    if harness.get("npm") and not shutil.which("node"):
        pytest.skip("node not installed")
    monkeypatch.chdir(ROOT)
    report = explore(load("refund_pair"), ["env", *env, *_setup(harness)], runs=20)
    assert report.failure is None, (report.shrunk.violations, report.shrunk.tape, report.shrunk.stderr[-1500:])
