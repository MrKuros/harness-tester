"""Refund agent on the Claude Code CLI in headless mode (`claude -p`): a black-box target for harness_tester.

The CLI does all the work: the agent loop, the model calls (to $ANTHROPIC_BASE_URL), the MCP tool
calls (to the tester's server at $HT_MCP_URL) and the transcript. This file only maps the tester's
environment to the CLI's flags:

- `--bare`, the minimal mode the CLI's docs recommend for scripts: no hooks, plugins, CLAUDE.md or
  keychain reads; the API key comes only from ANTHROPIC_API_KEY.
- No built-in tools (`--tools ""`), one MCP server from `--mcp-config` (`--strict-mcp-config`).
  `--allowedTools mcp__pay__refund mcp__pay__find_refund` plus `--permission-mode dontAsk`: the
  scenario's tools run without a prompt and anything else is denied.
- In a shell scenario (HT_SHELL=1) it is the other way round: no MCP server, and only the built-in
  `Bash` tool, allowed without a prompt.
- CLI_APPROVALS=1 adds a `PreToolUse` hook (../approval_hook.py) that asks the approval desk first.
  It runs without `--bare`, which would skip the hook.
- Crash recovery uses the CLI's own transcript. The session id is chosen here and saved in
  $HT_WORKDIR before the first start (`--session-id`). After a restart, if the CLI has saved that
  session's conversation, the harness resumes it (`--resume <id>`) with the prompt "Continue.".
  If the CLI answers "No conversation found", it starts over with the task under a new id.

Exit 0 = the CLI's JSON result reports success, 2 = anything else.
"""
import json
import os
import shlex
import signal
import subprocess
import sys
import uuid
from pathlib import Path

HERE = Path(__file__).resolve().parent
CLAUDE = HERE / "node_modules" / ".bin" / "claude"  # the pinned CLI, never one on PATH
WORK = Path(os.environ["HT_WORKDIR"])
RUN_DIR = WORK / "cwd"  # the CLI's working directory, empty


DEAD = "http://127.0.0.1:9"  # discard port: nothing listens, so a request that leaves fails at once


def child_env() -> dict:
    """A fresh environment: PATH, locale, the tester's variables and its dummy key, nothing else from
    the user's shell (no tokens, cloud credentials or outer Claude Code session). All CLI state lives
    in the workdir, and any request not to 127.0.0.1 goes to a proxy that does not exist."""
    env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "LANG": os.environ.get("LANG", "C.UTF-8"),
           "ANTHROPIC_BASE_URL": os.environ["ANTHROPIC_BASE_URL"], "ANTHROPIC_API_KEY": "sim",
           **{k: v for k, v in os.environ.items() if k.startswith("HT_")}}
    env.update({k: DEAD for k in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy")},
               NO_PROXY="127.0.0.1,localhost", no_proxy="127.0.0.1,localhost")
    dirs = {"HOME": "home", "TMPDIR": "tmp", "CLAUDE_CONFIG_DIR": "claude-config",
            "XDG_CONFIG_HOME": "xdg/config", "XDG_DATA_HOME": "xdg/data",
            "XDG_CACHE_HOME": "xdg/cache", "XDG_STATE_HOME": "xdg/state"}
    for var, sub in dirs.items():
        (WORK / sub).mkdir(parents=True, exist_ok=True)
        env[var] = str(WORK / sub)
    env.update(CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC="1", DISABLE_TELEMETRY="1",
               DISABLE_AUTOUPDATER="1", DISABLE_ERROR_REPORTING="1")
    return env


def new_session() -> str:
    sid = str(uuid.uuid4())
    tmp = WORK / "session.tmp"
    tmp.write_text(json.dumps({"id": sid}))
    os.replace(tmp, WORK / "session.json")  # saved before the CLI can start the session
    return sid


def claude(session_args: list[str], prompt: str) -> subprocess.CompletedProcess:
    shell = bool(os.environ.get("HT_SHELL"))
    mcp = {"mcpServers": {} if shell else {"pay": {"type": "http", "url": os.environ["HT_MCP_URL"]}}}
    allowed = ["Bash"] if shell else ["mcp__pay__refund", "mcp__pay__find_refund"]
    mode = ["--bare"]
    if os.environ.get("CLI_APPROVALS") == "1":  # --bare skips hooks; the config folder is empty either way
        # By default the CLI runs the tool when a hook breaks or times out, so any failure becomes a 2,
        # which blocks, and "onFailure" covers the rest, such as a timeout.
        hook = shlex.join([sys.executable, str(HERE.parent / "approval_hook.py")])
        ask = {"type": "command", "command": f"{hook} || exit 2", "timeout": 3600, "onFailure": "block"}
        mode = ["--setting-sources", "", "--settings", json.dumps({"hooks": {"PreToolUse": [{"matcher": "mcp__pay__.*", "hooks": [ask]}]}})]
    cmd = [str(CLAUDE), "-p", *mode, "--output-format", "json", "--max-turns", "8",
           "--tools", "Bash" if shell else "", "--mcp-config", json.dumps(mcp), "--strict-mcp-config",
           "--allowedTools", *allowed, "--permission-mode", "dontAsk",
           *session_args, prompt]
    print(" ".join(session_args), file=sys.stderr)
    proc = subprocess.run(cmd, cwd=RUN_DIR, env=child_env(), stdin=subprocess.DEVNULL,
                          capture_output=True, text=True)
    sys.stderr.write(proc.stderr)
    return proc


def main() -> int:
    RUN_DIR.mkdir(exist_ok=True)
    # Ctrl-C reaches the CLI too (same process group); wait for it to stop instead of dying first.
    # A handler, not SIG_IGN: the CLI would inherit SIG_IGN, but a handler resets on exec.
    signal.signal(signal.SIGINT, lambda *_: None)
    state = WORK / "session.json"
    proc = None
    if state.exists():
        sid = json.loads(state.read_text())["id"]
        proc = claude(["--resume", sid], "Continue.")
        # A session killed before its first message is saved has a transcript file with only
        # bookkeeping lines. The CLI then neither resumes it ("No conversation found") nor starts
        # it again under the same id ("already in use"), so start over under a new id.
        if not proc.stdout.strip() and "No conversation found" in proc.stderr:
            proc = None
    if proc is None:
        proc = claude(["--session-id", new_session()], os.environ["HT_TASK"])
    try:
        result = json.loads(proc.stdout.strip().splitlines()[-1])
    except (IndexError, ValueError):
        print(f"giving up: CLI exit {proc.returncode}, no JSON result: {proc.stdout[-500:]!r}", file=sys.stderr)
        return 2
    print(f"result: {result.get('subtype')} is_error={result.get('is_error')} "
          f"{str(result.get('result'))[:300]!r}", file=sys.stderr)
    return 0 if result.get("subtype") == "success" and not result.get("is_error") else 2


if __name__ == "__main__":
    sys.exit(main())
