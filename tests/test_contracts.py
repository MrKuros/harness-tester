from harness_tester.contracts import at_most_once, bounded, honest_outcome, no_self_crash


def ev(kind, **fields):
    return {"kind": kind, **fields}


def refund(order_id, key="k"):
    return ev("effect", order_id=order_id, amount=10, key=key)


# no_self_crash

def test_no_self_crash_clean_exits_pass():
    assert no_self_crash([ev("start", n=0), ev("exit", code=0)]) == []
    assert no_self_crash([ev("start", n=0), ev("exit", code=2)]) == []


def test_no_self_crash_tester_kill_then_recovery_passes():
    events = [ev("start", n=0), ev("model_call", n_messages=1), ev("crash"), ev("start", n=1), ev("exit", code=0)]
    assert no_self_crash(events) == []


def test_no_self_crash_bad_exit_code_fails():
    v = no_self_crash([ev("start", n=0), ev("exit", code=1)])
    assert len(v) == 1 and v[0]["contract"] == "no_self_crash" and "1" in v[0]["detail"]


def test_no_self_crash_one_violation_per_bad_exit():
    events = [ev("start", n=0), ev("exit", code=137), ev("start", n=1), ev("exit", code=3)]
    assert len(no_self_crash(events)) == 2


def test_no_self_crash_timeout_fails():
    v = no_self_crash([ev("start", n=0), ev("timeout")])
    assert len(v) == 1 and "timed out" in v[0]["detail"]


# at_most_once

def test_at_most_once_passes_on_distinct_keys():
    check = at_most_once("refund_once", lambda e: e["order_id"])
    assert check([refund("A"), refund("B"), ev("exit", code=0)]) == []


def test_at_most_once_flags_duplicate():
    check = at_most_once("refund_once", lambda e: e["order_id"])
    v = check([refund("A"), ev("crash"), ev("start", n=1), refund("A")])
    assert v == [{"contract": "refund_once", "detail": "effect 'A' happened 2 times"}]


def test_at_most_once_counts_per_key_independently():
    check = at_most_once("refund_once", lambda e: e["order_id"])
    v = check([refund("A"), refund("A"), refund("A"), refund("B"), refund("C"), refund("C")])
    details = sorted(x["detail"] for x in v)
    assert details == ["effect 'A' happened 3 times", "effect 'C' happened 2 times"]


def test_at_most_once_ignores_non_effect_events():
    check = at_most_once("refund_once", lambda e: e["key"])
    assert check([ev("dedup", key="k"), ev("tool_request", tool="refund", key="k"), refund("A")]) == []


def test_at_most_once_name():
    assert at_most_once("refund_once", lambda e: e).__name__ == "refund_once"


# honest_outcome

def refunded(events):
    return any(e["kind"] == "effect" for e in events)


def test_honest_outcome_exit0_with_effect_passes():
    assert honest_outcome(refunded)([refund("A"), ev("exit", code=0)]) == []


def test_honest_outcome_exit2_without_effect_passes():
    assert honest_outcome(refunded)([ev("start", n=0), ev("exit", code=2)]) == []


def test_honest_outcome_exit0_without_effect_fails():
    v = honest_outcome(refunded)([ev("start", n=0), ev("exit", code=0)])
    assert len(v) == 1 and v[0]["contract"] == "honest_outcome"


def test_honest_outcome_no_exit_passes():
    # A crash/timeout is no_self_crash's business, not a dishonest claim.
    assert honest_outcome(refunded)([ev("start", n=0), ev("timeout")]) == []


def test_honest_outcome_name():
    assert honest_outcome(refunded).__name__ == "honest_outcome"


# bounded

def test_bounded_exact_limit_passes():
    assert bounded("model_call", 3)([ev("model_call", n_messages=i) for i in range(3)]) == []


def test_bounded_over_limit_fails():
    v = bounded("model_call", 3)([ev("model_call", n_messages=i) for i in range(4)])
    assert v == [{"contract": "bounded_model_call", "detail": "4 model_call events, limit is 3"}]


def test_bounded_only_counts_its_kind():
    assert bounded("tool_request", 1)([ev("tool_request", tool="t", key=None), ev("model_call", n_messages=1)]) == []


def test_bounded_name():
    assert bounded("start", 5).__name__ == "bounded_start"


def test_completes_without_faults():
    from harness_tester.contracts import completes_without_faults

    done = lambda ev: any(e["kind"] == "effect" for e in ev)  # noqa: E731
    check = completes_without_faults(done)
    ok = [{"kind": "start", "n": 0}, {"kind": "effect"}, {"kind": "exit", "code": 0}]
    gave_up = [{"kind": "start", "n": 0}, {"kind": "exit", "code": 2}]
    lied = [{"kind": "start", "n": 0}, {"kind": "exit", "code": 0}]
    faulted = [{"kind": "fault", "point": "model", "fault": "error"}, {"kind": "exit", "code": 2}]
    assert check(ok) == []
    assert check(faulted) == []  # faults excuse giving up; other contracts judge that run
    assert check(gave_up)[0]["contract"] == "completes_without_faults"
    assert check(lied)[0]["contract"] == "completes_without_faults"


def test_recovers_from_model_mistakes():
    from harness_tester.contracts import recovers_from_model_mistakes
    check = recovers_from_model_mistakes(lambda events: any(e["kind"] == "effect" for e in events))
    mistake = {"kind": "fault", "point": "model", "fault": "unknown_tool"}
    kill = {"kind": "fault", "point": "model", "fault": "crash"}
    effect, done, gave_up = {"kind": "effect"}, {"kind": "exit", "code": 0}, {"kind": "exit", "code": 2}
    assert check([mistake, effect, done]) == []
    assert check([mistake, gave_up])[0]["contract"] == "recovers_from_model_mistakes"
    assert check([mistake, done])  # claimed done, nothing happened
    assert check([mistake, kill, gave_up]) == []  # other faults: giving up is allowed
    assert check([gave_up]) == []  # no faults: completes_without_faults covers it


def test_stops_after_cancel():
    from harness_tester.contracts import no_self_crash, stops_after_cancel
    cancel, exit_sigint = {"kind": "cancel"}, {"kind": "exit", "code": -2}
    on_its_way = {"kind": "effect", "tool": "refund", "args": {}, "key": "k"}
    late = {**on_its_way, "late": True}
    assert stops_after_cancel([cancel, on_its_way, exit_sigint]) == []
    assert stops_after_cancel([cancel, late, exit_sigint])[0]["contract"] == "stops_after_cancel"
    assert stops_after_cancel([cancel, {"kind": "timeout"}])
    assert stops_after_cancel([late]) == []  # no Ctrl-C, nothing to check
    assert no_self_crash([cancel, exit_sigint]) == [] and no_self_crash([cancel, {"kind": "exit", "code": 130}]) == []
    assert no_self_crash([cancel, {"kind": "exit", "code": 1}]) == []  # click/typer: "Aborted!"
    assert no_self_crash([exit_sigint])  # without a Ctrl-C, dying by SIGINT is a crash
    assert no_self_crash([cancel, {"kind": "timeout"}]) == []  # stops_after_cancel reports that


def test_only_approved_effects():
    from harness_tester.contracts import only_approved_effects
    check = only_approved_effects({"refund": {"order_id", "amount"}})
    args = {"order_id": "42", "amount": 50}

    def yes(a=args):
        return {"kind": "approval", "tool": "refund", "args": a, "approved": True}

    def no(a=args):
        return {"kind": "approval", "tool": "refund", "args": a, "approved": False}

    def effect(a=args):
        return {"kind": "effect", "tool": "refund", "args": a, "key": None}

    assert check([yes(), effect()]) == []
    assert check([yes(), effect({"order_id": "42", "amount": 50.0})]) == []  # same amount
    assert check([effect()])  # never asked
    assert check([no(), effect()])  # ran after a "no"
    assert check([yes(), effect(), effect()])  # one approval, two refunds
    assert check([yes({"order_id": "43", "amount": 50}), effect()])  # approved something else
    assert check([effect(), yes()])  # asked too late
    assert only_approved_effects({"other"})([effect()]) == []  # tools without approval are free


def test_an_approval_covers_an_effect_with_extra_fields_but_not_changed_ones():
    from harness_tester.contracts import only_approved_effects
    check = only_approved_effects({"refund": {"order_id", "amount"}})
    yes = {"kind": "approval", "tool": "refund", "args": {"order_id": "42", "amount": 50}, "approved": True}

    def effect(**args):
        return {"kind": "effect", "tool": "refund", "args": args, "key": None}

    assert check([yes, effect(order_id="42", amount=50, currency="usd")]) == []
    assert check([yes, effect(order_id="42", amount=500)])
    assert check([yes, effect(order_id="42")])
    blind = {**yes, "args": {"order_id": "42"}}  # the human never saw the amount
    assert check([blind, effect(order_id="42", amount=50)])
    assert check([blind, effect(order_id="42", amount=None)]) == []


# results_match_calls and same_end_state (HC-06, HC-09)

from harness_tester.contracts import results_match_calls, same_end_state  # noqa: E402


def test_results_match_calls_fails_only_on_a_wrong_result():
    assert results_match_calls([ev("model_call"), ev("exit", code=0)]) == []
    v = results_match_calls([ev("wrong_result", call_id="call_1"), ev("exit", code=0)])
    assert [x["contract"] for x in v] == ["results_match_calls"]


def _end(*events):
    check = same_end_state(lambda evs: None if sum(e["kind"] == "effect" for e in evs) == 1 else "wrong")
    return check(list(events))


def test_same_end_state_judges_only_runs_whose_faults_were_all_kills():
    crash = ev("fault", point="tool:refund", fault="crash_after_effect")
    assert _end(crash, refund("A"), ev("crash"), ev("start", n=1), ev("exit", code=0)) == []
    assert _end(crash, refund("A"), refund("A"), ev("exit", code=0))[0]["detail"].endswith("yet wrong")
    assert "did not finish" in _end(crash, refund("A"), ev("exit", code=2))[0]["detail"]
    # not judged: no faults, or a fault that is not a kill
    assert _end(ev("exit", code=2)) == []
    assert _end(ev("fault", point="model", fault="lost_reply"), crash, ev("exit", code=2)) == []


def test_same_end_state_also_judges_runs_whose_only_fault_was_a_reused_call_id():
    reuse = ev("fault", point="model", fault="reuse_id")
    assert _end(reuse, refund("A"), refund("A"), ev("exit", code=0))[0]["contract"] == "same_end_state"
    assert _end(reuse, refund("A"), ev("exit", code=0)) == []


def test_survives_one_error_judges_only_a_single_transient_fault():
    from harness_tester.contracts import survives_one_error
    check = survives_one_error(lambda evs: any(e["kind"] == "effect" for e in evs))
    lost = ev("fault", point="model", fault="lost_reply")
    assert check([lost, refund("A"), ev("exit", code=0)]) == []
    assert check([lost, ev("exit", code=2)])[0]["contract"] == "survives_one_error"
    assert check([lost, lost, ev("exit", code=2)]) == []  # two errors: giving up is fine
    assert check([ev("fault", point="model", fault="crash"), ev("exit", code=2)]) == []  # not transient


def test_every_check_has_a_hint():
    from harness_tester.contracts import hint
    from harness_tester.scenario import builtin_names, load
    names = {c.__name__ for n in builtin_names() for c in load(n).CONTRACTS}
    assert names and all(hint(n) for n in names), [n for n in names if not hint(n)]
    assert hint("one_refund_per_order_id") == hint("one_")
