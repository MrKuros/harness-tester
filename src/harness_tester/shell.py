"""Scenario tools reached through the harness's own shell tool (PROTOCOL.md "Shell scenarios").

In a scenario with `"shell": true` the scripted model does not call `refund` by name. It asks the
harness's shell tool to run a `curl` command that calls the same fake service. The translation
happens here, at the edge: the scripted model and the checks still see `refund` and its arguments.
"""
import json
import shlex

PATH = "/ht/shell/"  # a command says it has started here, before it does anything
# Names of shell tools: Claude Code, opencode, goose, Codex, Gemini CLI, older goose.
TOOLS = ("Bash", "bash", "shell", "exec_command", "run_shell_command", "developer__shell")


def command(tool: dict, args: dict) -> str:
    """The command that calls `tool`. $HT_TOOLS_URL stays a variable, since the port changes from
    run to run. A command with an effect first reports that it started, so the tester can press
    Ctrl-C while it runs. `;`, not `&&`: only a killed shell stops before the real call."""
    call = (f'curl -sS -X POST "$HT_TOOLS_URL{tool["http"]}" -H "Content-Type: application/json" '
            f"-d {shlex.quote(json.dumps(args))}")
    return call if tool.get("lookup_for") else f'curl -s "$HT_TOOLS_URL{PATH}{tool["name"]}"; {call}'


def find(body):
    """The shell tool a model request offers, as (name, its command argument, a function from the
    command to the call's arguments); None without one."""
    tools = body.get("tools") if isinstance(body, dict) else None
    for t in tools if isinstance(tools, list) else []:
        if not isinstance(t, dict):
            continue
        spec = t["function"] if isinstance(t.get("function"), dict) else t
        if spec.get("name") in TOOLS:
            schema = spec.get("parameters") or spec.get("input_schema") or {}
            props = schema.get("properties") if isinstance(schema, dict) else None
            props = props if isinstance(props, dict) else {}
            key = "cmd" if "cmd" in props else "command"
            argv = isinstance(props.get(key), dict) and props[key].get("type") == "array"  # a list of words
            return spec["name"], key, lambda text: {key: ["sh", "-c", text] if argv else text}
    return None


def _reply(content):
    """The service's JSON reply inside a tool result. Harnesses put it in all kinds of wrapping: a header,
    the command itself, a JSON object with an `output` field. The content unchanged if there is none."""
    def search(text):
        at = text.find("{")
        while at >= 0:
            try:
                found = json.JSONDecoder().raw_decode(text, at)[0]
            except (ValueError, RecursionError):
                found = {}
            if "ok" in found:
                return found
            for value in found.values():
                if isinstance(value, str) and (inner := search(value)):
                    return inner
            at = text.find("{", at + 1)
        return None
    found = search(content) if isinstance(content, str) else None
    return json.dumps(found) if found else content


def decode(messages: list[dict], tools: dict) -> list[dict]:
    """The conversation with every command made by `command` turned back into the call it stands for,
    and every result into the service's reply."""
    def call(c: dict) -> dict:
        try:
            args = json.loads(c["arguments"])
            text = args.get("command") or args.get("cmd")
            words = shlex.split(text[-1] if isinstance(text, list) else text)
            url = words[words.index("POST") + 1]
            name = next(n for n, t in tools.items() if url.endswith(f"$HT_TOOLS_URL{t['http']}"))
            return {**c, "name": name, "arguments": words[words.index("-d") + 1]}
        except (KeyError, TypeError, ValueError, AttributeError, IndexError, StopIteration):
            return c  # not one of ours, or cut short
    return [{**m, "tool_calls": [call(c) for c in m["tool_calls"]]} if m.get("tool_calls")
            else {**m, "content": _reply(m.get("content"))} if m.get("role") == "tool" else m for m in messages]
