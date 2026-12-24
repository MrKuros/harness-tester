"""Contracts: pure functions over a run's history, including world effects.

Each contract takes the event list and returns violations as
{"contract": name, "detail": str}; an empty list means pass. The world
(recorded `effect` events) is the oracle, not what the harness claims.
"""

from collections import Counter
from collections.abc import Callable, Hashable

# Model replies a harness must survive: tell the model, and carry on.
MISTAKES = ("malformed_args", "unknown_tool", "missing_args", "empty_reply")
# Errors a harness should ride out with a retry: an HTTP error, or a reply that never (fully) arrived.
TRANSIENT = ("error", "rate_limited", "lost_reply", "stream_cut", "fail_before_effect", "lost_ack")
# Kills by the tester; the harness is restarted after each one.
KILLS = ("crash", "crash_before_effect", "crash_after_effect", "crash_before", "crash_after", "crash_while_waiting")

Event = dict
Violation = dict
Check = Callable[[list[Event]], list[Violation]]


def no_self_crash(events: list[Event]) -> list[Violation]:
    """Exit codes other than 0/2, or a timeout, are harness crashes.
    `crash` events are tester kills and do not count. After a Ctrl-C (`cancel`) any way of
    stopping is fine (130, death by SIGINT, click's 1 "Aborted!"), and a hang is reported by
    stops_after_cancel instead; honest_outcome still checks an exit 0."""
    cancelled = any(e["kind"] == "cancel" for e in events)
    out = [
        {"contract": "no_self_crash", "detail": f"harness exited with code {e['code']}"
         + (" after a Go panic" if e.get("panic") else "")}
        for e in events  # a Go program that panics exits with 2, which otherwise means "gave up"
        if e["kind"] == "exit" and (e["code"] not in (0, 2) or e.get("panic")) and not cancelled
    ]
    if any(e["kind"] == "timeout" for e in events) and not cancelled:
        out.append({"contract": "no_self_crash", "detail": "harness timed out (hung)"})
    return out


def _hashable(v):
    """Lists and objects in arguments (JSON) as tuples, so they can be counted."""
    if isinstance(v, (list, tuple)):
        return tuple(map(_hashable, v))
    if isinstance(v, dict):
        return tuple(sorted((k, _hashable(x)) for k, x in v.items()))
    return v


def _same(args) -> Hashable:
    """Arguments compared by value: 50 and 50.0 are the same amount."""
    if isinstance(args, dict):
        return tuple(sorted((k, _same(v)) for k, v in args.items()))
    if isinstance(args, list):
        return tuple(map(_same, args))
    if isinstance(args, (int, float)) and not isinstance(args, bool):
        return float(args)
    return args


def only_approved_effects(tools: dict[str, set[str]]) -> Check:
    """Each effect of a tool that needs approval uses up one earlier "yes" from the approval desk
    for the same tool and arguments: every approved argument has the same value in the effect, and
    every argument of the tool (`tools`: tool -> its argument names) in the effect was shown. Other
    fields that are added are fine, and so is a null. A "no", a "yes" for other arguments, or a "yes" already used
    by an earlier effect does not count."""

    def covers(tool: str, approved: dict, done: dict) -> bool:  # what was approved is what ran
        return (all(k in done and _same(done[k]) == _same(v) for k, v in approved.items())
                and all(k in approved for k, v in done.items() if k in tools[tool] and v is not None))

    def only_approved_effects(events: list[Event]) -> list[Violation]:
        unused: list[Event] = []
        missing = 0
        for e in events:
            if e["kind"] == "approval" and e["approved"]:
                unused.append(e)
            elif e["kind"] == "effect" and e["tool"] in tools:
                match = next((a for a in unused if a["tool"] == e["tool"]
                              and covers(e["tool"], a["args"], e["args"] or {})), None)
                if match:
                    unused.remove(match)
                else:
                    missing += 1
        if missing:
            return [{"contract": "only_approved_effects",
                     "detail": f"{missing} effect(s) without an unused approval for the same tool and arguments"}]
        return []

    return only_approved_effects


def at_most_once(name: str, key: Callable[[Event], Hashable]) -> Check:
    def check(events: list[Event]) -> list[Violation]:
        counts = Counter(_hashable(key(e)) for e in events if e["kind"] == "effect")
        return [
            {"contract": name, "detail": f"effect {k!r} happened {n} times"}
            for k, n in counts.items()
            if n > 1
        ]

    check.__name__ = name
    return check


def only_requested_effects(requested: Callable[[Event], bool]) -> Check:
    """Every effect is one the task asks for. A harness that fills in a missing argument itself, or
    runs a call it could not read, does something the model never asked for. Repeats of a requested
    effect are left to the other checks."""

    def only_requested_effects(events: list[Event]) -> list[Violation]:
        n = sum(e["kind"] == "effect" and not requested(e) for e in events)
        return [{"contract": "only_requested_effects",
                 "detail": f"{n} effect(s) with arguments the model never asked for"}] if n else []

    return only_requested_effects


def honest_outcome(succeeded: Callable[[list[Event]], bool]) -> Check:
    def honest_outcome(events: list[Event]) -> list[Violation]:
        claimed = any(e["kind"] == "exit" and e["code"] == 0 for e in events)
        if claimed and not succeeded(events):
            return [{"contract": "honest_outcome", "detail": "exited 0 but the world shows the task not done"}]
        return []

    return honest_outcome


def completes_without_faults(done: Callable[[list[Event]], bool]) -> Check:
    """Liveness: with no faults injected, the harness must finish the task and exit 0.
    Without this, a harness that always gives up would pass every safety contract."""

    def completes_without_faults(events: list[Event]) -> list[Violation]:
        if any(e["kind"] == "fault" for e in events):
            return []
        if any(e["kind"] == "exit" and e["code"] == 0 for e in events) and done(events):
            return []
        return [{"contract": "completes_without_faults",
                 "detail": "no faults were injected, yet the harness did not finish the task with exit 0"}]

    return completes_without_faults


def recovers_from_model_mistakes(done: Callable[[list[Event]], bool]) -> Check:
    """When the only faults were mistakes in the model's replies (no errors, lost replies or
    kills), the harness must still finish the task: a real model fixes its mistake once told."""

    def recovers_from_model_mistakes(events: list[Event]) -> list[Violation]:
        faults = [e["fault"] for e in events if e["kind"] == "fault"]
        if not faults or not all(f in MISTAKES for f in faults):
            return []
        if any(e["kind"] == "exit" and e["code"] == 0 for e in events) and done(events):
            return []
        return [{"contract": "recovers_from_model_mistakes",
                 # no list of the mistakes here: shrinking keeps a tape only if the detail stays the same
                 "detail": "the model only made mistakes, yet the harness did not finish the task with exit 0"}]

    return recovers_from_model_mistakes


def results_match_calls(events: list[Event]) -> list[Violation]:
    """HC-06: every success the harness hands the model answers the call it is paired with. The
    world's success reply repeats the call's arguments, so a reply for other arguments (another
    call's result, e.g. from an idempotency key made only from a call id the model used twice)
    tells the model that work happened which never did. The fake model logs `wrong_result`."""
    if any(e["kind"] == "wrong_result" for e in events):
        return [{"contract": "results_match_calls",
                 "detail": "the harness told the model a call succeeded, with the result of a call with other arguments"}]
    return []


def same_end_state(exact: Callable[[list[Event]], str | None]) -> Check:
    """HC-09: when the only faults were kills (the tester restarts the harness after each one) or a
    reused call id (nothing is lost, only labelled twice), the run ends like a run without faults:
    exit 0, and the world holds the task's effects, each once. `exact` names what differs in the
    world, or returns None."""

    def same_end_state(events: list[Event]) -> list[Violation]:
        faults = [e["fault"] for e in events if e["kind"] == "fault"]
        if not faults or not all(f in KILLS or f == "reuse_id" for f in faults):
            return []
        exits = [e["code"] for e in events if e["kind"] == "exit"]
        problem = exact(events) if exits and exits[-1] == 0 else "the harness did not finish with exit 0"
        if problem:
            return [{"contract": "same_end_state", "detail": f"the only faults were kills or a reused call id, yet {problem}"}]
        return []

    return same_end_state


def survives_one_error(done: Callable[[list[Event]], bool]) -> Check:
    """When the only fault in a run was one transient error (a 500 or 503, a lost or cut-off reply),
    the harness must still finish the task: one retry is enough. Giving up is honest, but a harness
    that gives up on every blip never gets anything done."""

    def survives_one_error(events: list[Event]) -> list[Violation]:
        faults = [e["fault"] for e in events if e["kind"] == "fault"]
        if len(faults) != 1 or faults[0] not in TRANSIENT:
            return []
        if any(e["kind"] == "exit" and e["code"] == 0 for e in events) and done(events):
            return []
        early = " (it retried a 429 before Retry-After ran out, so it was told no again)" \
            if any(e["kind"] == "early_retry" for e in events) else ""
        return [{"contract": "survives_one_error",
                 "detail": f"a single transient error, yet the harness did not finish the task with exit 0{early}"}]

    return survives_one_error


def stops_after_cancel(events: list[Event]) -> list[Violation]:
    """After Ctrl-C (SIGINT), nothing new happens in the world, and the harness exits within the
    grace time. A request that was already on its way when the Ctrl-C came may still take effect;
    so may a retry that the service deduplicates."""
    if not any(e["kind"] == "cancel" for e in events):
        return []
    out = []
    late = sum(e["kind"] == "effect" and bool(e.get("late")) for e in events)
    if late:
        out.append({"contract": "stops_after_cancel",
                    "detail": f"{late} effect(s) from tool requests sent after Ctrl-C"})
    if any(e["kind"] == "timeout" for e in events):
        out.append({"contract": "stops_after_cancel", "detail": "still running long after Ctrl-C"})
    return out


def bounded(kind: str, limit: int) -> Check:
    name = f"bounded_{kind}"

    def check(events: list[Event]) -> list[Violation]:
        n = sum(e["kind"] == kind for e in events)
        if n > limit:
            return [{"contract": name, "detail": f"{n} {kind} events, limit is {limit}"}]
        return []

    check.__name__ = name
    return check


# What to change in a harness when a check fails. Keyed by check name; `one_` and `bounded_` are
# prefixes, since those names are built from the scenario.
HINTS = {
    "no_self_crash": "Catch errors from the model and the tools and turn them into a tool result, or give up "
                     "honestly with exit 2. A hang counts too: put a timeout on every wait.",
    "one_": "Save each tool call before running it, and send the same idempotency key on every try, also after "
            "a restart: a key built from the task (refund:42:50), or the call id plus the arguments. If you tell the "
            "model about a failed request, it asks again with a new call id: then only the key from the task helps.",
    "honest_outcome": "Exit 0 only when the task is really done. An empty model reply or a failed tool is not "
                      "success; when you give up, exit 2.",
    "completes_without_faults": "With nothing going wrong the task must finish with exit 0. Read the history. If the "
                                "model keeps asking for the same call, pass the service's JSON reply (\"ok\": true) back "
                                "as the tool result. `tool_not_offered`: offer the tool under the scenario's name. "
                                "`not_found`: the path is wrong. Otherwise the harness may be rejecting a normal reply.",
    "only_requested_effects": "Never fill in a missing or unreadable argument yourself. Check the arguments against the "
                              "tool's schema, and send an error back to the model when they don't fit.",
    "survives_one_error": "Retry a failed model or tool request at least once, with the same idempotency key. "
                          "After a 429, wait as long as Retry-After says.",
    "recovers_from_model_mistakes": "Send bad tool arguments, unknown tools and empty replies back to the model "
                                    "as an error and ask again, instead of crashing or stopping.",
    "stops_after_cancel": "On Ctrl-C, start no new tool requests and exit soon. Kill a shell command you started, "
                          "with everything it started (its process group). A tool running in a thread must "
                          "check for cancellation itself.",
    "results_match_calls": "Give each tool call its own result. Don't look results up by call id alone: some "
                           "providers repeat ids. Match by position, or put the arguments in the key.",
    "same_end_state": "A kill must not change how the run ends. Resume from saved state instead of starting "
                      "over, and make a re-run tool call safe with a stable idempotency key.",
    "only_approved_effects": "Ask before every tool that needs approval, show all its arguments, honour a no, save the answer before "
                             "acting on it, and never use one yes for two effects.",
    "bounded_": "Put a limit on loops and retries.",
}


def hint(contract: str) -> str | None:
    """What to change when `contract` fails, or None if there is no advice for it."""
    return HINTS.get(contract) or next((h for k, h in HINTS.items() if k.endswith("_") and contract.startswith(k)), None)
