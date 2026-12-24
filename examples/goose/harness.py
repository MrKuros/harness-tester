"""Refund agent on the goose CLI (github.com/aaif-goose/goose): a black-box target for harness_tester.

goose owns the agent loop, the model calls, the tool calls and the session (a SQLite database in
its data dir). This file only sets it up and starts `goose run`:

- Model: goose's `openai` provider, pointed at $OPENAI_BASE_URL with the key "sim". The model
  name gpt-4o makes goose use Chat Completions; GOOSE_API=responses picks gpt-5, which goose
  sends to the Responses API.
- Tool: the tester's MCP server ($HT_MCP_URL) as a Streamable HTTP extension in config.yaml, the
  only extension there, so the scenario's tools are the only ones. GOOSE_MODE=auto runs tools without asking.
- In a shell scenario (HT_SHELL=1) the only extension is goose's own `developer`, with only `shell`.
- CLI_APPROVALS=1 adds a `PreToolUse` hook (../approval_hook.py) that asks the approval desk first.
- Crash recovery: the session is named "ht". If goose has saved that session with at least one
  message, the restart runs `goose run --session-id <its id> --resume` with the prompt "Continue.".
  Otherwise it starts over with $HT_TASK.
- Isolation: goose gets a fresh environment: HOME, XDG_* and TMPDIR under $HT_WORKDIR, no keyring,
  no telemetry, every outside request sent to a dead proxy, and only the tester's base URL
  and dummy key.

Exit 0 = goose exited 0 and its JSON output says "completed", 2 = anything else.
"""
import json
import os
import shlex
import signal
import subprocess
import sys
from pathlib import Path

BIN = Path(__file__).resolve().parent / "bin" / "goose"
WORK = Path(os.environ["HT_WORKDIR"])
MODEL = "gpt-5" if os.environ.get("GOOSE_API") == "responses" else "gpt-4o"
SESSION = "ht"
# The extension is named "mcp", so goose offers the tool as "mcp__refund" (goose names a tool
# <extension>__<tool>). The fake model answers under an offered "mcp__..." name, as a real model would.
CONFIG = """\
GOOSE_PROVIDER: openai
GOOSE_MODEL: {model}
GOOSE_MODE: auto
GOOSE_MAX_TURNS: 50
GOOSE_DISABLE_SESSION_NAMING: true
GOOSE_TELEMETRY_ENABLED: false
GOOSE_DISABLE_KEYRING: true
extensions:
"""
MCP = """\
  mcp:
    type: streamable_http
    name: mcp
    enabled: true
    uri: {uri}
    timeout: 300
"""
DEVELOPER = """\
  developer:
    type: platform
    name: developer
    enabled: true
    available_tools: [shell]
"""


def goose_env() -> dict:
    """Build the environment from scratch, so no real key or config path leaks in.

    goose fetches https://models.dev/api.json at every start, with no setting to turn it off, and
    once was seen calling registry.npmjs.org. A proxy that does not exist (port 9, nothing listens)
    makes every request that leaves this machine fail at once; the tester on 127.0.0.1 is exempt."""
    dead = "http://127.0.0.1:9"
    proxy = {k: dead for k in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy")}
    proxy.update(NO_PROXY="127.0.0.1,localhost", no_proxy="127.0.0.1,localhost")
    dirs = {k: WORK / v for k, v in [("HOME", "home"), ("XDG_CONFIG_HOME", "home/.config"),
                                     ("XDG_DATA_HOME", "home/.local/share"), ("XDG_STATE_HOME", "home/.local/state"),
                                     ("XDG_CACHE_HOME", "home/.cache"), ("TMPDIR", "tmp")]}
    for d in dirs.values():
        d.mkdir(parents=True, exist_ok=True)
    config = dirs["XDG_CONFIG_HOME"] / "goose" / "config.yaml"
    config.parent.mkdir(exist_ok=True)
    extension = DEVELOPER if os.environ.get("HT_SHELL") else MCP.format(uri=json.dumps(os.environ["HT_MCP_URL"]))
    config.write_text(CONFIG.format(model=MODEL) + extension)
    if os.environ.get("CLI_APPROVALS") == "1":  # goose takes hooks from plugins in ~/.agents/plugins
        ask = {"type": "command", "on_failure": "block", "timeout": 3600,  # by default a broken hook lets the tool run
               "command": shlex.join([sys.executable, str(Path(__file__).resolve().parent.parent / "approval_hook.py")])}
        hooks = dirs["HOME"] / ".agents" / "plugins" / "approval" / "hooks" / "hooks.json"
        hooks.parent.mkdir(parents=True, exist_ok=True)
        hooks.write_text(json.dumps({"hooks": {"PreToolUse": [{"matcher": "mcp__.*", "hooks": [ask]}]}}))
    return {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "LANG": "C.UTF-8", "NO_COLOR": "1",
            **{k: str(v) for k, v in dirs.items()},
            "OPENAI_BASE_URL": os.environ["OPENAI_BASE_URL"], "OPENAI_API_KEY": "sim",
            "GOOSE_DISABLE_KEYRING": "1", "GOOSE_TELEMETRY_OFF": "1", **proxy,
            **{k: v for k, v in os.environ.items() if k.startswith("HT_")}}


def saved_session(goose: Path, env: dict) -> str | None:
    """The id of goose's session "ht" if it has saved at least one message. A kill before the first
    message leaves an empty "ht", and starting over adds a second one, so take the fullest."""
    out = subprocess.run([str(goose), "session", "list", "--format", "json"], env=env, cwd=WORK,
                         capture_output=True, text=True)
    try:
        sessions = json.loads(out.stdout or "[]")
    except ValueError:
        sessions = None
    if out.returncode or not isinstance(sessions, list):
        print(f"session list failed (rc={out.returncode}): {out.stderr[-300:]!r}; starting over", file=sys.stderr)
        return None
    full = [s for s in sessions if s.get("name") == SESSION and s.get("message_count", 0) > 0]
    return max(full, key=lambda s: s["message_count"])["id"] if full else None


def main() -> int:
    if not BIN.exists():  # no download during a test run: the matrix `setup` installs it
        print("goose is not installed: run `python examples/goose/install.py`", file=sys.stderr)
        return 2
    goose = BIN
    env = goose_env()
    resume = saved_session(goose, env)
    cmd = [str(goose), "run", "--output-format", "json",
           *(["--session-id", resume, "--resume", "-t", "Continue."] if resume
             else ["--name", SESSION, "-t", os.environ["HT_TASK"]])]
    print(f"goose {'resume' if resume else 'start'}", file=sys.stderr)
    # goose handles Ctrl-C itself; the wrapper only waits for it to exit.
    signal.signal(signal.SIGINT, lambda *_: None)
    p = subprocess.run(cmd, env=env, cwd=WORK, stdout=subprocess.PIPE, text=True)
    try:
        status = json.loads(p.stdout[p.stdout.find("\n{") + 1:])["metadata"]["status"]  # after the banner
    except (ValueError, KeyError, TypeError):
        status = None
    print(f"goose exit {p.returncode}, status {status}", file=sys.stderr)
    return 0 if p.returncode == 0 and status == "completed" else 2


if __name__ == "__main__":
    sys.exit(main())
