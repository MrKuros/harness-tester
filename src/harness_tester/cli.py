"""Command line: explore a harness for contract violations, or replay a repro file."""

from __future__ import annotations

import argparse
import json
import sys

from harness_tester import core
from harness_tester.core import Choices, explore, run, trim
from harness_tester.scenario import builtin_names, load


def _print_violations(violations: list[dict]) -> None:
    for v in violations:
        print(f"  ✗ {v['contract']}: {v['detail']}")


def _print_events(events: list[dict]) -> None:
    for e in events:
        fields = " ".join(f"{k}={json.dumps(v)}" for k, v in e.items() if k != "kind")
        print(f"  {e['kind']:<12} {fields}")


def _set_window(seconds: float) -> None:
    core.ARRIVAL_WINDOW, core.PARALLEL_WINDOW = seconds, max(4 * seconds, 0.02)


def _explore(args) -> int:
    scenario = load(args.scenario)
    _set_window(args.window)
    report = explore(scenario, args.harness, runs=args.runs, seed=args.seed, p=args.p)
    print(f"runs: {report.runs}   faults injected:")
    for name, count in sorted(report.coverage.items()):
        print(f"  {name:<32} {count}")
    if report.overlap:
        print("NOTE: the harness sends parallel requests. They are ordered by the tape when they arrive\n"
              "within --window of each other; the replay check below shows whether that held.")
    if report.failure is None:
        print("PASS: no contract violations")
        return 0
    shrunk = report.shrunk
    repro = core.repro(scenario, args.harness, shrunk, report.overlap)
    with open(args.out, "w") as f:
        json.dump(repro, f, indent=2)
    print("FAIL")
    _print_violations(shrunk.violations)
    print(f"minimal tape: {trim(shrunk.tape)} (from {trim(report.failure.tape)})"
          + (f", delivery order: {trim(shrunk.order)}" if trim(shrunk.order) else ""))
    print("replays identically: " + ("yes" if report.deterministic else
          "NO (the harness is nondeterministic, or its parallel requests arrived further apart than --window)"))
    print("history:")
    _print_events(shrunk.events)
    print(f"repro written to {args.out}; rerun with: harness-tester replay {args.out}\n"
          "(it records the command, not your environment: set variables the harness needs with "
          "`env VAR=value` after --)")
    return 1


def _replay(args) -> int:
    with open(args.repro) as f:
        repro = json.load(f)
    _set_window(repro.get("window", core.ARRIVAL_WINDOW))
    r = run(load(repro["scenario"]), repro["harness"], Choices(tape=repro["tape"], order=repro.get("order", [])),
            repro.get("parallel", False))
    _print_events(r.events)
    if r.stderr.strip():
        print("harness stderr (tail):\n" + r.stderr.strip()[-1500:])
    expected = {(v["contract"], v["detail"]) for v in repro["violations"]}
    got = {(v["contract"], v["detail"]) for v in r.violations}
    if expected <= got:
        print("REPRODUCED")
        _print_violations(r.violations)
        return 1
    if got:
        print("DIFFERENT FAILURE (the recorded one did not reproduce)")
        _print_violations(r.violations)
        return 1
    print("PASS: the recorded failure no longer reproduces")
    return 0


def _run(args) -> int:
    scenario = load(args.scenario)
    _set_window(args.window)
    ints = lambda text: [int(x) for x in text.split(",") if x.strip()]  # noqa: E731
    r = run(scenario, args.harness, Choices(tape=ints(args.tape), order=ints(args.order)))
    _print_events(r.events)
    if r.stderr.strip():
        print("harness stderr (tail):\n" + r.stderr.strip()[-1500:])
    if r.violations:
        print("FAIL")
        _print_violations(r.violations)
        return 1
    print("PASS")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="harness-tester", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    e = sub.add_parser("explore", help="run many seeded fault schedules against a harness")
    e.add_argument("--scenario", default="refund",
                   help=f"built-in scenario ({', '.join(builtin_names())}) or path to a scenario JSON file")
    e.add_argument("--runs", type=int, default=100)
    e.add_argument("--seed", type=int, default=0)
    e.add_argument("--p", type=float, default=0.3, help="fault probability per decision")
    e.add_argument("--out", default="repro.json")
    e.add_argument("--window", type=float, default=core.ARRIVAL_WINDOW,
                   help="seconds to wait for concurrent requests to arrive together (raise on slow machines "
                        "if parallel requests don't replay identically)")
    e.add_argument("harness", nargs=argparse.REMAINDER, help="harness command, after --")
    m = sub.add_parser("matrix", help="run every harness in a config against every scenario; write a markdown table")
    m.add_argument("config")
    m.add_argument("--out", default="conformance-results")
    m.add_argument("--runs", type=int, help="seeds per cell (default: the config's runs)")
    m.add_argument("--only", help="only harnesses whose name contains this")
    m.add_argument("--jobs", type=int, default=4, help="cells run in parallel")
    m.add_argument("--shrink-budget", type=int, default=100)
    t = sub.add_parser("run", help="run once with a hand-written tape (comma-separated decisions)")
    t.add_argument("--scenario", default="refund")
    t.add_argument("--tape", default="", help="fault decisions, e.g. 0,0,2; missing ones are 0 (no fault)")
    t.add_argument("--order", default="", help="delivery-order decisions for concurrent requests (0 = canonical)")
    t.add_argument("--window", type=float, default=core.ARRIVAL_WINDOW)
    t.add_argument("harness", nargs=argparse.REMAINDER, help="harness command, after --")
    r = sub.add_parser("replay", help="replay a repro file exactly")
    r.add_argument("repro")
    args = parser.parse_args(argv)
    if args.command in ("explore", "run"):
        if args.harness[:1] == ["--"]:
            args.harness = args.harness[1:]
        if not args.harness:
            parser.error("give the harness command after --, e.g. -- python my_harness.py")
        return _explore(args) if args.command == "explore" else _run(args)
    if args.command == "matrix":
        from harness_tester.matrix import run_matrix
        return run_matrix(args.config, args.out, args.runs, args.only, args.jobs, args.shrink_budget)
    return _replay(args)


if __name__ == "__main__":
    sys.exit(main())
