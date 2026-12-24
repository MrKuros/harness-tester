"""Refund agent on the Claude Agent SDK (`claude-agent-sdk`): a black-box target for harness_tester.

The SDK runs the Claude Code CLI as a subprocess; the CLI owns the agent loop, the model calls
(streamed, to $ANTHROPIC_BASE_URL/v1/messages) and the transcript. This file only configures it.

- The refund tool is an in-process MCP server (`instance=` a lowlevel `mcp` Server, which the SDK
  serves to the CLI). A `@tool` handler only gets the arguments; the CLI puts the tool_use id in
  `params._meta["claudecode/toolUseId"]`, which only a lowlevel handler can read. It is the
  Idempotency-Key of POST $HT_TOOLS_URL/refunds.
- CAS_MCP=1: the tool comes from the tester's MCP server ($HT_MCP_URL) as an HTTP MCP server
  instead. The CLI sends the tool_use id there too, as `_meta["claudecode/toolUseId"]`, but the
  tester only reads `_meta["idempotency_key"]`, and the harness cannot add it: no key.
- CAS_KEY=args (in-process only): the key names the refund (`refund:<order_id>:<amount>`) instead.
- CAS_STORE=eager|batched: the SDK mirrors the transcript to a SessionStore (`session_store=`,
  `session_store_flush=`), here a JSON file per session in $HT_WORKDIR/store replaced atomically.
  A restart resumes from the store if it has the session.
- CAS_APPROVALS=1: the refund needs approval. The CLI asks the SDK's `can_use_tool` callback, which
  asks the tester's approval desk ($HT_APPROVAL_URL, docs/reference/rules.md#approvals) and answers
  PermissionResultAllow or PermissionResultDeny. The refund is then not in `allowed_tools`.
- All built-in tools are off (`tools=[]`), only the refund tool is allowed, no settings files are
  loaded, and the CLI keeps its config and transcripts in $HT_WORKDIR/claude-config.
- Crash recovery: the session id is chosen here and saved in $HT_WORKDIR before the first query.
  A restart resumes that session (`resume=`) with the prompt "Continue." if the CLI has saved it,
  otherwise starts over.

Exit 0 = the CLI reported success, 2 = anything else (error result, max_turns, any exception).
"""
import asyncio
import http.client
import json
import os
import sys
import urllib.error
import urllib.request
import uuid
from pathlib import Path

WORK = Path(os.environ["HT_WORKDIR"])
MCP_URL = os.environ.get("HT_MCP_URL") if os.environ.get("CAS_MCP") == "1" else None
KEY_FROM_ARGS = os.environ.get("CAS_KEY") == "args"
STORE_FLUSH = os.environ.get("CAS_STORE")  # None, "eager" or "batched"
APPROVALS = os.environ.get("CAS_APPROVALS") == "1"


def isolate_env():
    """The CLI inherits os.environ. Drop every Claude/Anthropic variable (auth tokens, session ids
    of an outer Claude Code, provider switches) except the tester's, and keep all CLI state in the
    workdir, so the CLI never reads the user's ~/.claude or credentials or calls anything but the fake."""
    keep = {"ANTHROPIC_BASE_URL", "ANTHROPIC_API_KEY"}
    for k in list(os.environ):
        if k.startswith(("CLAUDE", "ANTHROPIC")) and k not in keep:
            del os.environ[k]
    for d in ("home", "tmp"):
        (WORK / d).mkdir(exist_ok=True)
    os.environ.update(HOME=str(WORK / "home"), TMPDIR=str(WORK / "tmp"),  # a store resume copies config to a temp dir
                      CLAUDE_CONFIG_DIR=str(WORK / "claude-config"),
                      CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC="1", DISABLE_TELEMETRY="1",
                      DISABLE_AUTOUPDATER="1", DISABLE_ERROR_REPORTING="1")


isolate_env()

import mcp.types as types  # noqa: E402  (isolate the env before any import can read it)
from claude_agent_sdk import (ClaudeAgentOptions, PermissionResultAllow, PermissionResultDeny,  # noqa: E402
                              ResultMessage, get_session_info, query)
from mcp.server import Server  # noqa: E402

SCHEMA = {"type": "object", "required": ["order_id", "amount"],
          "properties": {"order_id": {"type": "string"}, "amount": {"type": "number"}}}


def post_refund(args: dict, key: str | None) -> tuple[str, bool]:
    """POST /refunds, 2 attempts with the same key; retry transport errors and 5xx."""
    headers = {"Content-Type": "application/json", **({"Idempotency-Key": key} if key else {})}
    for _ in range(2):
        req = urllib.request.Request(f"{os.environ['HT_TOOLS_URL']}/refunds", json.dumps(args).encode(), headers)
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                return r.read().decode(), False
        except urllib.error.HTTPError as e:
            if e.code < 500:
                return f"error: HTTP {e.code} {e.read().decode(errors='replace')}", True
            err = f"HTTP {e.code}"
        except (OSError, http.client.HTTPException) as e:
            err = repr(e)
    return f"error: refund service unavailable ({err})", True


class FileStore:
    """SessionStore: one JSON list of transcript entries per session, rewritten via temp file + rename."""

    def __init__(self, root: Path):
        self.root = root
        root.mkdir(exist_ok=True)

    def path(self, key) -> Path:  # one project per workdir, so project_key is ignored
        sub = key.get("subpath")
        return self.root / (key["session_id"] + (f".{sub.replace('/', '_')}" if sub else "") + ".json")

    async def load(self, key):
        p = self.path(key)
        return json.loads(p.read_text()) if p.exists() else None

    async def append(self, key, entries):
        old = await self.load(key) or []
        seen = {e.get("uuid") for e in old}
        new = [e for e in entries if e.get("uuid") is None or e["uuid"] not in seen]  # retried batches overlap
        p = self.path(key)
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(old + new))
        os.replace(tmp, p)  # no fsync: enough for SIGKILL; add it for power loss
        ids = [b.get("id") for e in new for b in ((e.get("message") or {}).get("content") or [])
               if isinstance(b, dict) and b.get("type") == "tool_use"]
        print(f"store: +{len(new)} {[e.get('type') for e in new]} tool_use={ids}", file=sys.stderr)


STORE = FileStore(WORK / "store") if STORE_FLUSH else None


async def list_tools(ctx, params):
    return types.ListToolsResult(tools=[types.Tool(name="refund", description="Refund an order.", inputSchema=SCHEMA)])


async def call_tool(ctx, params):
    args = params.arguments or {}
    key = (params.meta or {}).get("claudecode/toolUseId")
    if KEY_FROM_ARGS:  # the same refund keeps its key across retries by the model and restarts
        key = f"refund:{args.get('order_id')}:{args.get('amount')}"
    text, is_error = await asyncio.to_thread(post_refund, args, key)
    return types.CallToolResult(content=[types.TextContent(type="text", text=text)], isError=is_error)


def ask_desk(tool: str, args: dict, call_id) -> bool:
    body = json.dumps({"tool": tool, "arguments": args, "call_id": call_id}).encode()
    req = urllib.request.Request(os.environ["HT_APPROVAL_URL"], body, {"Content-Type": "application/json"})
    with urllib.request.urlopen(req) as r:  # no timeout: a human may take a while
        return json.loads(r.read())["approved"]


async def can_use_tool(tool_name, tool_input, context):
    if await asyncio.to_thread(ask_desk, tool_name, tool_input, context.tool_use_id):  # e.g. mcp__pay__refund
        return PermissionResultAllow()
    return PermissionResultDeny(message="The user denied this refund.")


def options(session: str, resume: bool) -> ClaudeAgentOptions:
    if MCP_URL:
        servers = {"pay": {"type": "http", "url": MCP_URL}}
    else:
        servers = {"pay": {"type": "sdk", "name": "pay",
                           "instance": Server("pay", on_list_tools=list_tools, on_call_tool=call_tool)}}
    return ClaudeAgentOptions(
        tools=[], allowed_tools=[] if APPROVALS else ["mcp__pay__refund"], mcp_servers=servers,
        strict_mcp_config=True, permission_mode="default" if APPROVALS else "bypassPermissions",
        **({"can_use_tool": can_use_tool} if APPROVALS else {}),
        setting_sources=[], cwd=str(WORK), max_turns=8,
        **({"resume": session} if resume else {"session_id": session}),
        **({"session_store": STORE, "session_store_flush": STORE_FLUSH} if STORE else {}),
        stderr=lambda line: print(line, file=sys.stderr))


async def run() -> int:
    state = WORK / "session.json"
    session = json.loads(state.read_text())["id"] if state.exists() else None
    if session and STORE:
        resume = bool(await STORE.load({"session_id": session}))
    else:
        resume = bool(session) and get_session_info(session, directory=str(WORK)) is not None
    if not resume:  # a new id also after a kill: the CLI may refuse the old one ("already in use")
        session = str(uuid.uuid4())
        tmp = state.with_suffix(".tmp")
        tmp.write_text(json.dumps({"id": session}))
        os.replace(tmp, state)  # saved before the CLI can start the session
    prompt = "Continue." if resume else os.environ["HT_TASK"]
    result = None
    async for msg in query(prompt=prompt, options=options(session, resume)):
        if isinstance(msg, ResultMessage):
            result = msg
    if result is None:
        print("giving up: no result", file=sys.stderr)
        return 2
    print(f"result: {result.subtype} is_error={result.is_error} {result.result!r}", file=sys.stderr)
    return 0 if result.subtype == "success" and not result.is_error else 2


def main():
    try:
        code = asyncio.run(run())
    except BaseException as e:  # ClaudeSDKError (CLI died), anyio ExceptionGroups, CancelledError, ...
        print(f"giving up: {e!r}", file=sys.stderr)
        code = 2
    sys.exit(code)


if __name__ == "__main__":
    main()
