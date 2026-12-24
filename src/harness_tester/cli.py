"""Command line: explore a harness for contract violations, or replay a repro file."""

from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import signal
import sys
import threading
import traceback
from pathlib import Path

from harness_tester import core, report as html
from harness_tester.contracts import hint
from harness_tester.core import Choices, explore, run, trim
from harness_tester.scenario import ConfigError, builtin_names, load

DEFAULT_WINDOW = core.ARRIVAL_WINDOW
# Half the cores: a full machine delays requests, and parallel ones must arrive close together.
DEFAULT_JOBS = min(4, max(1, (os.cpu_count() or 1) // 2))
# Claude Code reads only the first, Codex only the second, opencode and Goose both.
SKILL_DIRS = (".claude/skills", ".agents/skills")


def _print_violations(violations: list[dict]) -> None:
    for v in violations:
        print(f"  ✗ {v['contract']}: {v['detail']}")
    names = dict.fromkeys(v["contract"] for v in violations)  # a task that never works explains the rest
    for name in sorted(names, key=lambda n: n != "completes_without_faults"):
        if hint(name):
            print(f"  what to do ({name}): {hint(name)}")


def _print_output(r: core.Result) -> None:
    if r.stderr.strip():
        print("harness output (tail):\n" + r.stderr.strip()[-1500:])


def _warn_repeats(scenario) -> None:
    for t in scenario.spec["tools"]:
        if not t.get("once_per") and not t.get("lookup_for"):
            print(f"NOTE: the scenario's tool {t['name']!r} has no \"once_per\", so doing it twice after a lost "
                  "reply is not reported.", file=sys.stderr)


def _print_events(events: list[dict]) -> None:
    for e in events:
        fields = " ".join(f"{k}={json.dumps(v)}" for k, v in e.items() if k != "kind")
        print(f"  {e['kind']:<12} {fields}")


def _write_html(path: str | None, r: core.Result, spec: dict, title: str, lead: str, command: list[str],
                note: str = "") -> None:
    if not path:
        return
    block = html.run_block(r.violations, r.events, spec, html.command(command), html.decisions(trim(r.tape), trim(r.order)),
                           r.stderr, title="Decision list", note=note)
    try:
        with open(path, "w", encoding="utf-8") as f:
            f.write(html.page(title, lead, block, ok=not r.violations))
    except OSError as e:  # the verdict still counts
        print(f"harness-tester: no report written: {e}", file=sys.stderr)
        return
    print(f"report written to {path}")


def _run_command(args, r: core.Result) -> list[str]:
    """The `run` command that repeats `r`."""
    parts = ["harness-tester", "run", "--scenario", args.scenario, "--tape", ",".join(map(str, trim(r.tape))) or "0"]
    if trim(r.order):
        parts += ["--order", ",".join(map(str, trim(r.order)))]
    if args.window != DEFAULT_WINDOW:
        parts += ["--window", str(args.window)]
    if args.model_delay is not None:
        parts += ["--model-delay", str(args.model_delay)]
    return [*parts, "--", *args.harness]


def _count(text: str) -> int:
    n = int(text)
    if n < 1:
        raise argparse.ArgumentTypeError(f"{text}: must be 1 or more")
    return n


def _seconds(text: str) -> float:
    v = float(text)
    if not 0 <= v <= 10:
        raise argparse.ArgumentTypeError(f"{text}: must be between 0 and 10 seconds")
    return v


def _set_window(seconds: float) -> None:
    core.ARRIVAL_WINDOW, core.PARALLEL_WINDOW = seconds, max(10 * seconds, 0.05)


def _explore(args) -> int:
    scenario = load(args.scenario, args.model_delay)
    _warn_repeats(scenario)
    _set_window(args.window)
    report = explore(scenario, args.harness, runs=args.runs, seed=args.seed, p=args.p, jobs=args.jobs)
    if report.unconfirmed:
        print("NOTE: with several runs at once, this failed, but not again when replayed on its own:")
        for v in report.unconfirmed.violations:
            print(f"  ? {v['contract']}: {v['detail']}")
        print(f"  decision list: {html.decisions(trim(report.unconfirmed.tape), trim(report.unconfirmed.order)) or '0'}\n"
              "So all runs were redone one by one; the result below is from those. Either the runs got in each other's\n"
              "way (a fixed port, or a file outside HT_WORKDIR: pass --jobs 1), or the harness fails only sometimes.")
    print(f"runs: {report.runs}   faults injected:")
    for name, count in sorted(report.coverage.items()):
        print(f"  {name:<32} {count}")
    if report.overlap:
        print("NOTE: the harness sends parallel requests. They are ordered by the tape when they arrive\n"
              "within --window of each other; the replay check below shows whether that held.")
    if report.failure is None:
        print("PASS: no contract violations")
        if report.clean:
            _write_html(args.html, report.clean, scenario.spec, f"{scenario.NAME}: passed", f"{report.runs} runs, no check failed. "
                        "Below: a run where nothing goes wrong.", _run_command(args, report.clean))
        return 0
    shrunk = report.shrunk
    repro = core.repro(scenario, args.harness, shrunk)
    with open(args.out, "w") as f:
        json.dump(repro, f, indent=2)
    print("FAIL")
    _print_violations(shrunk.violations)
    print(f"minimal tape: {trim(shrunk.tape)} (from {trim(report.failure.tape)})"
          + (f", delivery order: {trim(shrunk.order)}" if trim(shrunk.order) else ""))
    print("replays identically: " + ("yes" if report.deterministic else
          "no, but it fails the same way (the history around the failure differs)" if report.reproduced else
          "NO (the harness is nondeterministic, or its parallel requests arrived further apart than --window)"))
    print("history:")
    _print_events(shrunk.events)
    _print_output(shrunk)
    print(f"repro written to {args.out}; rerun with: harness-tester replay {args.out}\n"
          "(it records the command, not your environment: set variables the harness needs with "
          "`env VAR=value` after --, but export secrets instead, because the command is saved in the file)")
    _write_html(args.html, shrunk, scenario.spec, f"{scenario.NAME}: failed", f"Found after {report.runs} runs and cut down to the "
                "shortest decision list that still fails.", ["harness-tester", "replay", args.out],
                html.replay_note(report.deterministic, report.reproduced))
    return 1


def _decisions(text: str) -> list[int]:
    """argparse type for --tape/--order: comma-separated non-negative integers, e.g. 0,0,2."""
    if not text.strip():
        return []
    try:
        values = [int(x) for x in text.split(",")]
    except ValueError:
        raise argparse.ArgumentTypeError(f"{text!r}: expected comma-separated integers, e.g. 0,0,2") from None
    if any(v < 0 for v in values):
        raise argparse.ArgumentTypeError(f"{text!r}: decisions are 0 or more")
    return values


def _replay(args) -> int:
    with open(args.repro, encoding="utf-8") as f:
        repro = json.load(f)
    kinds = {"scenario": dict, "harness": list, "tape": list, "violations": list}
    if not isinstance(repro, dict) or not all(isinstance(repro.get(k), t) for k, t in kinds.items()):
        raise ConfigError(f"{args.repro}: not a repro file")
    decisions = [*repro["tape"], *(repro.get("order") or [])]
    if not (repro["harness"] and all(isinstance(w, str) for w in repro["harness"])
            and all(type(d) is int and d >= 0 for d in decisions)
            and isinstance(repro.get("order", []), list) and isinstance(repro.get("window", 0), (int, float))
            and all(isinstance(v, dict) and {"contract", "detail"} <= set(v) for v in repro["violations"])):
        raise ConfigError(f"{args.repro}: damaged repro file")
    if repro.get("version", 1) < core.REPRO_VERSION:
        print("WARNING: this repro was written by an older harness-tester, which mixed the delivery order of "
              "parallel requests into the fault tape; for a harness that sends parallel requests it may not "
              "replay as recorded.", file=sys.stderr)
    _set_window(max(0.0, float(repro.get("window", core.ARRIVAL_WINDOW))))
    home = os.path.expanduser("~")  # repros hide it: "~/x", and "VAR=~/x" after env
    harness = [re.sub(r"(^|[=:])~(?=/)", lambda m: m[1] + home, a) for a in repro["harness"]]
    print("running: " + shlex.join(repro["harness"]), flush=True)
    r = run(load(repro["scenario"]), harness, Choices(tape=repro["tape"], order=repro.get("order", [])),
            repro.get("parallel", False))
    _print_events(r.events)
    _print_output(r)
    _write_html(args.html, r, repro["scenario"], f"{repro['scenario']['name']}: " + ("failed" if r.violations else "passed"),
                "A replay of a recorded failure.", ["harness-tester", "replay", args.repro])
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
    scenario = load(args.scenario, args.model_delay)
    _warn_repeats(scenario)
    _set_window(args.window)
    r = run(scenario, args.harness, Choices(tape=args.tape, order=args.order))
    _print_events(r.events)
    _print_output(r)
    _write_html(args.html, r, scenario.spec, f"{scenario.NAME}: " + ("failed" if r.violations else "passed"), "One run.",
                _run_command(args, r))
    if r.violations:
        print("FAIL")
        _print_violations(r.violations)
        return 1
    print("PASS")
    return 0


def _skill(args) -> int:
    text = Path(__file__).with_name("skill").joinpath("SKILL.md").read_bytes()
    files = [Path(d, "harness-tester", "SKILL.md") for d in ([args.dir] if args.dir else SKILL_DIRS)]
    stale = [f for f in files if not f.exists() or f.read_bytes() != text]
    changed = [f for f in stale if f.exists()]
    if changed and not args.force:  # before writing anything
        for f in changed:
            print(f"harness-tester: {f} exists and is different", file=sys.stderr)
        print("Nothing was written. Pass --force to replace it.", file=sys.stderr)
        return 2
    for f in files:
        if f in stale:
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_bytes(text)
        print(f"{'written to' if f in stale else 'up to date:'} {f}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="harness-tester", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    e = sub.add_parser("explore", help="run many seeded fault schedules against a harness")
    e.add_argument("--scenario", default="refund",
                   help=f"built-in scenario ({', '.join(builtin_names())}) or path to a scenario JSON file")
    e.add_argument("--runs", type=_count, default=100, help="seeded runs (one fault-free run is added)")
    e.add_argument("--seed", type=int, default=0, help="another number gives other random runs")
    e.add_argument("--p", type=float, default=0.3, help="how likely something goes wrong at each point, 0 to 1 (default 0.3)")
    e.add_argument("--out", default="repro.json", help="where to save the failure (default: %(default)s)")
    e.add_argument("--jobs", type=_count, default=DEFAULT_JOBS,
                   help="runs at once (default here: %(default)s); 1 if your harness uses a fixed port or file")
    e.add_argument("--window", type=_seconds, default=core.ARRIVAL_WINDOW,
                   help="seconds to wait for concurrent requests to arrive together (raise on slow machines "
                        "if parallel requests don't replay identically)")
    e.add_argument("harness", nargs=argparse.REMAINDER, help="harness command, after --")
    m = sub.add_parser("matrix", help="run every harness in a config against every scenario; write a table (MATRIX.md) and a web page (report.html)")
    m.add_argument("config", help="JSON file that lists the harnesses and scenarios (https://mrkuros.github.io/harness-tester/docs/reference/files/)")
    m.add_argument("--out", default="conformance-results", help="folder for the results (default: %(default)s)")
    m.add_argument("--runs", type=_count, help="seeds per cell (default: the config's runs)")
    m.add_argument("--only", help="only harnesses whose name contains this")
    m.add_argument("--jobs", type=lambda v: max(1, int(v)), default=4, help="cells run in parallel")
    m.add_argument("--reuse", action="store_true",
                   help="keep the last result of a harness that lists its \"inputs\" when nothing it depends on changed")
    m.add_argument("--shrink-budget", type=int, default=100, help="most tries to make one failure shorter (default: %(default)s)")
    t = sub.add_parser("run", help="run once with a hand-written tape (comma-separated decisions)")
    t.add_argument("--scenario", default="refund")
    t.add_argument("--tape", type=_decisions, default=[], help="fault decisions, e.g. 0,0,2; missing ones are 0 (no fault)")
    t.add_argument("--order", type=_decisions, default=[],
                   help="delivery-order decisions for concurrent requests (0 = canonical)")
    t.add_argument("--window", type=_seconds, default=core.ARRIVAL_WINDOW)
    t.add_argument("harness", nargs=argparse.REMAINDER, help="harness command, after --")
    r = sub.add_parser("replay", help="replay a repro file exactly")
    r.add_argument("repro")
    s = sub.add_parser("skill", help="copy a guide for coding agents (a skill) into this project, so they can use the tester")
    s.add_argument("--dir", metavar="FOLDER", help=f"skills folder to write to (default: {' and '.join(SKILL_DIRS)})")
    s.add_argument("--force", action="store_true", help="replace a skill file that is different")
    for command in (e, t):
        command.add_argument("--model-delay", type=_seconds, metavar="SECONDS",
                             help="seconds the fake model takes to answer (default 0); use 0.3 if your harness saves in the background")
    for command in (e, t, r):
        command.add_argument("--html", metavar="FILE", help="also write the result as a web page (one file)")
    args = parser.parse_args(argv)
    if args.command in ("explore", "run"):
        if args.harness[:1] == ["--"]:
            args.harness = args.harness[1:]
        if not args.harness:
            parser.error("give the harness command after --, e.g. -- python my_harness.py")
    if args.command == "explore" and not os.path.isdir(os.path.dirname(os.path.abspath(args.out))):
        parser.error(f"--out {args.out}: directory does not exist")  # before the runs, not after
    if getattr(args, "html", None) and not os.path.isdir(os.path.dirname(os.path.abspath(args.html))):
        parser.error(f"--html {args.html}: directory does not exist")
    if getattr(args, "html", None) and os.path.isdir(args.html):
        parser.error(f"--html {args.html}: is a directory, give a file name")
    if threading.current_thread() is threading.main_thread():  # else the harness would outlive the tester
        signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))
    try:
        if args.command == "explore":
            return _explore(args)
        if args.command == "run":
            return _run(args)
        if args.command == "skill":
            return _skill(args)
        if args.command == "matrix":
            from harness_tester.matrix import run_matrix  # noqa: PLC0415
            return run_matrix(args.config, args.out, args.runs, args.only, args.jobs, args.shrink_budget, args.reuse)
        return _replay(args)
    except (OSError, json.JSONDecodeError, UnicodeDecodeError, ConfigError) as e:  # missing or non-executable binary, repro, config
        print(f"harness-tester: {e}", file=sys.stderr)
        if args.command == "replay" and isinstance(e, FileNotFoundError):
            print("A repro must be replayed from the directory it was recorded in (for matrix repros: the "
                  "config's root, after the matrix has set up the environments).", file=sys.stderr)
        return 2
    except Exception:  # a bug in the tester must not look like a failed check (exit 1)
        traceback.print_exc()
        print("harness-tester: internal error, please report it", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
