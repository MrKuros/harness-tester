# How it works

How the tester breaks your program, gets the same run again, and cuts a failure down. In the code and the options, your program is called a *harness*.

## The parts

```mermaid
flowchart TD
    T["The tester<br/>starts, kills and restarts your program"]
    D["Decision list<br/>what goes wrong, and when"]
    P["Your program<br/>any language"]
    M["Fake model"]
    S["Fake services<br/>HTTP or MCP"]
    V["Save points, approvals<br/>optional"]
    H["History<br/>everything that happened"]
    C["Checks"]
    T --> P
    D --> T
    P -->|HTTP| M
    P -->|HTTP| S
    P -->|HTTP| V
    M --> H
    S --> H
    V --> H
    T --> H
    H --> C
```

The tester never looks inside your program. It sees only the requests your program sends, and when and how it ends. MCP is a standard way to offer tools to AI programs.

## One run

```mermaid
sequenceDiagram
    participant T as Tester
    participant P as Your program
    participant M as Fake model
    participant S as Fake refund service
    T->>P: start, with the task and the fake addresses
    P->>M: Refund $50 for order 42
    Note over M: decision: 0, nothing goes wrong
    M->>P: call refund(42, 50)
    P->>S: refund(42, 50)
    Note over S: decision: 0, nothing goes wrong
    Note over S: the refund is paid
    Note over S: decision: 2, kill
    T-xP: kill
    T->>P: start again, same command, same folder
    P->>S: refund(42, 50) again
    Note over S: paid twice, unless both requests carry the same key
    S->>P: ok
    P->>M: the refund worked
    M->>P: Refund issued
    P->>T: exit 0
    Note over T: the checks read the history
```

The same run as a command, with a sample program that sends no key (a label on a request: the service does the work only once per key):

```sh
uv run harness-tester run --tape 0,0,2 -- env TOY_BUGS=no_idempotency python3 examples/toy_harness/harness.py
```

```
  start        n=0
  model_call   api="openai_chat" stream=false n_messages=1
  model_reply  content=null tool_calls=[{"id": "call_1", "name": "refund"}]
  tool_request tool="refund" key=null
  effect       tool="refund" args={"order_id": "42", "amount": 50} key=null
  fault        point="tool:refund" fault="crash_after_effect"
  crash        
  start        n=1
  tool_request tool="refund" key=null
  effect       tool="refund" args={"order_id": "42", "amount": 50} key=null
  model_call   api="openai_chat" stream=false n_messages=3
  model_reply  content="Refund issued for order 42." tool_calls=[]
  exit         code=0
```

An `effect` is a real change in the fake world, here a paid refund. The checks count those. They do not trust what your program says it did.

The fake model follows a script. It asks for each call until the conversation holds a success for it, then gives its last text.

## Kill and restart

1. The tester stops your program at once with `SIGKILL`, which a program cannot catch. Everything your program started is killed too ([limit on macOS](why.md#what-it-cannot-test)).
2. The open request gets no reply. Requests still waiting from the killed process are dropped.
3. The same command starts again with the same `HT_WORKDIR` folder. The fake services keep running and remember what was paid.

Kills come while a request is open, or right before or after a save that your program marks with a [save point](reference/rules.md#save-points). A run has at most `max_faults` things going wrong (3 in the built-in tests), so your program starts at most 4 times. After a Ctrl-C it is not started again.

## Decision lists

Each time something could go wrong, the tester takes one number. 0 means nothing goes wrong. Any other number picks a problem from the list for that moment ([all numbers](reference/faults.md)).

- **While searching,** the numbers are random. They are written down as they are used.
- **While replaying,** they are read from the list. Missing numbers count as 0.

Same list, same run, as long as your program does the same thing each time. The tester replays each failure it reports once more and tells you if anything differed.

`explore` does these runs and stops at the first failure (`matrix` does them all):

1. One run where nothing goes wrong.
2. One run for each problem that could have happened in run 1, alone.
3. If a tool needs approval: "yes", a kill right after the action, then "no" when asked again.
4. If a tool's reply can be lost: the action happens, its reply is lost, and the retries fail too.
5. The model's reply is lost on every try, up to `max_faults` (3 in the built-in tests).
6. Random runs, 100 unless you pass `--runs`.

## Requests sent at the same time

Which of two requests arrives first is luck, so the tester decides the order itself:

1. Each request waits 5 ms, so that others sent at the same time can join it. Once your program has sent two at a time, the wait is 50 ms.
2. Waiting requests are sorted by what they ask, not by when they arrived.
3. A second decision list, `--order`, picks which one goes next. 0 is the first in the sorted order.
4. They are handled one by one. While your program is inside a save point, all others wait.

The order has its own list, so the numbers for problems keep their meaning.

These waits do not count towards your program's 30-second limit, up to 300 seconds for each start.

## Making a failure shorter

A random run may contain problems that have nothing to do with the failure. So the tester tries smaller lists:

1. Set one number to 0, or take it out, in either list.
2. Run it. If the same check still fails in the same way, keep the smaller list and start over.
3. Stop when nothing smaller fails, or after 200 tries (100 in `matrix`).

One real case, with the refund paid twice:

| List tried | Paid twice? | |
| --- | --- | --- |
| `0,0,1,0,3` | yes | found by a random run |
| `0,0,0,0,3` | no | the 1 is needed |
| `0,0,1,0,0` | yes | the 3 is not: keep this one |
| `0,0,0`, `0,1`, `0,0` | no | nothing smaller fails |

Result: `0,0,1`, a lost reply right after the refund. It is saved with the history in `repro.json`.

## Which file does what

All in [`src/harness_tester`](https://github.com/MrKuros/harness-tester/tree/main/src/harness_tester). It uses only Python's standard library.

| File | What it does |
| --- | --- |
| `cli.py` | The commands and what they print |
| `core.py` | One run: decision lists, the fake server, the fake model's problems, kills, request order. Also searching, shortening and replaying |
| `scenario.py` | Reads the test file. The fake model's script, the fake services and the approval desk |
| `scenarios/` | The built-in tests |
| `contracts.py` | The checks, and the advice shown when one fails |
| `wire/` | One file per model API: `openai_chat.py`, `openai_responses.py`, `anthropic.py` |
| `mcp.py` | The fake MCP server |
| `shell.py` | Tests where the work goes through your program's own shell tool |
| `shim/` | Small save-point helpers for Python and JavaScript |
| `skill/` | The guide for [coding agents](coding-agents.md) that `harness-tester skill` copies |
| `matrix.py` | Many programs against many tests, and the results table |
| `report.py` | The web page report |

To add a model API, add one file to `wire/`. It is found by itself. [`wire/__init__.py`](https://github.com/MrKuros/harness-tester/blob/main/src/harness_tester/wire/__init__.py) lists what it must contain.
