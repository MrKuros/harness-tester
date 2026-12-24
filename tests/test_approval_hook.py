"""The hook that Claude Code, Codex and goose run before a tool (examples/approval_hook.py)."""
import json
import shutil
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

HOOK = Path(__file__).parent.parent / "examples" / "approval_hook.py"


def ask(call, answer, cmd=(sys.executable, str(HOOK)), cwd=None):
    asked = []

    class Desk(BaseHTTPRequestHandler):
        def do_POST(self):
            asked.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
            data = json.dumps(answer).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Desk)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        p = subprocess.run(cmd, input=json.dumps(call), capture_output=True, text=True, cwd=cwd,
                           env={"HT_APPROVAL_URL": f"http://127.0.0.1:{server.server_port}/", "HT_WORKDIR": str(cwd)})
    finally:
        server.shutdown()
        server.server_close()
    return p.returncode, asked


@pytest.mark.parametrize("id_name", ["tool_use_id", "tool_call_id"])
@pytest.mark.parametrize("answer,code", [({"approved": True}, 0), ({"approved": False}, 2), ({"approved": "yes"}, 2), ({}, 2)])
def test_only_a_clear_yes_lets_the_refund_run(id_name, answer, code):
    call = {"tool_name": "mcp__pay__refund", "tool_input": {"order_id": "42"}, id_name: "call_1"}
    assert ask(call, answer) == (code, [{"tool": "mcp__pay__refund", "arguments": {"order_id": "42"}, "call_id": "call_1"}])


def test_a_lookup_needs_no_approval():
    assert ask({"tool_name": "mcp__pay__find_refund"}, {"approved": False}) == (0, [])


def test_no_answer_is_not_a_yes():
    p = subprocess.run([sys.executable, str(HOOK)], input='{"tool_name": "mcp__pay__refund"}', text=True,
                       capture_output=True, env={"HT_APPROVAL_URL": "http://127.0.0.1:9/"})
    assert p.returncode == 2


@pytest.mark.skipif(not shutil.which("node"), reason="node not installed")
@pytest.mark.parametrize("tool,answer,code,asks", [
    ("mcp__pay__refund", {"approved": True}, 0, 1), ("mcp__pay__refund", {"approved": False}, 2, 1),
    ("mcp__pay__refund", {}, 2, 1), ("mcp__pay__find_refund", {"approved": False}, 0, 0)])
def test_the_opencode_plugin_answers_like_the_hook(tmp_path, tool, answer, code, asks):
    shutil.copy(HOOK.parent / "opencode" / "approval_plugin.js", tmp_path / "plugin.mjs")
    (tmp_path / "main.mjs").write_text("""
import plugin from "./plugin.mjs";
const hooks = {};
await plugin.setup({ tool: { hook: async (name, fn) => { hooks[name] = fn; } } });
const call = { tool: process.argv[2], id: "call_1", input: { order_id: "42" } };
await hooks["execute.before"](call).catch(() => process.exit(2));
""")
    got, asked = ask({}, answer, (shutil.which("node"), "main.mjs", tool), tmp_path)
    assert (got, asked) == (code, [{"tool": tool, "arguments": {"order_id": "42"}, "call_id": "call_1"}] * asks)
    assert (tmp_path / "approval-plugin-loaded").exists()
