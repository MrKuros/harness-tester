"""The HTML report: one file with no outside links, so it opens anywhere and can be attached to a CI run.

Each run is drawn in three lanes: the model, the harness, and the outside world. The harness is a line
that breaks where the tester killed it. Everything shown comes from the harness, so everything is escaped.
"""
from __future__ import annotations

import json
import re
import shlex
from html import escape

from harness_tester import core
from harness_tester.contracts import _same, hint

ESCAPES = re.compile(r"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07\x1b]*(?:\x07|\x1b\\)|[@-Z\\-_])|[\x00-\x08\x0b-\x1f\x7f]")

FAULTS = {
    "error": "The model answers with a server error (500)", "lost_reply": "The model's reply is lost",
    "stream_cut": "The model's reply is cut off half way", "malformed_args": "The model sends broken arguments",
    "unknown_tool": "The model asks for a tool that does not exist", "missing_args": "The model leaves out an argument",
    "empty_reply": "The model answers with nothing", "reuse_id": "The model hands out the same call id twice",
    "rate_limited": "The model says to slow down (429)", "fail_before_effect": "The service answers with an error (503)",
    "lost_ack": "The service's reply is lost", "deny": "The human says no",
    "crash": "Killed", "crash_before_effect": "Killed before anything happened",
    "crash_after_effect": "Killed right after it happened", "crash_while_waiting": "Killed while waiting for the human",
    "crash_before": "Killed just before saving", "crash_after": "Killed just after saving",
    "cancel": "The tester presses Ctrl-C", "cancel_then_fail": "The tester presses Ctrl-C, and the service answers with an error",
    "cancel_then_lost_ack": "The tester presses Ctrl-C, and the service's reply is lost",
}


def _text(value) -> str:
    """Any text, safe to put in the page: escaped, without terminal codes, broken characters or the user's folders."""
    text = ESCAPES.sub("", str(value)).encode("utf-8", "replace").decode()
    return escape(core._private(text))


def command(args: list[str]) -> str:
    """A command to copy. The user's home folder becomes "$HOME", which works anywhere in a command."""
    return " ".join('"$HOME"'.join(shlex.quote(part) if part else "" for part in core._private(a, home="\0").split("\0"))
                    if a else "''" for a in args)


def decisions(tape: list[int], order: list[int]) -> str:
    return (",".join(map(str, tape)) + (" order " + ",".join(map(str, order)) if order else "")).strip()


def replay_note(identical: bool, reproduced: bool) -> str:
    return ("" if identical else "The replay fails the same way, but some steps differ." if reproduced else
            "The replay did not fail the same way, so this one depends on timing.")


def _repeat(e: dict, seen: dict, spec: dict) -> tuple[int, bool]:
    """How often this effect has happened by now, and whether that is too often: the scenario's
    `once_per` fields decide what counts as the same effect, or else its script does."""
    tool, args = e.get("tool"), e.get("args")
    fields = next((t.get("once_per") for t in spec.get("tools", []) if t["name"] == tool), None)
    same = [args.get(f) for f in fields] if fields and isinstance(args, dict) else args
    what = ("effect", tool, repr(_same(same)))
    seen[what] = seen.get(what, 0) + 1
    planned = [c for step in spec.get("script", []) for c in step.get("tool_calls", [])
               if c["name"] == tool and _same(c["arguments"]) == _same(args)]
    return seen[what], seen[what] > (1 if fields else max(1, len(planned)))


def _key(e: dict, seen: dict) -> str:
    return f"key {seen.setdefault(('key', e['key']), 1 + sum(k[0] == 'key' for k in seen))}"


def _args(args) -> str:
    if not isinstance(args, dict):
        return json.dumps(args)
    return ", ".join(f"{k} {v if isinstance(v, str) else json.dumps(v)}" for k, v in args.items())


def _times(n: int) -> str:
    return {2: "a second time", 3: "a third time"}.get(n, f"{n} times now")


def _step(e: dict, seen: dict, spec: dict) -> tuple[str, str, str] | None:
    """One event as (lane, css class, text); None for events that would only add noise."""
    kind, tool = e["kind"], e.get("tool")
    if kind == "start":
        return "harness", "start", "Harness starts" if not e.get("n") else "Harness starts again"
    if kind == "model_call":
        return "model", "out", f"Asks the model ({e.get('n_messages')} message{'' if e.get('n_messages') == 1 else 's'})"
    if kind == "model_reply":
        calls = [str(c.get("name")) for c in e.get("tool_calls") or []]
        if calls:
            return "model", "in", "Model asks for " + " and ".join(calls)
        return "model", "in", f"Model says: {e['content']}" if e.get("content") else "Model says nothing"
    if kind == "fault" and str(e.get("fault")).startswith("crash"):  # shown by the crash that follows
        return "harness", "crash", FAULTS.get(e["fault"], "Killed")
    if kind == "fault":
        return "fault", "fault", FAULTS.get(e.get("fault"), str(e.get("fault")))
    if kind == "tool_request":
        return "world", "out", f"Calls {tool}" + (f" with {_key(e, seen)}" if e.get("key") else "") + (
            " after the Ctrl-C" if e.get("late") else "")
    if kind == "effect":
        times, too_often = _repeat(e, seen, spec)
        return "world", "effect bad" if too_often or e.get("late") else "effect", (
            f"{tool} happens" + (f" {_times(times)}" if times > 1 else "")
            + (" after the Ctrl-C" if e.get("late") else "") + f": {_args(e.get('args'))}")
    if kind == "exit":
        return "harness", "exit", f"Harness exits with {e.get('code')}" + (
            " after a Go panic" if e.get("panic") else {0: ": says it is done", 2: ": says it gave up"}.get(e.get("code"), ""))
    simple = {
        "timeout": ("harness", "crash", "Harness never finished"),
        "dedup": ("world", "in", f"Service knows {_key(e, seen) if e.get('key') else 'the call'}: {tool} is not repeated"),
        "lookup": ("world", "in", f"Lookup finds {e.get('found')} earlier"),
        "approval": ("world", "in", f"Human says {'yes' if e.get('approved') else 'no'} to {tool}"),
        "shell": ("world", "out", f"Shell command for {tool} starts"),
        "wrong_result": ("model", "bad", "Gives the model another call's result"),
        "early_retry": ("model", "bad", "Asks again too early"),
        "save": ("harness", "note", f"Starts saving {e.get('point')}"),
        "saved": ("harness", "note", f"Saved {e.get('point')}"),
        "not_found": ("harness", "note", f"Asks for an address the tester does not have: {e.get('path')}"),
        "model_rejected": ("model", "bad", f"Request refused: {e.get('reason')}"),
    }
    if kind in ("order", "crash", "cancel"):  # the last two: their fault already says it
        return None
    return simple.get(kind, ("harness", "note", f"{kind} " + _args({k: v for k, v in e.items() if k != 'kind'})))


def timeline(events: list[dict], spec: dict) -> str:
    seen: dict = {}
    rows = []
    alive = False
    for lane, css, text in filter(None, (_step(e, seen, spec) for e in events)):
        alive = alive or css == "start"
        rows.append(f'<li class="{lane} {css}{"" if alive else " dead"}"><span>{_text(text)}</span></li>')
        if css in ("crash", "exit"):
            alive = False
    return ('<div class="lanes"><div class="heads" aria-hidden="true"><b>Model</b><b>Harness</b><b>Outside world</b></div>'
            f'<ol>{"".join(rows)}</ol></div>')


def run_block(violations: list[dict], events: list[dict], spec: dict, command: str, decided: str, stderr: str = "",
              title: str = "", ident: str = "", note: str = "", folded: bool = False) -> str:
    """One run: what failed, the timeline, what to do, and how to run it again."""
    stderr = stderr.strip()
    failed = "".join(f"<p class=what><code>{_text(v['contract'])}</code> {_text(v['detail'])}</p>" for v in violations)
    hints = "".join(f"<p>{_text(h)}</p>" for h in dict.fromkeys(filter(None, (hint(v["contract"]) for v in violations))))
    inner = (failed + (f"<p class=note>{_text(note)}</p>" if note else "") + timeline(events, spec)
             + (f"<h4>What to do</h4>{hints}" if hints else "")
             + f"<h4>Run it again</h4><p>From the same folder, with the environment variables your harness needs.</p><div class=cmd><code>{_text(command)}</code><button type=button>Copy</button></div>"
             + (f"<details class=log><summary>Harness output</summary><pre>{_text(stderr)}</pre></details>" if stderr else ""))
    head = f"<b>{_text(title)}</b> <code class=tape>{_text(decided or "no faults")}</code>"
    if folded:
        return f'<details class=run id="{_text(ident)}"><summary>{head}</summary>{inner}</details>'
    return f'<section class=run id="{_text(ident)}"><h3>{head}</h3>{inner}</section>'


def table(name: str, task: str, columns: list[str], rows: list[tuple[str, str, list[tuple[str, str, str]]]],
          corner: str = "Harness") -> str:
    """`rows`: (harness, note, cells); a cell is (state, text, id of its run or "")."""
    def cell(state: str, text: str, ident: str) -> str:
        inner = f'<a href="#{_text(ident)}">{_text(text)}</a>' if ident else _text(text)
        return f"<td class={state}>{inner}</td>"
    head = "".join(f"<th scope=col><span>{_text(c)}</span></th>" for c in columns)
    body = "".join(f'<tr><th scope=row>{_text(h)}<small>{_text(note)}</small></th>{"".join(cell(*c) for c in cells)}</tr>'
                   for h, note, cells in rows)
    return (f"<h2>{_text(name)}</h2><p>{_text(task)}</p><div class=scroll><table><thead><tr><th scope=col>{_text(corner)}</th>{head}"
            f"</tr></thead><tbody>{body}</tbody></table></div>")


def page(title: str, lead: str, body: str, ok: bool) -> str:
    return (f'<!doctype html><html lang=en><meta charset=utf-8><meta name=viewport content="width=device-width">'
            f"<title>{_text(title)}</title><style>{CSS}</style><main><header class={'ok' if ok else 'fail'}>"
            f"<h1>{_text(title)}</h1><p>{_text(lead)}</p></header>{body}</main><script>{JS}</script></html>\n")


CSS = """
:root{--bg:#e9edf0;--card:#fbfcfd;--ink:#17222d;--dim:#566674;--line:#b9c5ce;--steel:#2b5f8c;--hit:#f3b61f;--bad:#b9281b;
--good:#256b45;--badbg:#f8e1dd;color-scheme:light dark}
@media(prefers-color-scheme:dark){:root{--bg:#141b22;--card:#1c262f;--ink:#e3eaef;--dim:#9aabb8;--line:#3c4b58;
--steel:#7fb4e0;--hit:#f3b61f;--bad:#ff8f7f;--good:#74c69a;--badbg:#472321}}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);font:16px/1.5 system-ui,sans-serif}
main{max-width:1180px;margin:auto;padding:32px 20px 80px}
h1,h2,h3,h4,.heads,summary,thead{font-family:Bahnschrift,"DIN Alternate","Avenir Next Condensed","Roboto Condensed","Arial Narrow",system-ui,sans-serif}
h1{font-size:2.3rem;line-height:1.1;margin:0 0 8px}
h2{font-size:1.5rem;margin:48px 0 0}h2+p{margin:0 0 12px;color:var(--dim)}
h3,summary{font-size:1.15rem;margin:0}h4{margin:24px 0 4px;font-size:1rem}
header{border-left:10px solid var(--bad);padding:4px 0 4px 18px;margin-bottom:28px}header.ok{border-color:var(--good)}
header p{margin:0;max-width:70ch}
code,pre{font:.875em/1.5 ui-monospace,Menlo,Consolas,monospace}
.run{background:var(--card);border:1px solid var(--line);border-radius:6px;padding:18px 20px;margin:12px 0}
.run>summary{cursor:pointer}.run[open]>summary{margin-bottom:12px}
.tape{color:var(--dim)}.what{margin:6px 0;color:var(--bad)}.note{color:var(--dim)}
.run p{max-width:75ch;margin:4px 0}
.lanes{margin:18px 0;--mid:50%}
.heads{display:grid;grid-template-columns:1fr auto 1fr;text-align:center;color:var(--dim);border-bottom:1px solid var(--line);padding-bottom:4px}
ol{list-style:none;margin:0;padding:10px 0}
li{position:relative;display:flex;min-height:38px;align-items:center;padding:3px 0}
li::before{content:"";position:absolute;left:calc(var(--mid) - 3px);top:0;bottom:0;width:6px;background:var(--steel)}
li.dead::before{background:repeating-linear-gradient(var(--line) 0 3px,transparent 3px 9px);left:calc(var(--mid) - 1px);width:2px}
li.start::before{top:50%}li.crash+li.start{margin-top:34px}
li.crash+li.start::after{content:"";position:absolute;left:calc(var(--mid) - 1px);width:2px;top:-34px;height:34px;background:repeating-linear-gradient(var(--dim) 0 4px,transparent 4px 9px)}li.exit::before,li.crash::before{bottom:50%}
li span{position:relative;max-width:calc(50% - 26px);overflow-wrap:anywhere}
li.model span{margin:0 calc(50% + 26px) 0 auto;max-width:none;text-align:right}
li.world span{margin-left:calc(50% + 26px);max-width:none}
li.model::after,li.world::after{content:"";position:absolute;top:50%;width:16px;border-top:2px solid var(--steel)}
li.model::after{right:calc(100% - var(--mid) + 3px)}li.world::after{left:calc(var(--mid) + 3px)}
li.harness,li.fault{justify-content:center}
li.harness span,li.fault span{max-width:min(90%,46ch);text-align:center;background:var(--card);border:2px solid var(--steel);border-radius:4px;padding:2px 12px}
li.fault span{background:var(--hit);border-color:var(--hit);color:#17222d}
li.crash span{background:var(--bad);border-color:var(--bad);color:var(--card);transform:rotate(-1.5deg);font-weight:700}
li.note span{border-width:1px;color:var(--dim)}
li.effect span{border:2px solid var(--good);border-radius:4px;padding:3px 10px;font-weight:600}
li.effect.bad span{border-color:var(--bad);background:var(--badbg)}li.model.bad span{color:var(--bad)}
.cmd{display:flex;gap:10px;align-items:flex-start;background:var(--bg);border-radius:4px;padding:8px 10px}
.cmd code{flex:1;overflow-wrap:anywhere}
button{font:inherit;font-size:.875rem;color:var(--card);background:var(--steel);border:0;border-radius:4px;padding:3px 12px;cursor:pointer}
a{color:inherit}:focus-visible{outline:3px solid var(--ink);outline-offset:2px}
.log{margin-top:16px}.log pre{white-space:pre-wrap;overflow-wrap:anywhere;max-height:320px;overflow:auto}
.scroll{overflow-x:auto;background:var(--card);border:1px solid var(--line);border-radius:6px}
table{border-collapse:collapse;width:100%;font-size:.875rem}
th,td{padding:6px 8px;border-top:1px solid var(--line);text-align:center}thead th{border:0;vertical-align:bottom}
thead span{writing-mode:vertical-rl;transform:rotate(180deg);font-weight:400;white-space:nowrap}
th:first-child{text-align:left;position:sticky;left:0;background:var(--card);min-width:240px;z-index:1}
th small{display:block;font-weight:400;color:var(--dim);overflow-wrap:anywhere}
td.pass{color:var(--good)}td.fail{background:var(--badbg);color:var(--bad);font-weight:600}td.none{color:var(--dim)}
@media(max-width:640px){main{padding:20px 12px 60px}h1{font-size:1.8rem}.run{padding:14px 12px}li{font-size:.875rem}
th:first-child{min-width:110px}}
@media print{.run{break-inside:avoid}button{display:none}}
"""

JS = """
addEventListener('click',e=>{const b=e.target.closest('.cmd button');if(!b)return;
const c=b.previousElementSibling,done=t=>{b.textContent=t;setTimeout(()=>b.textContent='Copy',1500)};
const pick=()=>{getSelection().selectAllChildren(c);done('Press Ctrl+C')};
navigator.clipboard?navigator.clipboard.writeText(c.textContent).then(()=>done('Copied'),pick):pick()});
const show=()=>{const d=location.hash&&document.getElementById(decodeURIComponent(location.hash.slice(1)));
if(d&&d.tagName==='DETAILS'){d.open=true;d.scrollIntoView()}};
addEventListener('hashchange',show);show();
// The same link again: the address does not change, so there is no hashchange.
addEventListener('click',e=>{if(e.target.closest('td a'))setTimeout(show)});
"""
