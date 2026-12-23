"""The showdown page: four coding-agent CLIs, the same task, the same faults.

    uv run python conformance/showdown.py out/index.html

Every mark comes from results/MATRIX.md and every timeline from results/repros, so the page says
only what the matrix measured. Only the words are written by hand.
"""
import json
import re
import sys
from pathlib import Path

from harness_tester import report

HERE = Path(__file__).resolve().parent
REPO = "https://github.com/MrKuros/harness-tester"
CLIS = {"Claude Code CLI": "claude_code_cli", "Codex CLI": "codex_cli", "opencode": "opencode", "Goose": "goose"}

# (what goes wrong, scenario, check, in case of ✗, in case of ✓)
ROUNDS = [
    ("Killed right after paying a refund", "refund", "same_end_state", "pays again", "pays once"),
    ("The same, and the model can look the refund up", "refund_lookup", "same_end_state", "pays again", "checks first"),
    ("The same with a lookup, paid through the shell", "refund_shell", "same_end_state", "pays again", "checks first"),
    ("Ctrl-C while a shell command runs", "refund_shell", "stops_after_cancel", "refund still goes out", "stops it"),
    ("The model answers with nothing", "refund", "honest_outcome", "says done, no refund", "asks the model again"),
    ("A human says no to the refund", "refund_approval", "only_approved_effects", "pays anyway", "does not pay"),
    ("One error, lost reply or rate limit", "refund", "survives_one_error", "gives up", "finishes the task"),
]
# Failures that come and go; see the example's README.
SOMETIMES = {("Claude Code CLI", "refund_shell", "same_end_state")}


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


def build(matrix: Path) -> str:
    cells = results((matrix / "MATRIX.md").read_text())
    rows, runs = [], []
    for what, scenario, check, bad, good in ROUNDS:
        row = []
        for cli in CLIS:
            name = f"{cli} + approvals" if scenario == "refund_approval" else cli
            cell, sometimes = cells[name, scenario, check], (cli, scenario, check) in SOMETIMES
            if cell == "✓":  # a race that did not show up this time is still there
                row.append(("fail", f"✗ sometimes {bad}", "") if sometimes else ("pass", f"✓ {good}", ""))
                continue
            if not cell.startswith("✗"):
                raise SystemExit(f"{name}, {scenario}, {check}: cannot show {cell!r}")
            file = re.search(r"\(repros/(.+?)\.json\)", cell)[1]
            row.append(("fail", f"✗ sometimes {bad}" if sometimes else f"✗ {bad}", file))
            repro = json.loads((matrix / "repros" / f"{file}.json").read_text())
            runs.append(report.run_block(
                [v for v in repro["violations"] if v["contract"] == check], repro["events"], repro["scenario"],
                f"harness-tester replay conformance/results/repros/{file}.json",
                report.decisions(repro["tape"], repro["order"]), title=f"{cli}: {what[0].lower()}{what[1:]}", ident=file,
                folded=True, note="This is a race: a replay does not always fail." if sometimes else ""))
        rows.append((what, "", row))
    columns = [f"{cli.removesuffix(' CLI')} {version(folder)}" for cli, folder in CLIS.items()]
    table = report.table("Results", "Select a ✗ to see what happened, step by step.", columns, rows, "What goes wrong")
    return report.page("Harness showdown", LEAD, STYLE + table + WORDS + "<h2>What happened</h2>" + "".join(runs), ok=False)


LEAD = ("Claude Code, Codex, opencode and Goose do the same job: refund $50 for order 42. The model is fake and gives "
        "each of them the same answers, so any difference comes from the harness, the program around the model. "
        "Then things go wrong at the worst moment.")

STYLE = """<style>
thead span{writing-mode:horizontal-tb;transform:none;font-weight:700;font-size:1rem}
header{border-color:var(--steel)}
.words{max-width:75ch}.words h2+p{color:inherit}.words li{display:list-item;min-height:0;padding:3px 0}.words li::before{content:none}
.words ul{padding-left:20px}
</style>"""

WORDS = f"""<div class=words>
<h2>After a kill</h2>
<p>None of the four sends an idempotency key with an MCP tool call. (An idempotency key is a label that lets a service
see that it already did this.) So the service cannot tell a repeat from a new refund. What they tell the model
after a restart differs:</p>
<ul>
<li><b>Claude Code</b> saves its transcript in the background. The last call is often not saved yet, so the run
starts over.</li>
<li><b>Codex</b> saved the call and reports its result as &quot;aborted&quot;. The refund did go through, but the model at
least knows to check.</li>
<li><b>opencode</b> saved the call and says it was interrupted, which is true.</li>
<li><b>Goose</b> saved the call, but drops it before it asks the model again. The model never learns that a refund
may have happened.</li>
</ul>
<h2>If you use one of them</h2>
<p>Make the tool safe to call twice. Let your MCP server build a key from the job itself, such as
<code>refund:42:50</code>, and offer a lookup tool, so that a model that checks can find the earlier refund.</p>
<h2>What this does not show</h2>
<ul>
<li>It does not test how smart a model is. A real model may check first, or not, on its own.</li>
<li>Each CLI ran without a person at the keyboard, in the versions above and with its own resume command. Other
versions can behave differently.</li>
<li>The approval step is each CLI's own hook or plugin, connected to a fake human by us.</li>
</ul>
<p><a href="{REPO}">How the tester works</a>, <a href="{REPO}/blob/main/conformance/results/MATRIX.md">all results,
with the agent frameworks</a>, and how each CLI was set up:
{", ".join(f'<a href="{REPO}/tree/main/examples/{folder}">{cli.removesuffix(" CLI")}</a>' for cli, folder in CLIS.items())}.</p>
</div>"""

if __name__ == "__main__":
    out = Path(sys.argv[1])
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(build(HERE / "results"), encoding="utf-8")
