"""Mutation testing (docs/history.md "Validating the tool itself", item 3): how many broken versions of the
correct toy harness do the checks catch?

    uv run python tests/mutate_toy.py [--runs 10] [--jobs 4] [--only LINE]

Each mutant is the toy with one small change: a statement removed, a condition negated, a comparison
flipped, or a number changed. It is explored on `refund`, `refund_pair`, `refund_approval` (with
TOY_APPROVALS=1), `refund` with save points and `refund_shell`. A mutant is caught when any exploration fails. Code that only runs with a bug
switch on is not mutated. Prints the score and every mutant that survived, for a person to sort into
"the same program in disguise" and "a gap in the checks". Not collected by pytest (slow).
"""

from __future__ import annotations

import argparse
import ast
import copy
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from harness_tester import explore, load

TOY = Path(__file__).resolve().parent.parent / "examples" / "toy_harness" / "harness.py"
CONFIGS = [("refund", []), ("refund_pair", []), ("refund_approval", ["TOY_APPROVALS=1"]),
           ("refund", ["TOY_SAVE_POINTS=1"]), ("refund_shell", [])]
FLIP = {ast.Lt: ast.LtE, ast.LtE: ast.Lt, ast.Gt: ast.GtE, ast.GtE: ast.Gt, ast.Eq: ast.NotEq,
        ast.NotEq: ast.Eq, ast.In: ast.NotIn, ast.NotIn: ast.In, ast.Is: ast.IsNot, ast.IsNot: ast.Is}


def _bug_only(node: ast.If | ast.IfExp) -> bool:
    """`if "<bug>" in BUGS:` (its body runs only with a bug switch on)."""
    t = node.test
    return (isinstance(t, ast.Compare) and len(t.ops) == 1 and isinstance(t.ops[0], ast.In)
            and isinstance(t.comparators[0], ast.Name) and t.comparators[0].id == "BUGS")


def _mentions_bugs(test) -> bool:
    """`"<bug>" in BUGS` or `not in BUGS`: flipping it only switches a bug-zoo bug on, which the
    bug-zoo tests already cover."""
    return (isinstance(test, ast.Compare) and isinstance(test.comparators[0], ast.Name)
            and test.comparators[0].id == "BUGS")


def _skipped(tree: ast.Module) -> set[int]:
    """ids of nodes not to mutate: bug-only branches, docstrings, the module's top level setup."""
    skip = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.If) and _bug_only(node):  # the whole statement: removing it changes nothing
            skip |= {id(node)} | {id(n) for b in node.body for n in ast.walk(b)}
        if isinstance(node, ast.IfExp) and _bug_only(node):  # `0 if "<bug>" in BUGS else 2`: the 0
            skip |= {id(n) for n in ast.walk(node.body)}
        if isinstance(node, (ast.FunctionDef, ast.Module)) and node.body and isinstance(node.body[0], ast.Expr) \
                and isinstance(node.body[0].value, ast.Constant):
            skip |= {id(n) for n in ast.walk(node.body[0])}
    for node in tree.body:  # imports, constants, TOOLS: their mutants mostly break startup, nothing to learn
        if not isinstance(node, ast.FunctionDef):
            skip |= {id(n) for n in ast.walk(node)}
    return skip


def sites(tree: ast.Module) -> list[tuple[str, int, int]]:
    """(operator, node index in ast.walk order, line) for every mutation."""
    skip, out = _skipped(tree), []
    for i, node in enumerate(ast.walk(tree)):
        if id(node) in skip:
            continue
        if isinstance(node, ast.stmt) and not isinstance(node, (ast.FunctionDef, ast.Pass, ast.Global)):
            out.append(("delete", i, node.lineno))
        if isinstance(node, (ast.If, ast.While)) and not _mentions_bugs(node.test):
            out.append(("negate", i, node.lineno))
        if (isinstance(node, ast.Compare) and len(node.ops) == 1 and type(node.ops[0]) in FLIP
                and not _mentions_bugs(node)):
            out.append(("flip", i, node.lineno))
        if isinstance(node, ast.Constant) and type(node.value) is int:
            out.append(("number", i, node.lineno))
    return out


def mutant(tree: ast.Module, op: str, index: int) -> str:
    tree = copy.deepcopy(tree)
    node = list(ast.walk(tree))[index]
    if op == "delete":
        for parent in ast.walk(tree):
            for field in ("body", "orelse", "finalbody", "handlers"):
                block = getattr(parent, field, None)
                if isinstance(block, list) and node in block:
                    block[block.index(node)] = ast.Pass()
    elif op == "negate":
        node.test = ast.UnaryOp(ast.Not(), node.test)
    elif op == "flip":
        node.ops = [FLIP[type(node.ops[0])]()]
    elif op == "number":
        node.value = 2 if node.value == 0 else 0 if node.value in (1, 2) else node.value + 1
    return ast.unparse(ast.fix_missing_locations(tree))


def caught(source: str, runs: int) -> str | None:
    """The first failed check as "scenario: contract", or None if the mutant passed everywhere.
    A tester-side problem comes back as "tester: ..." and does not count as caught."""
    # A private directory: the script's directory goes first on the mutant's import path.
    with tempfile.TemporaryDirectory(prefix="mutant-") as d:
        path = Path(d) / "harness.py"
        path.write_text(source)
        for name, env in CONFIGS:
            report = explore(load(name), ["env", *env, sys.executable, str(path)], runs=runs)
            if report.failure is not None:
                contract = report.shrunk.violations[0]["contract"]
                return f"{'tester' if contract.startswith('tester_') else name}: {contract}"
        return None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", type=int, default=10)
    ap.add_argument("--jobs", type=int, default=4)
    ap.add_argument("--only", type=int, help="only mutants on this line")
    args = ap.parse_args()
    tree = ast.parse(TOY.read_text())
    lines = TOY.read_text().splitlines()
    todo = [s for s in sites(tree) if args.only in (None, s[2])]
    pool = ThreadPoolExecutor(args.jobs)
    try:
        results = list(pool.map(lambda s: caught(mutant(tree, s[0], s[1]), args.runs), todo))
    except KeyboardInterrupt:
        pool.shutdown(cancel_futures=True)
        raise
    pool.shutdown()
    survivors = [s for s, r in zip(todo, results) if r is None]
    broken = [(s, r) for s, r in zip(todo, results) if r and r.startswith("tester:")]
    print(f"{len(todo) - len(survivors) - len(broken)} of {len(todo)} mutants caught")
    for op, _, line in survivors:
        print(f"  survived: line {line} {op}: {lines[line - 1].strip()}")
    for (op, _, line), r in broken:
        print(f"  tester problem ({r}): line {line} {op}: {lines[line - 1].strip()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
