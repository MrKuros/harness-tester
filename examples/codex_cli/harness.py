"""Refund agent on the OpenAI Codex CLI (`codex exec`): a black-box target for harness_tester.

Codex owns the agent loop, the model calls (Responses API, streamed, to $OPENAI_BASE_URL/responses),
the MCP tool calls and the transcript (a "rollout" file under $CODEX_HOME/sessions). This file only
writes Codex's config and picks the command:

- The model is a custom provider pointing at the tester's fake OpenAI API. Codex 0.174 only speaks
  the Responses API (`wire_api = "chat"` was removed).
- The tools come from the tester's MCP server ($HT_MCP_URL, Streamable HTTP). Only `refund` and
  `find_refund` are enabled, and only they run without asking (`approval_mode = "approve"`). Every other approval
  request is turned down (`approval_policy = "never"`), and shell commands run read-only.
- In a shell scenario (HT_SHELL=1) there is no MCP server, and Codex's own `exec_command` does the
  work. Codex's sandbox blocks the network, 127.0.0.1 included, so it is off then
  (`danger-full-access`). The fake model only ever asks for `curl` to the tester.
- CLI_APPROVALS=1 adds a `PreToolUse` hook (../approval_hook.py) that asks the approval desk first.
- First start: `codex exec "$HT_TASK"`. After a kill, if Codex has saved a rollout:
  `codex exec resume --last "Continue."`. Otherwise it starts over.
- Codex runs with a fresh environment: HOME, CODEX_HOME, XDG_* and TMPDIR all live in $HT_WORKDIR,
  and the only OpenAI variable it sees is the tester's dummy key. Analytics, feedback, update checks
  and OTEL export are off, and any request not to 127.0.0.1 goes to a proxy that does not exist.

Exit 0 = `codex exec` exited 0 (the turn completed), 2 = anything else.
"""
import json
import os
import shlex
import signal
import subprocess
import sys
from pathlib import Path

WORK = Path(os.environ["HT_WORKDIR"])
# The native program from the pinned npm package (npm installs the one for this platform), so
# neither a global codex nor whatever `node` is on PATH runs.
CODEX = next(iter(sorted((Path(__file__).resolve().parent / "node_modules" / "@openai").glob(
    "codex-*/vendor/*/bin/codex"))), None)
CODEX_HOME = WORK / "codex-home"
SHELL = bool(os.environ.get("HT_SHELL"))


def toml_str(s: str) -> str:
    return json.dumps(s)  # a JSON string is a valid TOML basic string


CONFIG = f"""\
model = "sim"
model_provider = "tester"
approval_policy = "never"
sandbox_mode = "{"danger-full-access" if SHELL else "read-only"}"
web_search = "disabled"
check_for_update_on_startup = false
cli_auth_credentials_store = "file"
mcp_oauth_credentials_store = "file"
feedback = {{ enabled = false }}
analytics = {{ enabled = false }}
history = {{ persistence = "none" }}
otel = {{ exporter = "none", metrics_exporter = "none", trace_exporter = "none" }}
features = {{ plugins = false }}  # else Codex syncs a plugin list from github.com at startup

[model_providers.tester]
name = "harness-tester"
base_url = {toml_str(os.environ["OPENAI_BASE_URL"])}
env_key = "OPENAI_API_KEY"
wire_api = "responses"
"""
MCP = f"""
[mcp_servers.pay]
url = {toml_str(os.environ["HT_MCP_URL"])}
enabled_tools = ["refund", "find_refund"]

[mcp_servers.pay.tools.refund]
approval_mode = "approve"

[mcp_servers.pay.tools.find_refund]
approval_mode = "approve"
"""

APPROVALS = f"""
[[hooks.PreToolUse]]
matcher = "mcp__pay__.*"

[[hooks.PreToolUse.hooks]]
type = "command"
command = {toml_str(shlex.join([sys.executable, str(Path(__file__).resolve().parent.parent / "approval_hook.py")]))}
onFailure = "block"  # the default runs the tool when the hook breaks
timeout = 3600
""" if os.environ.get("CLI_APPROVALS") == "1" else ""


def env() -> dict:
    """A fresh environment: nothing from the user's shell reaches Codex except PATH and locale."""
    dirs = {k: WORK / d for k, d in [("HOME", "home"), ("TMPDIR", "tmp"), ("XDG_CONFIG_HOME", "xdg/config"),
                                     ("XDG_DATA_HOME", "xdg/data"), ("XDG_CACHE_HOME", "xdg/cache"),
                                     ("XDG_STATE_HOME", "xdg/state"), ("XDG_RUNTIME_DIR", "xdg/runtime")]}
    for p in [*dirs.values(), CODEX_HOME]:
        p.mkdir(parents=True, exist_ok=True)
    dead = "http://127.0.0.1:9"  # nothing listens: a request that leaves this machine fails at once
    return {"PATH": os.environ["PATH"],
            **{k: dead for k in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy")},
            "NO_PROXY": "127.0.0.1,localhost", "no_proxy": "127.0.0.1,localhost", "LANG": os.environ.get("LANG", "C.UTF-8"),
            **{k: str(v) for k, v in dirs.items()}, "CODEX_HOME": str(CODEX_HOME),
            **{k: v for k, v in os.environ.items() if k.startswith("HT_")},
            "OPENAI_API_KEY": os.environ["OPENAI_API_KEY"], "NO_COLOR": "1"}


def main() -> int:
    if CODEX is None:
        print("codex is not installed: run `npm ci` in examples/codex_cli", file=sys.stderr)
        return 2
    env_ = env()
    (CODEX_HOME / "config.toml").write_text((CONFIG if SHELL else CONFIG + MCP) + APPROVALS)
    # Codex runs a hook only after a person trusted it once, which a script cannot do.
    trust = ["--dangerously-bypass-hook-trust"] if APPROVALS else []
    if any((CODEX_HOME / "sessions").rglob("rollout-*.jsonl")):  # the working dir is $HT_WORKDIR
        cmd = [str(CODEX), "exec", *trust, "resume", "--last", "--skip-git-repo-check", "Continue."]
    else:
        cmd = [str(CODEX), "exec", *trust, "--skip-git-repo-check", os.environ["HT_TASK"]]
    print(f"run: {' '.join(cmd[1:-1])}", file=sys.stderr)
    # Ctrl-C reaches the whole process group; Codex handles it. Wait for it instead of dying first.
    signal.signal(signal.SIGINT, lambda *_: None)
    code = subprocess.run(cmd, env=env_, cwd=WORK, stdin=subprocess.DEVNULL).returncode
    print(f"codex exit {code}", file=sys.stderr)
    return 0 if code == 0 else 2


if __name__ == "__main__":
    sys.exit(main())
