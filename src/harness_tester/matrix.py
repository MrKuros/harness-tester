"""Conformance matrix: run every harness in a config against every scenario and write a
markdown table of contract results, with a shrunk repro file for each failure.

    {
      "root": "..",                       # paths below are relative to this (default: the config's dir)
      "runs": 40,                         # seeds per cell; "p" sets the fault probability (0.3)
      "scenarios": ["refund", "refund_pair"],
      "harnesses": [
        {"name": "toy", "cmd": ["{python}", "examples/toy_harness/harness.py"]},
        {"name": "langgraph", "python": "examples/langgraph/requirements.txt",
         "cmd": ["env", "LG_KEY=1", "{python}", "examples/langgraph/harness.py"], "note": "..."},
        {"name": "vercel", "npm": "examples/vercel_ai", "cmd": ["node", "examples/vercel_ai/harness.mjs"]}
      ]
    }

`python` builds a venv once from a requirements file (cached by content hash under
`.harness-tester/venvs`) and substitutes `{python}`; without it `{python}` is this
interpreter. `npm` installs a package directory once if it has no node_modules.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from harness_tester.core import Survey, survey, trim
from harness_tester.scenario import load

POST_EFFECT = (":lost_ack", ":crash_after_effect")


def _venv(requirements: Path) -> str:
    digest = hashlib.sha256(requirements.read_bytes()).hexdigest()[:12]
    venv = Path(".harness-tester/venvs") / f"{requirements.parent.name}-{digest}"
    python = venv / "bin" / "python"
    if not python.exists():
        print(f"setting up {venv} from {requirements}", file=sys.stderr)
        if shutil.which("uv"):
            subprocess.run(["uv", "venv", "-q", str(venv)], check=True)
            subprocess.run(["uv", "pip", "install", "-q", "-p", str(python), "-r", str(requirements)], check=True)
        else:
            subprocess.run([sys.executable, "-m", "venv", str(venv)], check=True)
            subprocess.run([str(python), "-m", "pip", "install", "-q", "-r", str(requirements)], check=True)
    return str(python)  # relative to the root: repro files stay portable


def _npm(directory: Path) -> None:
    if not (directory / "node_modules").exists():
        print(f"npm install in {directory}", file=sys.stderr)
        lock = (directory / "package-lock.json").exists()
        subprocess.run(["npm", "ci" if lock else "install", "--silent"], cwd=directory, check=True)


def _setup(h: dict) -> list[str]:
    python = _venv(Path(h["python"])) if h.get("python") else "python3"
    if h.get("npm"):
        _npm(Path(h["npm"]))
    return [python if a == "{python}" else a for a in h["cmd"]]


def _slug(*parts: str) -> str:
    return "-".join(re.sub(r"[^a-z0-9]+", "_", p.lower()).strip("_") for p in parts)


def tested(contract: str, s: Survey) -> bool:
    """Whether the runs reached the states this contract is about. A pass without them is not a pass."""
    if contract.startswith("one_"):
        return any(k.endswith(POST_EFFECT) for k in s.coverage)
    if contract == "completes_without_faults":
        return s.clean > 0
    return s.runs > 0


def _table(scenario: str, rows: list[tuple[dict, Survey]], out: Path) -> list[str]:
    columns = [c for c in rows[0][1].contracts]
    columns += sorted({c for _, s in rows for c in s.findings} - set(columns))
    lines = [f"### Scenario `{scenario}`", "",
             "| harness | " + " | ".join(f"`{c}`" for c in columns) + " |",
             "|---" * (len(columns) + 1) + "|"]
    details = []
    for h, s in rows:
        cells = []
        for c in columns:
            f = s.findings.get(c)
            if f:
                repro = out / "repros" / f"{_slug(h['name'], scenario, c)}.json"
                cells.append(f"✗ [`{trim(f.shrunk.tape)}`](repros/{repro.name})" + ("" if f.deterministic else " ⚠"))
            else:
                cells.append("✓" if tested(c, s) else "untested")
        lines.append(f"| {h['name']} | " + " | ".join(cells) + " |")
        post = sum(n for k, n in s.coverage.items() if k.endswith(POST_EFFECT))
        details.append(f"- **{h['name']}**: {s.runs} runs, {s.clean} without faults, {post} post-effect faults"
                       + (f". {h['note']}" if h.get("note") else ""))
        for c, f in s.findings.items():
            details.append(f"  - `{c}`: {f.shrunk.violations[0]['detail'] if f.shrunk.violations else ''} "
                           f"(tape `{trim(f.shrunk.tape)}` from `{trim(f.first.tape)}`"
                           + ("" if f.deterministic else "; does not replay identically") + ")")
    return lines + ["", *details, ""]


def run_matrix(config_path: str, out: str, runs: int | None = None, only: str | None = None, jobs: int = 4,
               budget: int = 100) -> int:
    config_path = Path(config_path).absolute()
    config = json.loads(config_path.read_text())
    os.chdir(config_path.parent / config.get("root", "."))
    out_dir = Path(out).absolute()
    (out_dir / "repros").mkdir(parents=True, exist_ok=True)
    harnesses = [h for h in config["harnesses"] if not only or only in h["name"]]
    cmds = {h["name"]: _setup(h) for h in harnesses}  # sequential: installs must not race
    scenarios = {name: load(name) for name in config["scenarios"]}
    runs = runs or config.get("runs", 40)

    def one(job):
        h, name = job
        print(f"running {h['name']} on {name}", file=sys.stderr)
        return job, survey(scenarios[name], cmds[h["name"]], runs=runs, p=config.get("p", 0.3), budget=budget)

    jobs_list = [(h, name) for name in scenarios for h in harnesses]
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        results = list(pool.map(one, jobs_list))

    failed = 0
    lines = ["# Conformance matrix", "",
             f"{runs} seeded runs per cell. ✓ pass, ✗ fail (minimal tape, linked repro; ⚠ = repro does not "
             "replay identically), untested = the runs never reached the states the contract is about.", ""]
    for name in scenarios:
        rows = [(h, s) for (h, n), s in results if n == name]
        lines += _table(name, rows, out_dir)
        for h, s in rows:
            for c, f in s.findings.items():
                failed += 1
                repro = {"scenario": scenarios[name].spec, "harness": cmds[h["name"]], "tape": trim(f.shrunk.tape),
                         "violations": f.shrunk.violations, "events": f.shrunk.events, "stderr": f.shrunk.stderr}
                path = out_dir / "repros" / f"{_slug(h['name'], name, c)}.json"
                path.write_text(json.dumps(repro, indent=2))
    text = "\n".join(lines)
    (out_dir / "MATRIX.md").write_text(text)
    print(text)
    return 1 if failed else 0
