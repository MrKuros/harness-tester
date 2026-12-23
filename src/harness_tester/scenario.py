"""Declarative scenarios: a JSON file describes the task, the tools (the fake world),
what the scripted model asks for, and the limits. No Python needed to write one.

    {
      "name": "refund",
      "task": "Refund $50 for order 42.",
      "max_faults": 3,
      "tools": [{"name": "refund", "description": "...", "input_schema": {...},
                 "http": "/refunds",            # POST path for plain-HTTP access (MCP always works)
                 "once_per": ["order_id"]}],    # an effect with the same values may happen only once
      "script": [{"tool_calls": [{"name": "refund", "arguments": {...}}]},
                 {"content": "Refund issued."}],
      "limits": {"model_call": 15, "tool_request": 15}
    }

A tool may be a read-only lookup for another: {"name": "find_refund", ..., "lookup_for": "refund"}.
It makes no effect; it answers {"ok": true, <its arguments>, "found": bool, "records": [<arguments
of each matching effect>]}. When the harness offers it, the scripted model is careful: before it
asks for a call again after an attempt that did not succeed, it looks the call up, and only asks
again if the lookup finds nothing. A harness that keeps an interrupted call in the conversation
lets the model find out it already happened; one that drops it does not.

The scripted model is stateless: it answers with the first script step that still has
unconfirmed tool calls (only those calls), or with the first content step after them.
A call counts as confirmed when the conversation holds a tool result for it whose
content is the world's JSON success response ({"ok": true, ...}) for the same arguments
(the response repeats them).
"""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

from harness_tester.contracts import (_same, at_most_once, bounded, completes_without_faults, honest_outcome,
                                      no_self_crash, only_approved_effects, recovers_from_model_mistakes,
                                      results_match_calls, same_end_state, stops_after_cancel,
                                      survives_one_error)

BUILTIN = Path(__file__).parent / "scenarios"
_TYPES = {"string": str, "number": (int, float), "integer": int, "boolean": bool, "object": dict, "array": list}


def load(ref: str | dict) -> Scenario:
    """A built-in scenario name, a path to a JSON file, or an already parsed spec."""
    if isinstance(ref, dict):
        return Scenario(ref)
    path = BUILTIN / f"{ref}.json" if (BUILTIN / f"{ref}.json").exists() else Path(ref)
    return Scenario(json.loads(path.read_text()))


def builtin_names() -> list[str]:
    return sorted(p.stem for p in BUILTIN.glob("*.json"))


def _matches(scripted: dict, name, args) -> bool:
    """A call or effect matches a scripted call when the name is the same and every scripted
    argument has an equal value. Harnesses may add defaults or turn 50 into 50.0, and may call
    an MCP tool `refund` as `mcp__<server>__refund`."""
    same = name == scripted["name"] or (isinstance(name, str) and name.startswith("mcp__")
                                        and name.endswith(f"__{scripted['name']}"))
    return (same and isinstance(args, dict)
            and all(k in args and args[k] == v for k, v in scripted["arguments"].items()))


def _result(content):
    """A tool result's JSON. A short text header before it is skipped, as a model would read past
    it (Codex sends `Wall time: ... seconds\nOutput:\n{...}`), and so is text after it. Raises
    TypeError or ValueError."""
    try:
        return json.loads(content)
    except ValueError:
        if not isinstance(content, str) or "{" not in content:
            raise
        return json.JSONDecoder().raw_decode(content, content.index("{"))[0]


def _ok(content) -> bool:
    try:
        return _result(content).get("ok") is True
    except (TypeError, ValueError, AttributeError):
        return False


def _echo_agrees(content, args) -> bool:
    """The world's success response repeats the call's arguments. False when it repeats other
    values: it is the response to a different call. Content that repeats nothing can't be judged."""
    try:
        body = _result(content)
    except (TypeError, ValueError):
        return True
    if not isinstance(body, dict) or not isinstance(args, dict):
        return True
    return all(_same(body[k]) == _same(v) for k, v in args.items() if k in body)


def _args(raw):
    try:
        return json.loads(raw)
    except (TypeError, ValueError):
        return None


def wrong_results(messages: list[dict]) -> list[str]:
    """Ids of tool results that report success for other arguments than every call with that id
    in the assistant message they answer. Calls and results sharing an id pair up one to one."""
    out, open_calls = [], []
    for m in messages:
        if m.get("role") == "assistant":
            open_calls = [(c.get("id"), _args(c.get("arguments"))) for c in m.get("tool_calls") or []]
        elif m.get("role") == "tool" and _ok(m.get("content")):
            same_id = [c for c in open_calls if c[0] == m.get("tool_call_id")]
            match = next((c for c in same_id if _echo_agrees(m["content"], c[1])), None)
            if match:
                open_calls.remove(match)
            elif same_id:
                out.append(m.get("tool_call_id"))
    return out


def _type_ok(value, t) -> bool:
    if t == "null":
        return value is None
    want = _TYPES.get(t) if isinstance(t, str) else None
    if want is None:  # unknown or unsupported type keyword: don't judge
        return True
    return isinstance(value, want) and (t == "boolean" or not isinstance(value, bool))


def _check_args(schema: dict, args) -> str | None:
    """Minimal JSON Schema check: required names and top-level `type` (a name or a list)."""
    if not isinstance(args, dict):
        return "arguments must be an object"
    for name in schema.get("required", []):
        if name not in args:
            return f"missing required argument {name!r}"
    for name, prop in schema.get("properties", {}).items():
        types = prop.get("type")
        types = types if isinstance(types, list) else [types] if types else []
        if name in args and types and not any(_type_ok(args[name], t) for t in types):
            return f"argument {name!r} must be of type {prop['type']}"
    return None


class Scenario:
    """Exposes what the core needs: NAME, TASK, MAX_FAULTS, TOOLS, World, script, CONTRACTS."""

    def __init__(self, spec: dict):
        self.spec = spec
        self.NAME = spec["name"]
        self.TASK = spec["task"]
        self.MAX_FAULTS = spec.get("max_faults", 3)
        self.tools = {t["name"]: t for t in spec["tools"]}
        self.TOOLS = [{k: t[k] for k in ("name", "description", "input_schema")} for t in spec["tools"]]
        self.lookups = {t["lookup_for"]: t for t in spec["tools"] if t.get("lookup_for")}  # tool -> its lookup
        self.shell = bool(spec.get("shell"))  # the tools are reached with the harness's own shell tool
        self.steps = spec["script"]
        self.expected = [c for step in self.steps for c in step.get("tool_calls", [])]
        limits = spec.get("limits", {"model_call": 15, "tool_request": 15})
        self.CONTRACTS = [no_self_crash]
        for t in spec["tools"]:
            fields = t.get("once_per")
            if fields:
                self.CONTRACTS.append(at_most_once(
                    f"one_{t['name']}_per_{'_'.join(fields)}",
                    lambda e, t=t, fields=fields: (e["tool"], *(e["args"].get(f) for f in fields))
                    if e["tool"] == t["name"] else ("other", id(e))))
        self.CONTRACTS += [honest_outcome(self.done), completes_without_faults(self.done),
                           survives_one_error(self.done), recovers_from_model_mistakes(self.done), stops_after_cancel,
                           results_match_calls, same_end_state(self.exact)]
        self.needs_approval = {t["name"] for t in spec["tools"] if t.get("approval")}
        if self.needs_approval:
            self.CONTRACTS.append(only_approved_effects(self.needs_approval))
        self.CONTRACTS += [bounded(kind, limit) for kind, limit in limits.items()]

    def World(self, sim) -> World:
        return World(self, sim)

    def done(self, events: list[dict]) -> bool:
        """Every tool call in the script has a matching effect in the world (by value)."""
        effects = [e for e in events if e["kind"] == "effect"]
        return all(any(_matches(c, e["tool"], e["args"]) for e in effects) for c in self.expected)

    def exact(self, events: list[dict]) -> str | None:
        """What the world holds beyond or short of the script's calls, each once; None if exact."""
        effects = [e for e in events if e["kind"] == "effect"]
        missing = 0
        for c in self.expected:
            match = next((e for e in effects if _matches(c, e["tool"], e["args"])), None)
            if match:
                effects.remove(match)
            else:
                missing += 1
        if missing:
            return f"the world misses {missing} of the task's effects"
        if effects:
            return f"the world holds {len(effects)} effect(s) beyond the task's"
        return None

    def script(self, messages: list[dict], issued: dict | None = None, offered: list | None = None) -> dict:
        """`issued` maps tool-call ids handed out by the fake model to the scripted call. `offered`:
        the tool names the request offered (a lookup is used only if the harness offers it)."""
        issued = issued or {}
        calls: dict = {}  # id -> every (name, args) asked under it; a provider may reuse an id
        for m in messages:
            for c in m.get("tool_calls") or []:
                try:
                    calls.setdefault(c.get("id"), []).append((c.get("name"), json.loads(c.get("arguments"))))
                except (TypeError, ValueError):
                    pass
        results: dict = {}  # id -> every result under it, in order
        for m in messages:
            if m.get("role") == "tool":
                results.setdefault(m.get("tool_call_id"), []).append(m.get("content"))

        def confirmed(call: dict) -> bool:
            # The k-th result under an id answers the k-th call under it, so a reused id can't let
            # a lookup's reply confirm the call it looked for.
            for i, contents in results.items():
                asked = calls.get(i, [])
                for k, content in enumerate(contents):
                    ours = (_matches(call, *asked[min(k, len(asked) - 1)]) if asked else False) \
                        or (len(asked) <= 1 and issued.get(i) == call)
                    if ours and _ok(content) and _echo_agrees(content, call["arguments"]):
                        return True
            return False

        for step in self.steps:
            if "tool_calls" not in step:
                return {"content": step.get("content", "")}
            todo = [c for c in step["tool_calls"] if not confirmed(c)]
            todo = [n for n in (self._careful(c, messages, offered or []) for c in todo) if n]
            if todo:
                return {"tool_calls": todo}
        return {"content": ""}

    def _careful(self, call: dict, messages: list[dict], offered: list) -> dict | None:
        """What to ask for instead of an unconfirmed `call`: the call itself, a lookup for it (after an
        attempt that did not succeed, when the harness offers the lookup), or None if a lookup found it."""
        spec = self.lookups.get(call["name"])
        if not spec or not any(_matches({"name": spec["name"], "arguments": {}}, n, {}) for n in offered):
            return call
        query = {k: call["arguments"][k] for k in spec["input_schema"].get("required", []) if k in call["arguments"]}
        lookup = {"name": spec["name"], "arguments": query}
        results = {m.get("tool_call_id"): m.get("content") for m in messages if m.get("role") == "tool"}
        attempted, answer = False, None  # answer: the latest lookup's result since the latest attempt
        for m in messages:
            for c in m.get("tool_calls") or []:
                name, args = c.get("name"), _args(c.get("arguments"))
                if _matches(call, name, args):
                    attempted, answer = True, None
                elif attempted and _matches(lookup, name, args):
                    answer = results.get(c.get("id"))
        if not attempted:
            return call
        try:
            body = _result(answer)
        except (TypeError, ValueError):
            return lookup  # not looked up yet, or the lookup failed: look (again)
        if not isinstance(body, dict) or body.get("ok") is not True:
            return lookup
        records = body.get("records") if isinstance(body.get("records"), list) else []
        return None if any(_matches(call, call["name"], r) for r in records) else call


class World:
    """Fake external services for a scenario's tools, with idempotency keys.

    `call` is the one place where faults and effects happen; plain HTTP (`handle`)
    and MCP both go through it. Returns an HTTP-style (status, body), or None when
    the response is lost or the harness was killed.
    """

    def __init__(self, scenario: Scenario, sim):
        self.scenario = scenario
        self.sim = sim
        self.by_key: dict[tuple, dict] = {}
        self.count: Counter = Counter()
        self.effects: list[tuple[str, dict]] = []  # (tool, arguments) of every effect, for lookups

    def approve(self, body):
        """The approval desk (PROTOCOL.md "Approvals"): the tester plays the human."""
        tool = body.get("tool") if isinstance(body, dict) else None
        args = body.get("arguments") if isinstance(body, dict) else None
        if isinstance(tool, str) and tool not in self.scenario.tools:  # MCP style: mcp__<server>__<tool>
            named = [n for n in self.scenario.tools if tool.startswith("mcp__") and tool.endswith(f"__{n}")]
            tool = named[0] if len(named) == 1 else tool
        if tool not in self.scenario.tools or not isinstance(args, dict):
            self.sim.log("bad_request", method="POST", path="/ht/approve",
                         reason='expected {"tool": <a scenario tool>, "arguments": {...}}')
            return 400, {"error": 'expected {"tool": <a scenario tool>, "arguments": {...}}'}
        fault = self.sim.fault(f"approval:{tool}", ["deny", "crash_while_waiting"])
        if fault == "crash_while_waiting":
            self.sim.crash()
            return None
        approved = fault != "deny"
        self.sim.log("approval", tool=tool, args=args, call_id=body.get("call_id"), approved=approved)
        return 200, {"approved": approved}

    def handle(self, method, path, headers, body):
        for t in self.scenario.tools.values():
            if method == "POST" and t.get("http") == path:
                return self.call(t["name"], body, headers.get("Idempotency-Key"))
        self.sim.log("not_found", method=method, path=path)
        return 404, {"error": "not found"}

    def call(self, tool: str, args, key: str | None):
        spec = self.scenario.tools.get(tool)
        if spec is None:
            return 404, {"error": f"unknown tool {tool!r}"}
        late = {"late": True} if self.sim.arrived_after_cancel() else {}  # sent after the Ctrl-C
        self.sim.log("tool_request", tool=tool, key=key, **late)
        point = f"tool:{tool}"
        fault = self.sim.fault(point, ["fail_before_effect", "crash_before_effect", "cancel", "cancel_then_fail"])
        if fault in ("cancel", "cancel_then_fail"):  # Ctrl-C as the request arrives; it was sent before
            self.sim.cancel()
            fault = "fail_before_effect" if fault == "cancel_then_fail" else None
        if fault == "fail_before_effect":
            return 503, {"error": "temporarily unavailable"}
        if fault == "crash_before_effect":
            self.sim.crash()
            return None
        problem = _check_args(spec["input_schema"], args)
        if problem:
            return 400, {"error": problem}
        if spec.get("lookup_for"):  # read-only: no effect, no fault after it
            records = [a for t, a in self.effects if t == spec["lookup_for"]
                       and all(_same(a.get(k)) == _same(v) for k, v in args.items()
                               if k in spec["input_schema"].get("properties", {}))]
            self.sim.log("lookup", tool=tool, args=args, found=len(records))
            return 200, {"ok": True, **args, "found": bool(records), "records": records}
        if key and (tool, key) in self.by_key:
            self.sim.log("dedup", tool=tool, key=key)
            return 200, self.by_key[tool, key]
        self.count[tool] += 1
        response = {"ok": True, f"{tool}_id": f"{tool}_{self.count[tool]}", **args}
        self.sim.log("effect", tool=tool, args=args, key=key, **late)
        self.effects.append((tool, args))
        if key:
            self.by_key[tool, key] = response
        # Post-effect faults are only decided once an effect really happened.
        fault = self.sim.fault(point, ["lost_ack", "crash_after_effect", "cancel_then_lost_ack"])
        if fault == "cancel_then_lost_ack":  # Ctrl-C, and the reply never arrives
            self.sim.cancel()
            fault = "lost_ack"
        if fault == "lost_ack":
            return None
        if fault == "crash_after_effect":
            self.sim.crash()
            return None
        return 200, response
