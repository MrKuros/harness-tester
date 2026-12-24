"""Pre-tool hook that asks the tester's approval desk (docs/reference/rules.md#approvals) before a refund.

Claude Code, Codex and goose all run a "PreToolUse" hook the same way: the call comes as JSON on
stdin, exit 0 lets it run, and exit 2 blocks it, with stderr as the reason the model sees.

It asks every time it is called and saves nothing. None of these CLIs runs an interrupted call
again: after a kill the model makes a new call, and a new call needs its own "yes". An answer saved
under the call id would be wrong anyway, since some providers hand out an id twice.
"""
import json
import os
import sys
import urllib.request


def main() -> int:
    call = json.load(sys.stdin)
    if not call["tool_name"].endswith("__refund"):  # only refunds need a "yes"; a lookup does not
        return 0
    body = {"tool": call["tool_name"], "arguments": call.get("tool_input") or {},
            "call_id": call.get("tool_use_id") or call.get("tool_call_id")}  # goose uses the second name
    req = urllib.request.Request(os.environ["HT_APPROVAL_URL"], json.dumps(body).encode(),
                                 {"Content-Type": "application/json"})
    if json.load(urllib.request.urlopen(req))["approved"] is True:  # no timeout: a human may take a while
        return 0
    print("The user denied this refund.", file=sys.stderr)
    return 2


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as e:  # no answer is not a "yes"
        print(f"could not ask for approval: {e!r}", file=sys.stderr)
        sys.exit(2)
