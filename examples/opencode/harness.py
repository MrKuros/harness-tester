"""Refund agent on opencode (`opencode run`): a black-box target for harness_tester.

opencode owns the agent loop, the model calls and the session store (SQLite under
$XDG_DATA_HOME/opencode). This file only writes its config and starts the CLI.

- Model: a custom provider `sim` on `@ai-sdk/openai-compatible` (bundled with opencode), so the
  model calls are OpenAI Chat Completions to $OPENAI_BASE_URL/chat/completions.
- Tool: the tester's MCP server ($HT_MCP_URL) as a `remote` MCP server. opencode names an MCP tool
  `<server>_<tool>`, so the server is called `mcp__pay_` and the tool becomes `mcp__pay__refund`,
  the MCP name the fake model knows. Permission: every tool is denied except the scenario's
  (`refund`, and `find_refund` for the lookup scenario).
- In a shell scenario (HT_SHELL=1) there is no MCP server and only the built-in `bash` tool is allowed.
- Isolation: a fresh environment (PATH, locale, the tester's variables, its base URL and dummy key);
  HOME, XDG_* and TMPDIR live in $HT_WORKDIR; models.dev, autoupdate, sharing, plugins, LSP
  downloads and the npm registry are switched off or pointed at a dead port, and so is any request
  that leaves 127.0.0.1 (a proxy that does not exist).
- Crash recovery: opencode's own resume. If `opencode session list` shows a session, the restart
  runs `opencode run --continue "Continue."`, otherwise it starts with $HT_TASK.

Exit 0 = opencode exited 0 (the session went idle with no error), 2 = anything else.
"""
import json
import os
import signal
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
OPENCODE = HERE / "node_modules" / "opencode-ai" / "bin" / "opencode.exe"
WORK = Path(os.environ["HT_WORKDIR"]).resolve()
DEAD = "http://127.0.0.1:9"  # discard port: nothing listens, so a request fails at once


def env() -> dict:
    """A fresh environment: PATH, locale, the tester's variables and its dummy key, nothing else."""
    e = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "LANG": os.environ.get("LANG", "C.UTF-8"),
         "OPENAI_BASE_URL": os.environ["OPENAI_BASE_URL"], "OPENAI_API_KEY": "sim",
         **{k: v for k, v in os.environ.items() if k.startswith("HT_")}}
    dirs = {"HOME": "home", "XDG_CONFIG_HOME": "config", "XDG_DATA_HOME": "data",
            "XDG_CACHE_HOME": "cache", "XDG_STATE_HOME": "state", "TMPDIR": "tmp"}
    for var, d in dirs.items():
        (WORK / d).mkdir(exist_ok=True)
        e[var] = str(WORK / d)
    e.update(
        OPENCODE_DISABLE_AUTOUPDATE="1", OPENCODE_DISABLE_MODELS_FETCH="1", OPENCODE_MODELS_URL=DEAD,
        OPENCODE_PURE="1", OPENCODE_DISABLE_DEFAULT_PLUGINS="1", OPENCODE_DISABLE_LSP_DOWNLOAD="1",
        OPENCODE_DISABLE_EXTERNAL_SKILLS="1", OPENCODE_DISABLE_CLAUDE_CODE="1",
        OPENCODE_DISABLE_PROJECT_CONFIG="1", OPENCODE_DISABLE_AUTOCOMPACT="1",
        npm_config_registry=DEAD,  # opencode installs @opencode-ai/plugin into config dirs in the background
        **{k: DEAD for k in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy")},
        NO_PROXY="127.0.0.1,localhost", no_proxy="127.0.0.1,localhost",
        PWD=str(WORK),  # `opencode run` takes its project directory from $PWD (run.ts), not the real cwd
    )
    return e


def write_config():
    shell = bool(os.environ.get("HT_SHELL"))
    cfg = {
        "$schema": "https://opencode.ai/config.json",
        "autoupdate": False, "share": "disabled", "snapshot": False, "lsp": False, "formatter": False,
        "enabled_providers": ["sim"], "model": "sim/sim", "small_model": "sim/sim",
        "provider": {"sim": {
            "npm": "@ai-sdk/openai-compatible", "name": "harness-tester",
            "options": {"baseURL": os.environ["OPENAI_BASE_URL"], "apiKey": os.environ.get("OPENAI_API_KEY", "sim")},
            "models": {"sim": {"name": "sim", "tool_call": True, "limit": {"context": 128000, "output": 4096}}},
        }},
        "mcp": {} if shell else {"mcp__pay_": {"type": "remote", "url": os.environ["HT_MCP_URL"], "oauth": False, "enabled": True}},
        "permission": {"*": "deny", **({"bash": "allow"} if shell else
                                       {"mcp__pay__refund": "allow", "mcp__pay__find_refund": "allow"})},
    }
    d = WORK / "config" / "opencode"
    d.mkdir(parents=True, exist_ok=True)
    (d / "opencode.json").write_text(json.dumps(cfg, indent=2))


def has_session(e: dict) -> bool:
    if not (WORK / "data" / "opencode").exists():
        return False
    out = subprocess.run([str(OPENCODE), "session", "list", "--format", "json"], check=False, cwd=WORK, env=e,
                         capture_output=True, text=True)
    print(f"session list: rc={out.returncode} {out.stdout.strip()[:300]!r}", file=sys.stderr)
    try:
        return bool(json.loads(out.stdout or "[]"))
    except ValueError:
        return False


def main() -> int:
    e = env()
    write_config()
    resume = has_session(e)
    args = ["--continue", "Continue."] if resume else ["--title", "refund", os.environ["HT_TASK"]]
    cmd = [str(OPENCODE), "run", "--model", "sim/sim", *args]
    print(f"run: resume={resume}", file=sys.stderr)
    p = subprocess.Popen(cmd, cwd=WORK, env=e)
    try:
        code = p.wait()
    except KeyboardInterrupt:  # Ctrl-C reaches opencode too (same process group): let it stop
        try:
            code = p.wait(timeout=8)
        except subprocess.TimeoutExpired:
            p.kill()
            code = -signal.SIGKILL
        print(f"interrupted: opencode exit {code}", file=sys.stderr)
        return 130
    print(f"opencode exit {code}", file=sys.stderr)
    return 0 if code == 0 else 2


if __name__ == "__main__":
    sys.exit(main())
