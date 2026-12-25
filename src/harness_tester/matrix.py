"""Conformance matrix: run every harness in a config against every scenario and write a
markdown table of contract results, a web page (report.html) and a shrunk repro file for each failure.
The config format, key by key: docs/reference/files.md#matrix-file.

    {
      "root": "..",                       # paths below are relative to this (default: the config's dir)
      "runs": 40,                         # seeds per cell; "p" sets the fault probability (0.3)
                                          # a harness may set its own "runs" (--runs overrides all)
                                          # and "scenarios" (the ones it runs; default: all whose
                                          # tools need no approval and that have no lookup tool)
      "scenarios": ["refund", "refund_pair"],
      "harnesses": [
        {"name": "toy", "cmd": ["{python}", "examples/toy_harness/harness.py"]},
        {"name": "langgraph", "python": "examples/langgraph/requirements.txt",
         "cmd": ["env", "LG_KEY=1", "{python}", "examples/langgraph/harness.py"], "note": "..."},
        {"name": "vercel", "npm": "examples/vercel_ai", "cmd": ["node", "examples/vercel_ai/harness.mjs"]}
      ]
    }

`python` builds a venv once from a requirements file (cached by content hash under
`.harness-tester/venvs`) and substitutes `{python}`; without it `{python}` is `python3`.
`npm` installs a package directory once. A setup counts only once it has completed. `setup` is a
command run before the runs (it should do nothing when its work is already done).
`model_delay`: seconds the fake model takes to answer this harness (docs/reference/files.md).
Repro files record commands relative to the root, so replay them from there.

`inputs` lists the files and folders a harness's behaviour depends on. With `--reuse`, a harness that
has it keeps its last result for a scenario while the inputs, its config entry, the scenario, the tester,
the installed packages, the environment variables and the Python and Node versions are the same. Results
are kept in `.harness-tester/results`. Other programs the harness starts are not checked.
"""

from __future__ import annotations

import hashlib
import json
import os
import pickle
import platform
import re
import shutil
import subprocess
import sys
import threading
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from harness_tester import core, report as html
from harness_tester.contracts import MISTAKES, TRANSIENT, hint
from harness_tester.core import Survey, survey, trim
from harness_tester.scenario import ConfigError, load

POST_EFFECT = ("lost_ack", "crash_after_effect")
DONE = ".harness-tester-ok"  # written after a setup completed; a half-done install is redone


def _venv(requirements: Path) -> str:
    digest = hashlib.sha256(requirements.read_bytes()).hexdigest()[:12]
    venv = Path(".harness-tester/venvs") / f"{requirements.parent.name}-{digest}"
    python = venv / "bin" / "python"
    if not (venv / DONE).exists():
        print(f"setting up {venv} from {requirements}", file=sys.stderr)
        shutil.rmtree(venv, ignore_errors=True)
        if shutil.which("uv"):
            subprocess.run(["uv", "venv", "-q", str(venv)], check=True)
            subprocess.run(["uv", "pip", "install", "-q", "-p", str(python), "-r", str(requirements)], check=True)
        else:
            subprocess.run([sys.executable, "-m", "venv", str(venv)], check=True)
            subprocess.run([str(python), "-m", "pip", "install", "-q", "-r", str(requirements)], check=True)
        (venv / DONE).touch()
    return str(python)  # relative to the root, as recorded in repro files


def _npm_digest(directory: Path) -> str:
    return _digest([f for f in (directory / "package.json", directory / "package-lock.json") if f.exists()])


def _npm(directory: Path) -> None:
    done, digest = directory / "node_modules" / DONE, _npm_digest(directory)
    if not done.exists() or done.read_text() != digest:  # not installed, or for other package versions
        print(f"npm install in {directory}", file=sys.stderr)
        lock = (directory / "package-lock.json").exists()
        subprocess.run(["npm", "ci" if lock else "install", "--silent"], cwd=directory, check=True)
        done.write_text(digest)


def _setup(h: dict) -> list[str]:
    python = _venv(Path(h["python"])) if h.get("python") else "python3"
    if h.get("npm"):
        _npm(Path(h["npm"]))
    if h.get("setup"):  # a command that must succeed before the runs, e.g. a pinned binary download
        subprocess.run([python if a == "{python}" else a for a in h["setup"]], check=True)
    return [python if a == "{python}" else a for a in h["cmd"]]


INSTALLED = {"node_modules", "__pycache__", ".venv"}  # inside an input folder; their versions count separately
SESSION = {"_", "PWD", "OLDPWD", "SHLVL", "COLUMNS", "LINES"}  # set by the shell, different every time


def _known_keys(where: str, entry: dict, known: set[str]) -> None:
    if unknown := sorted(set(entry) - known):
        raise ConfigError(f"{where}: unknown key {', '.join(unknown)}; expected {', '.join(sorted(known))}"
                          + ('. For environment variables, start "cmd" with "env", "NAME=value"' if "env" in unknown else ""))


def _files(path: Path, seen: set[Path]) -> Iterator[Path]:
    """Every file under `path`, through links to folders too (each folder once, so loops end)."""
    if not path.is_dir():
        yield path
    elif path.resolve() not in seen:
        seen.add(path.resolve())
        for child in sorted(path.iterdir()):
            if child.name not in INSTALLED:
                yield from _files(child, seen)


def _digest(paths: list) -> str:
    """The contents of files and folders."""
    digest = hashlib.sha256()
    for path in paths:
        for f in _files(Path(path), set()):
            content = f.read_bytes() if f.is_file() else b"not a file"  # a broken link, a socket
            digest.update(f"{f}\0{f.is_file()}".encode() + hashlib.sha256(content).digest())
    return digest.hexdigest()


def _surroundings() -> list:
    """What every harness can see besides its own files."""
    versions = [subprocess.run([tool, "--version"], capture_output=True, text=True).stdout if shutil.which(tool) else ""
                for tool in ("python3", "node")]
    return [platform.platform(), sys.version, versions, sorted((k, v) for k, v in os.environ.items() if k not in SESSION)]


def _saved(h: dict, spec: dict, settings: list, surroundings: list) -> Path | None:
    """Where this harness's result for a scenario is kept; the name covers all it depends on."""
    if not h.get("inputs"):
        return None
    package = Path(__file__).parent
    tester = [f for f in sorted(package.rglob("*")) if f.is_file() and "__pycache__" not in f.parts
              and f.name not in ("cli.py", "matrix.py", "report.py")]  # these only show results
    installed = []
    if h.get("python"):  # the names carry the versions, also of packages the requirements don't pin
        venv = Path(_venv(Path(h["python"]))).parent.parent
        installed += sorted(p.name for p in venv.glob("lib/python*/site-packages/*.dist-info"))
    if h.get("npm"):
        installed.append(_npm_digest(Path(h["npm"])))
    entry = {k: v for k, v in h.items() if k not in ("name", "note", "scenarios", "runs")}
    key = json.dumps([entry, _digest(h["inputs"]), installed, _digest(tester), spec, settings, surroundings], sort_keys=True)
    return Path(".harness-tester/results") / f"{hashlib.sha256(key.encode()).hexdigest()}.pickle"


def _load(saved: Path | None) -> Survey | None:
    try:
        s = pickle.loads(saved.read_bytes()) if saved else None  # written by this tool, in the user's own folder
    except Exception:  # not there, or damaged: test again
        return None
    return s if isinstance(s, Survey) else None


def _slug(*parts: str) -> str:
    return "-".join(re.sub(r"[^a-z0-9]+", "_", p.lower()).strip("_") for p in parts)


def _tape(r) -> str:
    order = trim(r.order)
    return f"{trim(r.tape)}" + (f" order {order}" if order else "")


def tested(contract: str, s: Survey, scenario) -> bool:
    """Whether the runs reached the states this contract is about. A pass without them is not a pass.
    At-most-once needs both kinds of fault after a real effect of its own tool."""
    if contract.startswith("one_"):
        tools = [t for t in scenario.tools if contract.startswith(f"one_{t}_per_")] or list(scenario.tools)
        return any(all(s.coverage[f"tool:{t}:{k}"] for k in POST_EFFECT) for t in tools)
    if contract == "completes_without_faults":
        return s.clean > 0
    if contract == "only_approved_effects":  # a "no" from the approval desk, and a run that finished
        return any(k.endswith(":deny") for k, n in s.coverage.items() if n) and s.clean > 0
    if contract == "stops_after_cancel":  # a Ctrl-C at a model call and one at a tool request
        hits = [k for k, n in s.coverage.items() if n and k.split(":")[-1].startswith("cancel")]
        kinds = ["model:", "tool:"] + (["shell:"] if scenario.shell else [])  # and one while a command runs
        return all(any(k.startswith(kind) for k in hits) for kind in kinds)
    if contract == "recovers_from_model_mistakes":  # every kind of mistake injected, each alone in some run
        injected = {k for k in MISTAKES if s.coverage[f"model:{k}"]}
        return bool(injected) and injected <= set(s.only_mistakes)
    if contract == "results_match_calls":
        # A reused call id, where the model API can reuse one and the task has two different calls
        # (with one call, a reused id can only point at that same call).
        offered = [k for k in s.offered if k.endswith(":reuse_id")]
        if offered and len({json.dumps(c, sort_keys=True) for c in scenario.expected}) > 1:
            return any(s.coverage[k] for k in offered)
        return s.runs > 0
    if contract == "survives_one_error":  # every transient kind injected, each alone in some run
        injected = {k.split(":")[-1] for k, n in s.coverage.items() if n and k.split(":")[-1] in TRANSIENT}
        return bool(injected) and injected <= {k.split(":")[-1] for k in s.alone}
    if contract == "same_end_state":  # a run whose only faults were kills, one of them after a real effect
        return any(k.endswith(":crash_after_effect") for k in s.only_kills)
    return s.runs > 0


def _detail(f, contract: str) -> str:
    return next((v["detail"] for v in f.shrunk.violations if v["contract"] == contract), "")


def header(runs: int, root: str) -> list[str]:
    """The top of MATRIX.md: what a row, a column and each mark mean."""
    return ["# Conformance matrix", "",
             "Each row is one harness. Each column is one check. Each cell sums up "
             f"{runs} random runs (a seed each, unless the row's notes list more), plus one run where nothing "
             "goes wrong and one run for each fault that run could have hit, forced once at its first chance (with an "
             "approval desk, also a kill right after each effect followed by a \"no\" when asked again). More runs "
             "lose the reply after an action and let the retries fail too, or lose the model's reply on every try (up to the scenario's max_faults).", "",
             "How to read a cell:", "",
             "- ✓: the check passed in every run.",
             "- ✗: the check failed. The cell shows the shortest decision list that still fails it, and links "
             "to a repro file you can replay with `harness-tester replay`.",
             "- ≈ after ✗: the replay fails the same way, but some steps around the failure differ, because the "
             "harness itself does not behave the same every time.",
             "- ⚠ after ✗: the replay did not fail the same way, so treat the repro with care.",
             "- untested: the runs never reached the risky moment this check is about, so a pass would mean "
             "nothing. For the \"one refund per order\" check, the runs must include both a lost reply and a kill "
             "right after a real refund. For `results_match_calls`, the runs must include a reused call id; with a "
             "model API that never reuses ids (Anthropic, OpenAI Responses), a ✓ only means the harness never mixed "
             "up results on its own.",
             "- error: the tester could not run this harness at all.", "",
             f"Replay repro files from `{root}` (relative to the config file).", ""]


def _mark(f) -> str:
    return "" if f.deterministic else " ≈" if f.reproduced else " ⚠"


def _columns(scenario, rows) -> list[str]:
    columns = [c.__name__ for c in scenario.CONTRACTS]
    return columns + sorted({c for _, s in rows if isinstance(s, Survey) for c in s.findings} - set(columns))


def _table(name: str, scenario, rows: list[tuple[dict, Survey | Exception]]) -> list[str]:
    columns = _columns(scenario, rows)
    lines = [f"### Scenario `{name}`", "",
             "| harness | " + " | ".join(f"`{c}`" for c in columns) + " |",
             "|---" * (len(columns) + 1) + "|"]
    details = []
    for h, s in rows:
        if isinstance(s, Exception):  # the tester or the setup failed, not the harness
            lines.append(f"| {h['name']} | " + " | ".join("error" for _ in columns) + " |")
            details.append(f"- **{h['name']}**: could not run: {type(s).__name__}: {core._private(str(s))}")
            continue
        cells = []
        for c in columns:
            f = s.findings.get(c)
            if f:
                cells.append(f"✗ [`{_tape(f.shrunk)}`](repros/{_slug(h['name'], name, c)}.json)"
                             + _mark(f))
            else:
                cells.append("✓" if tested(c, s, scenario) else "untested")
        lines.append(f"| {h['name']} | " + " | ".join(cells) + " |")
        post = sum(n for k, n in s.coverage.items() if k.endswith(POST_EFFECT))
        details.append(f"- **{h['name']}**: {s.runs} runs, {s.clean} with nothing going wrong, "
                       f"{post} with a fault right after a real action"
                       + (f". {h['note']}" if h.get("note") else ""))
        for c, f in s.findings.items():
            details.append(f"  - `{c}`: {_detail(f, c)} (decision list `{_tape(f.shrunk)}`, shrunk from "
                           f"`{_tape(f.first)}`" + ("" if f.deterministic else "; the replay fails the same way, but "
                           "some steps around the failure differ" if f.reproduced else
                           "; the replay did not fail the same way") + ")")
    return lines + ["", *details, ""]


def _page(tables: list[tuple[str, object, list]], repros: str) -> str:
    """report.html: the same tables, each failure linked to its timeline below. `repros`: the folder
    of the repro files as seen from the config's root, where they must be replayed."""
    body, failures, errors = [], [], 0
    for name, scenario, rows in tables:
        columns = _columns(scenario, rows)
        cells = []
        for h, s in rows:
            if isinstance(s, Exception):
                errors += 1
                cells.append((h["name"], f"{type(s).__name__}: {s}", [("none", "error", "")] * len(columns)))
                continue
            row = []
            for c in columns:
                f, ident = s.findings.get(c), _slug(h["name"], name, c)
                if not f:
                    row.append(("pass", "✓", "") if tested(c, s, scenario) else ("none", "untested", ""))
                    continue
                decided = html.decisions(trim(f.shrunk.tape), trim(f.shrunk.order))
                row.append(("fail", f"✗ {decided}{_mark(f)}", ident))
                failures.append(html.run_block(
                    [v for v in f.shrunk.violations if v["contract"] == c], f.shrunk.events, scenario.spec,
                    html.command(["harness-tester", "replay", f"{repros}/{ident}.json"]), decided, f.shrunk.stderr,
                    title=f"{h['name']} on {name}: {c}", ident=ident, folded=True,
                    note=html.replay_note(f.deterministic, f.reproduced)))
            cells.append((h["name"], ". ".join(filter(None, [h.get("note", "").rstrip("."), f"{s.runs} runs"])), row))
        body.append(html.table(name, scenario.TASK, columns, cells))
    lead = ("Each row sums up random runs, plus one run for each fault forced on its own. Select a ✗ to see what happened. "
            "Its numbers are the decision list that causes it. ≈: a replay fails the same way, but some steps differ. "
            "⚠: a replay did not fail the same way. Untested: the runs never reached the moment the check is about. "
            "Error: the harness could not be tested. Replay from the folder that the config calls its root.")
    failed = f"<h2>What happened</h2><p>Failures: {len(failures)}</p>" + "".join(failures) if failures else ""
    return html.page("Harness test results", lead, "".join(body) + failed, ok=not failures and not errors)


def run_matrix(config_path: str, out: str, runs: int | None = None, only: str | None = None, jobs: int = 4,
               budget: int = 100, reuse: bool = False) -> int:
    config_path, out_dir = Path(config_path).absolute(), Path(out).absolute()
    config = json.loads(config_path.read_text())
    if not isinstance(config, dict) or not isinstance(config.get("scenarios"), list) or not all(
            isinstance(h, dict) and isinstance(h.get("name"), str) and isinstance(h.get("cmd"), list)
            for h in config.get("harnesses", [])):
        raise ConfigError(f"{config_path}: expected {{\"scenarios\": [...], \"harnesses\": "
                          "[{\"name\": str, \"cmd\": [...]}, ...]}")
    if not config["scenarios"] or not all(isinstance(name, str) for name in config["scenarios"]):
        raise ConfigError(f"{config_path}: \"scenarios\" must name at least one scenario")
    _known_keys("the config", config, {"root", "runs", "p", "scenarios", "harnesses"})
    for h in config.get("harnesses", []):
        _known_keys(h["name"], h, {"name", "cmd", "python", "npm", "setup", "inputs", "scenarios", "runs", "note",
                                   "model_delay"})
        if "scenarios" in h and not (isinstance(h["scenarios"], list)
                                     and all(name in config["scenarios"] for name in h["scenarios"])):
            raise ConfigError(f"{h['name']}: \"scenarios\" must be a list of names from the top-level "
                              f"\"scenarios\" ({', '.join(config['scenarios'])})")
    harnesses = [h for h in config.get("harnesses", []) if not only or only in h["name"]]
    if not harnesses:
        raise ConfigError(f"no harnesses to run in {config_path}" + (f" matching {only!r}" if only else ""))
    slugs = [_slug(h["name"]) for h in harnesses]
    if len(set(slugs)) != len(slugs):
        raise ConfigError("harness names must differ in more than punctuation and case: " + ", ".join(slugs))
    names = [_slug(name) for name in config["scenarios"]]
    if len(set(names)) != len(names):  # their repro files would overwrite each other
        raise ConfigError("scenario names must differ in more than punctuation and case: " + ", ".join(config["scenarios"]))
    forced, runs = runs, config.get("runs", 40) if runs is None else runs
    cwd = os.getcwd()
    os.chdir(config_path.parent / config.get("root", "."))  # commands and setup paths are relative to the root
    try:
        cmds = {}
        for h in harnesses:  # sequential: installs must not race
            try:
                cmds[h["name"]] = _setup(h)
            except (OSError, subprocess.CalledProcessError) as e:  # its cells say "error", the others still run
                cmds[h["name"]] = e
        scenarios = {name: load(name) for name in config["scenarios"]}

        def scenario_for(h, name):
            return load(scenarios[name].spec, h.get("model_delay"))

        for h in harnesses if reuse else []:  # before the runs, not after
            for path in h.get("inputs", []):
                if not os.path.exists(path):
                    raise ConfigError(f"{h['name']}: \"inputs\": {path} does not exist")
        for h in harnesses:  # a bad model_delay stops here
            load(config["scenarios"][0], h.get("model_delay"))
        surroundings = _surroundings() if any(h.get("inputs") for h in harnesses) else []

        def one(job):
            h, name = job
            if isinstance(cmds[h["name"]], Exception):
                return job, cmds[h["name"]]
            n = forced or h.get("runs", runs)  # a race behind several decisions needs more seeds

            def where():
                try:
                    return _saved(h, scenario_for(h, name).spec, [n, config.get("p", 0.3), budget], surroundings)
                except OSError:  # an input that can't be read matters only to --reuse
                    if reuse:
                        raise
                    return None
            saved = where()
            if reuse and (s := _load(saved)):
                print(f"reusing {h['name']} on {name}", file=sys.stderr)
                return job, s
            print(f"running {h['name']} on {name}", file=sys.stderr)
            try:
                s = survey(scenario_for(h, name), cmds[h["name"]], runs=n, p=config.get("p", 0.3), budget=budget)
            except Exception as e:  # one broken cell must not lose the others
                return job, e
            # Not a race (it deserves a new look every time), and not if a file changed during the runs.
            if saved and all(f.reproduced for f in s.findings.values()) and where() == saved:
                saved.parent.mkdir(parents=True, exist_ok=True)
                part = saved.with_suffix(f".{os.getpid()}-{threading.get_ident()}")
                part.write_bytes(pickle.dumps(s))
                part.replace(saved)  # never a half-written file
            elif saved:  # an older pass must not outlive what this run saw
                saved.unlink(missing_ok=True)
            return job, s

        with ThreadPoolExecutor(max_workers=max(1, jobs)) as pool:
            # A harness may list the scenarios it runs. Without a list it runs every scenario whose
            # tools need no approval, that has no lookup tool and that needs no shell tool: asking the
            # approval desk, offering every tool of the MCP server (so the model can look a call up)
            # and offering a shell are opt-in.
            plain = [n for n, sc in scenarios.items()
                     if not getattr(sc, "needs_approval", None) and not getattr(sc, "lookups", None)
                     and not getattr(sc, "shell", False)]
            jobs = [(h, name) for name in scenarios for h in harnesses if name in h.get("scenarios", plain)]
            if not jobs:
                raise ConfigError(f"nothing to run: {', '.join(scenarios)} only run for a harness that lists them in its "
                                  '"scenarios" (they need approvals, a lookup or a shell tool)')
            silent = [h["name"] for h in harnesses if "scenarios" not in h]
            for name in scenarios if silent else []:
                if name not in plain:
                    print(f"skipping {name} for {', '.join(silent)}: list it in a harness's \"scenarios\" to run it",
                          file=sys.stderr)
            try:
                results = list(pool.map(one, jobs))
            except BaseException:  # Ctrl-C or SIGTERM: stop the runs, or the pool waits for all of them
                core.ABORT.set()
                raise
    finally:
        core.ABORT.clear()
        os.chdir(cwd)

    (out_dir / "repros").mkdir(parents=True, exist_ok=True)
    failed = 0
    lines = header(runs, config.get("root", "."))
    repros = os.path.relpath(out_dir / "repros", config_path.parent / config.get("root", "."))
    tables = [(name, scenario, [(h, s) for (h, n), s in results if n == name]) for name, scenario in scenarios.items()]
    for name, scenario, rows in tables:
        lines += _table(name, scenario, rows)
        for h, s in rows:
            for old in (out_dir / "repros").glob(f"{_slug(h['name'], name)}-*.json"):  # from the last run
                old.unlink()
            if isinstance(s, Exception):
                failed += 1
                continue
            for c, f in s.findings.items():
                failed += 1
                path = out_dir / "repros" / f"{_slug(h['name'], name, c)}.json"
                path.write_text(json.dumps(core.repro(scenario_for(h, name), cmds[h["name"]], f.shrunk), indent=2))
    failing = sorted({c for _, s in results if isinstance(s, Survey) for c in s.findings if hint(c)})
    if failing:
        lines += ["## What to do when a check fails", "", *(f"- `{c}`: {hint(c)}" for c in failing), ""]
    text = "\n".join(lines)
    (out_dir / "MATRIX.md").write_text(text)
    print(text)
    (out_dir / "report.html").write_text(_page([t for t in tables if t[2]], repros), encoding="utf-8")
    return 1 if failed else 0
