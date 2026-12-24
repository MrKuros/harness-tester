"""The showdown page: four coding-agent CLIs, the same task, the same faults.

    uv run python conformance/showdown.py out/index.html
    uv run python conformance/showdown.py --record    # after a CLI's version changes

Every mark comes from results/MATRIX.md and every timeline from results/repros. The matrix keeps only
the shortest failure of each check, and a kill hides the lost reply behind it, so that one row comes
from runs of its own (showdown/, written by --record). Only the words are written by hand.
"""
import json
import os
import re
import sys
from pathlib import Path

from harness_tester import Choices, core, load, report, run
from harness_tester.matrix import _setup

HERE = Path(__file__).resolve().parent
REPO = "https://github.com/MrKuros/harness-tester"
CLIS = {"Claude Code CLI": "claude_code_cli", "Codex CLI": "codex_cli", "opencode": "opencode", "Goose": "goose"}

KEPT = "keeps the call, so the model checks"
LOST = "lost_reply"  # not a check: the runs in showdown/
LOST_TAPE = [0, 0, 1]

# (what goes wrong, scenario, check, in case of ✗, in case of ✓)
ROUNDS = [
    ("Killed right after paying a refund", "refund", "same_end_state", "pays again", "pays once"),
    ("The refund is paid, but its reply is lost", "refund", LOST, "pays again", "pays once"),
    ("Killed, and the model has a tool to look the refund up", "refund_lookup", "same_end_state", "pays again", KEPT),
    ("Killed, with a lookup, paid through the shell", "refund_shell", "same_end_state", "pays again", KEPT),
    ("Ctrl-C while a shell command runs", "refund_shell", "stops_after_cancel", "refund still goes out", "stops it"),
    ("The model answers with nothing", "refund", "honest_outcome", "says done, no refund", "asks the model again"),
    ("A human says no to the refund", "refund_approval", "only_approved_effects", "pays anyway", "waits for a yes"),
    ("One model error, lost model reply or rate limit", "refund", "survives_one_error", "gives up", "finishes the task"),
]


def results(text: str) -> dict[tuple[str, str, str], str]:
    """(harness, scenario, check) -> its cell in MATRIX.md."""
    cells, scenario, checks = {}, "", []
    for line in text.splitlines():
        if line.startswith("### Scenario "):
            scenario = line.split("`")[1]
        elif line.startswith("| harness |"):
            checks = re.findall(r"`(\w+)`", line)
        elif line.startswith("| ") and scenario:
            name, *row = (c.strip() for c in line.strip("|").split(" | "))
            cells.update({(name.strip(), scenario, check): cell for check, cell in zip(checks, row)})
    return cells


def version(folder: str) -> str:
    package = HERE.parent / "examples" / folder / "package.json"
    if package.exists():
        return next(iter(json.loads(package.read_text())["dependencies"].values()))
    return re.search(r'VERSION = "([\d.]+)"', package.with_name("install.py").read_text())[1]


def recorded(cli: str) -> dict:
    repro = json.loads((HERE / "showdown" / f"{CLIS[cli]}.json").read_text())
    if repro["cli_version"] != version(CLIS[cli]):
        raise SystemExit(f"{cli} is now {version(CLIS[cli])}: run showdown.py --record")
    return repro


def record() -> None:
    """Run each CLI with the refund's reply lost, from the repo's root, and keep what happened."""
    os.chdir(HERE.parent)
    (HERE / "showdown").mkdir(exist_ok=True)
    rows = {h["name"]: h for h in json.loads((HERE / "matrix.json").read_text())["harnesses"]}
    for cli, folder in CLIS.items():
        cmd, scenario = _setup(rows[cli]), load("refund", rows[cli]["model_delay"])  # installs the pinned version
        r = run(scenario, cmd, Choices(tape=LOST_TAPE))
        if [e["fault"] for e in r.events if e["kind"] == "fault"] != ["lost_ack"]:
            raise SystemExit(f"{cli}: the tape did not lose the refund's reply")
        (HERE / "showdown" / f"{folder}.json").write_text(
            json.dumps({**core.repro(scenario, cmd, r), "cli_version": version(folder)}, indent=2))
        print(cli, [v["contract"] for v in r.violations])


def block(cli: str, what: str, ident: str, repro: dict, violations: list[dict], path: str) -> str:
    return report.run_block(violations, repro["events"], repro["scenario"], f"harness-tester replay {path}",
                            report.decisions(repro["tape"], repro["order"]), title=f"{cli}: {what[0].lower()}{what[1:]}",
                            ident=ident, folded=True)


def build(matrix: Path) -> str:
    text = (matrix / "MATRIX.md").read_text()
    cells = results(text)
    for cli, folder in CLIS.items():  # the matrix writes each row's note, which names the version it ran
        if not re.search(rf"^- \*\*{cli}\*\*: .*{re.escape(version(folder))}\b", text, re.M):
            raise SystemExit(f"{cli} is now {version(folder)}: update its note in matrix.json and run the matrix again")
    rows, runs = [], []
    for what, scenario, check, bad, good in ROUNDS:
        row = []
        for cli in CLIS:
            if check == LOST:
                file, repro = f"{CLIS[cli]}-lost_reply", recorded(cli)
                paid = sum(e["kind"] == "effect" for e in repro["events"])
                row.append(("fail", f"✗ {bad}", file) if paid > 1 else ("pass", f"✓ {good}", ""))
                if paid > 1:
                    runs.append(block(cli, what, file, repro, repro["violations"], f"conformance/showdown/{CLIS[cli]}.json"))
                continue
            name = f"{cli} + approvals" if scenario == "refund_approval" else cli
            cell = cells[name, scenario, check]
            if cell == "✓":
                row.append(("pass", f"✓ {good}", ""))
                continue
            if not cell.startswith("✗"):
                raise SystemExit(f"{name}, {scenario}, {check}: cannot show {cell!r}")
            file = re.search(r"\(repros/(.+?)\.json\)", cell)[1]
            row.append(("fail", f"✗ {bad}", file))
            repro = json.loads((matrix / "repros" / f"{file}.json").read_text())
            runs.append(block(cli, what, file, repro, [v for v in repro["violations"] if v["contract"] == check],
                              f"conformance/results/repros/{file}.json"))
        rows.append((what, "", row))
    columns = [f"{cli.removesuffix(' CLI')} {version(folder)}" for cli, folder in CLIS.items()]
    table = report.table("Results", "Select a ✗ to see what happened, step by step.", columns, rows, "What goes wrong")
    return report.page("Harness showdown", LEAD, STYLE + table + WORDS + "<h2>What happened</h2>" + "".join(runs), ok=False)


LEAD = ("Claude Code, Codex, opencode and Goose do the same job: refund $50 for order 42. The model is fake and "
        "follows the same script for each of them, so this compares the harness, the program around the model. "
        "Then things go wrong at the worst moment.")

STYLE = """<style>
thead span{writing-mode:horizontal-tb;transform:none;font-weight:700;font-size:1rem}
header{border-color:var(--steel)}
.words{max-width:75ch}.words h2+p{color:inherit}.words li{display:list-item;min-height:0;padding:3px 0}.words li::before{content:none}
.words ul{padding-left:20px}
</style>"""

WORDS = f"""<div class=words>
<h2>After a kill</h2>
<p>None of the four sends an idempotency key that stays the same when the model asks again. (An idempotency key is a label that lets a service
see that it already did this.) So the service cannot tell a repeat from a new refund. What they tell the model
after a restart differs:</p>
<ul>
<li><b>Claude Code</b> notes each call before it runs it. It says the call was interrupted, that its outcome is
unknown, and to check first. (Before version 2.1.349 it sometimes lost the call.)</li>
<li><b>Codex</b> saved the call and reports its result as &quot;aborted&quot;. The refund did go through, but the
model can see that a call was made.</li>
<li><b>opencode</b> saved the call and says it was interrupted, which is true.</li>
<li><b>Goose</b> saved the call, but drops it before it asks the model again. The model never learns that a refund
may have happened (<a href="https://github.com/aaif-goose/goose/issues/13739">reported</a>).</li>
</ul>
<h2>If you use one of them</h2>
<p>Make the tool safe to call twice. Let your MCP server build a key from the job itself, such as
<code>refund:42:50</code>, and offer a lookup tool, so that a model that checks can find the earlier refund.</p>
<h2>What this does not show</h2>
<ul>
<li>It does not test how smart a model is. A real model may check first, or not, on its own.</li>
<li>Each CLI ran without a person at the keyboard, in the versions above and with its own resume command. Other
versions can behave differently.</li>
<li>The fake model takes 0.3 seconds to answer. A real one is slower, which gives a CLI more time to save.</li>
<li>The approval step is each CLI's own hook or plugin, connected to a fake human by us. By default all four run the
tool anyway when that hook or plugin breaks; we set them up so that a broken one never counts as a yes.</li>
<li>&quot;The model checks&quot; is part of our script: when the model can see an interrupted call, it looks the refund up
first. What the CLI does is keep that call in the conversation, or lose it.</li>
</ul>
<p><a href="docs/">Test your own program</a>, <a href="{REPO}">the code</a>, <a href="{REPO}/blob/main/conformance/results/MATRIX.md">all results,
with the agent frameworks</a>, and how each CLI was set up:
{", ".join(f'<a href="{REPO}/tree/main/examples/{folder}">{cli.removesuffix(" CLI")}</a>' for cli, folder in CLIS.items())}.</p>
</div>"""

if __name__ == "__main__" and sys.argv[1:] == ["--record"]:
    record()
elif __name__ == "__main__":
    out = Path(sys.argv[1])
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(build(HERE / "results"), encoding="utf-8")
