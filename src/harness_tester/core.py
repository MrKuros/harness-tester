"""Simulation core for black-box mode.

One run = start fake model + fake services, launch the harness command as a
child process, inject faults chosen by `Choices`, restart the harness after
every kill, then check contracts over the recorded history.

`Choices` is the only source of nondeterminism. Every decision it makes is
appended to a tape; replaying the tape reproduces the run. Value 0 always means
"default behaviour" (no fault), so shrinking a tape toward zeros and shorter
lengths yields a minimal reproduction.

Requests are handled one at a time under a lock. For a harness that makes one
request at a time this makes replay exact. Overlapping requests are detected and
reported, because their arrival order (and so the fault each one gets) is up to
the OS scheduler.
"""

from __future__ import annotations

import itertools
import json
import os
import random
import re
import shutil
import signal
import subprocess
import tempfile
import threading
import time
from collections import Counter, deque
from collections.abc import Callable, Iterable, Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import ModuleType

from harness_tester import mcp, shell
from harness_tester.contracts import KILLS, MISTAKES
from harness_tester.scenario import wrong_results
from harness_tester.wire import FORMATS

INCARNATION_TIMEOUT = 30.0  # seconds one harness process may run before it counts as hung
HELD_LIMIT = 300.0          # seconds of tester-held time added to INCARNATION_TIMEOUT at most
CANCEL_GRACE = 10.0         # seconds a harness may take to exit after Ctrl-C (SIGINT)
SHELL_HOLD = 2.0            # seconds a harness has after a Ctrl-C to stop a shell command it started
SHELL_LINGER = 2.0          # and how long after that the tester waits for the call of a command that lived on
CANCEL_SETTLE = 0.05        # seconds between the Ctrl-C and the answer it interrupts, so the harness
                            # handles the signal first on every replay
RETRY_AFTER = 0.1         # seconds a 429 tells the harness to wait (retry-after-ms)
EARLY_SLACK = 0.02        # a retry this much before the wait is up still counts as on time
ARRIVAL_WINDOW = 0.005   # seconds each request waits, so concurrent requests are seen together
PARALLEL_WINDOW = 0.05   # used once the harness has shown it sends parallel requests (20 ms was flaky for LangGraph's background saves)


class Choices:
    """Seeded exploration, or exact replay (missing entries mean 0).

    Two decision streams: `tape` for faults and `order` for which of several concurrent
    requests goes first. Kept apart so that a fault tape means the same thing whether or
    not two requests happened to arrive close enough together to form a batch."""

    def __init__(self, seed: int | None = None, tape: list[int] | None = None, p: float = 0.3,
                 order: list[int] | None = None, force: str | list[str] | None = None):
        self._rng = {"tape": random.Random(seed), "order": random.Random(f"order-{seed}")}
        replaying = tape is not None or order is not None
        self._replay = {"tape": list(tape or []), "order": list(order or [])} if replaying else None
        self.p = p
        self.tape: list[int] = []
        self.order: list[int] = []
        # Faults to pick, in order, each the first time it is offered, as "point:fault" (e.g.
        # "tool:refund:cancel") or just the fault's name (its first point). Written to the tape as usual.
        self.force = [force] if isinstance(force, str) else list(force or [])

    def choose(self, n: int, stream: str = "tape", scale: float = 1.0, value: int | None = None) -> int:
        """`scale` multiplies the deviation probability (seeded exploration only). `value`: the
        decision is already made (a forced fault); just record it."""
        out = getattr(self, stream)
        if value is not None:
            v = value
        elif self._replay is not None:
            recorded, i = self._replay[stream], len(out)
            v = min(recorded[i], n - 1) if i < len(recorded) else 0
        elif n > 1 and self._rng[stream].random() < self.p * scale:
            v = self._rng[stream].randrange(1, n)
        else:
            v = 0
        out.append(v)
        return v


class Sim:
    """Shared state of one run: decisions, fault budget, history, harness process."""

    def __init__(self, choices: Choices, max_faults: int, parallel: bool = False):
        self.choices = choices
        self.max_faults = max_faults
        self.faults = 0
        self.events: list[dict] = []
        self.proc: subprocess.Popen | None = None
        self.workdir = ""
        self.gen = 0          # incarnation number; requests from older ones are dropped
        self.killed = False   # current incarnation was killed by the tester
        self.closed = False   # run is over; late requests are dropped
        self.call_seq = 0
        self.overlap = parallel  # the harness had two requests open at once (or did in an earlier run)
        self.lock = threading.RLock()
        # Delivery gate: requests that arrive together wait, then go one at a time in
        # an order the tape picks (choice 0 = canonical order by request content).
        self._gate = threading.Condition()
        self._pending: list[tuple] = []
        self._active: tuple | None = None
        self._picked: tuple | None = None
        self._settling = 0   # requests still inside their arrival window
        self._tickets = 0
        self._ticket_gen: dict[tuple, int] = {}
        self.holding = False  # a save point is between begin and end: nothing else may run
        self._freed = 0.0     # when the last request finished; the next pick waits a window after it
        self.cancelled_at: float | None = None  # monotonic time of the Ctrl-C, if the tester sent one
        self.hold_until = 0.0    # monotonic: a shell command is held until then, after a Ctrl-C while it ran
        self.shell_offered = False  # some model request offered a shell tool (shell scenarios)
        self._cancel_ticket = 0  # requests numbered after this arrived after the Ctrl-C
        self._arrivals = 0       # requests numbered as their first line arrives (before the body is read)
        self._local = threading.local()  # the arrival number of the request this server thread is handling
        self.issued: dict[str, dict] = {}  # tool-call id -> the scripted call it was issued for
        self.passes: Counter = Counter()   # fault point -> decisions made there so far
        self.offered: set[str] = set()     # every fault this run could have injected
        self.wrong: set = set()            # call ids already logged as `wrong_result`
        self.limited_until = 0.0           # after a 429: model requests that arrive before this get another,
        self.limited_after = 0             # if their arrival number is above this (they came after the 429)
        # Wall-clock seconds during which some request sat in one of the tester's own waits (arrival and
        # quiet windows). Added to the hang deadline, so a harness is not called hung for time the tester
        # held it. Overlapping waits count once, so this never exceeds the time that really passed.
        self.delay = 0.0
        self._waiting = 0      # requests inside a tester wait right now
        self._wait_since = 0.0

    def log(self, kind: str, **data) -> None:
        with self.lock:
            self.events.append({"kind": kind, **data})

    def fault(self, point: str, options: list[str]) -> str | None:
        """Pick one of `options` or None (no fault). Free once the budget is spent."""
        with self.lock:
            self.offered.update(f"{point}:{o}" for o in options)
            if self.faults >= self.max_faults or self.cancelled_at is not None:
                return None
            # p/k on the k-th pass of the same kind of point (model, tool before/after the effect,
            # save begin/end): a harness that passes many save points would otherwise spend the
            # fault budget there, before rarer, later points such as a tool's effect.
            where = (point.split(":")[0], *options)
            self.passes[where] += 1
            want = self.choices.force[:1]
            forced = next((o for o in options if want and want[0] in (o, f"{point}:{o}")), None)
            if forced:
                v = self.choices.choose(len(options) + 1, value=options.index(forced) + 1)
                self.choices.force.pop(0)
            else:
                v = self.choices.choose(len(options) + 1, scale=1 / self.passes[where])
            if not v:
                return None
            self.faults += 1
            self.log("fault", point=point, fault=options[v - 1])
            return options[v - 1]

    def cancel(self) -> None:
        """Ctrl-C: SIGINT to the harness's process group. The request being handled still gets
        its answer (it was sent before the Ctrl-C); the run ends when the harness exits."""
        with self.lock:
            self.log("cancel")
            self.cancelled_at, self._cancel_ticket = time.monotonic(), self._arrivals
            try:
                os.killpg(self.proc.pid, signal.SIGINT)
            except (ProcessLookupError, PermissionError):
                pass
            time.sleep(CANCEL_SETTLE)

    def arrive(self) -> int:
        self._local.arrived = time.monotonic()
        with self._gate:
            self._arrivals += 1
            return self._arrivals

    def arrived_after_cancel(self) -> bool:
        return self.cancelled_at is not None and getattr(self._local, "ticket", 0) > self._cancel_ticket

    def crash(self) -> None:
        """SIGKILL the harness and everything it started. Callers then drop the connection."""
        with self.lock:
            started = _started_in(self.workdir)  # before `killed`, which drops the requests that wait
            self.killed = True
            self.log("crash")
            if not _kill_all(self.proc, self.workdir, started):
                self.log("tester_error", what="could not kill every process the harness started")

    def _stale(self, gen: int) -> bool:
        return gen != self.gen or self.killed or self.closed

    def handle(self, gen: int, order_key: str, route, arrival: int = 0):
        """Run `route()` for a request from incarnation `gen`. Requests run one at a time;
        concurrent ones are ordered by the tape. Requests from dead incarnations are dropped
        without taking part in ordering."""
        with self._gate:
            self._tickets += 1
            ticket = (order_key, self._tickets)
            self._ticket_gen[ticket] = gen
            self._pending.append(ticket)
            self._settling += 1
            self._wait_begin()
            if len(self._pending) > 1 or self._active is not None:
                self.overlap = True
        # Fixed arrival windows; requests of one parallel batch must arrive less
        # than a window apart. Longer once overlap is seen (in this run or an earlier one of
        # the same exploration), since harnesses that send parallel requests keep doing it.
        try:
            time.sleep(PARALLEL_WINDOW if self.overlap else ARRIVAL_WINDOW)
        finally:
            with self._gate:
                self._settling -= 1
                self._wait_end()
                self._gate.notify_all()
        with self._gate:
            # Pick only once the batch is quiet: nothing running, nobody still arriving.
            while True:
                if self.holding and self._stale(self._ticket_gen[self._active]):
                    self._active, self.holding = None, False  # killed or exited inside a save
                if self._stale(gen):
                    self._pending.remove(ticket)
                    self._gate.notify_all()
                    return None
                # A thread that just got its answer sends its next request soon: wait a window
                # after each release, so it joins the batch the same way on every replay.
                # A queued request pays up to two windows (arrival + quiet); both count in `delay`.
                quiet = self._freed + (PARALLEL_WINDOW if self.overlap else ARRIVAL_WINDOW) - time.monotonic()
                free = self._active is None and self._settling == 0
                if free and quiet <= 0 and self._next() == ticket:
                    break
                if free and quiet > 0:  # the tester's own wait
                    self._wait_begin()
                    self._gate.wait(quiet)
                    self._wait_end()
                else:
                    self._gate.wait(0.05)  # timeout: a kill inside a save point frees the gate unnotified
            self._pending.remove(ticket)
            self._active, self._picked = ticket, None
        self._local.ticket = arrival
        try:
            with self.lock:
                if self._stale(gen):
                    return None
                try:
                    return route()
                except Exception as e:  # a bug in the tester must never look like a harness fault
                    self.log("tester_error", what=f"{type(e).__name__}: {e}")
                    return 500, {"error": "harness-tester internal error"}
        finally:
            with self._gate:
                if not self.holding:  # a save point's begin keeps the gate until its end
                    self._active, self._freed = None, time.monotonic()
                self._gate.notify_all()

    def wait(self, seconds: float) -> None:
        """Hold a request; the time does not count against the harness."""
        with self._gate:
            self._wait_begin()
        try:
            time.sleep(seconds)
        finally:
            with self._gate:
                self._wait_end()

    def _wait_begin(self) -> None:  # with _gate held
        if not self._waiting:
            self._wait_since = time.monotonic()
        self._waiting += 1

    def _wait_end(self) -> None:  # with _gate held
        self._waiting -= 1
        if not self._waiting:
            self.delay += time.monotonic() - self._wait_since

    def save_end(self, gen: int, point: str):
        """End of a save point: not ordered (the gate is held for it), may crash, frees the gate."""
        with self.lock:
            if self._stale(gen):
                return None
            if not self.holding:  # after a Ctrl-C saves are not held, so their ends are fine
                return (200, {}) if self.cancelled_at is not None else (400, {"error": "save point end without begin"})
            self.log("saved", point=point)
            out = (200, {})
            if self.fault(f"save:{point}", ["crash_after"]):
                self.crash()
                out = None
        with self._gate:
            self._active, self.holding, self._freed = None, False, time.monotonic()
            self._gate.notify_all()
        return out

    def _next(self) -> tuple | None:
        """The live pending request to run next. Only called while no request is running,
        so the decision is never interleaved with fault decisions."""
        live = sorted(t for t in self._pending if not self._stale(self._ticket_gen[t]))
        if self._picked not in live:
            # ties (identical requests) keep arrival order, which is harmless: they are interchangeable
            i = self.choices.choose(len(live), "order") if len(live) > 1 else 0
            self._picked = live[i] if live else None
            if len(live) > 1:
                self.log("order", batch=len(live), picked=i)
        return self._picked


def _kill_all(proc: subprocess.Popen, workdir: str, started: list[int] | None = None) -> bool:
    """SIGKILL the harness and everything it started: its process group (its pid is the group id, see
    start_new_session) and, on Linux, processes that left the group, such as a server the harness
    runs in a session of its own. Those are known by the run's HT_WORKDIR in their environment.
    They are found first, and all are frozen before any is killed: a server that sees its client die may
    save something before it is killed too. False if some are still there after 5 seconds.
    Also called after the leader was reaped, for children it left behind: Linux hands out pids
    in sequence, so the id is not reused that fast."""
    left = _started_in(workdir) if started is None else started
    for sig in (signal.SIGSTOP, signal.SIGKILL):
        for send, pid in [(os.killpg, proc.pid), *((os.kill, pid) for pid in left)]:
            try:
                send(pid, sig)
            except (ProcessLookupError, PermissionError):
                pass
    deadline = time.monotonic() + 5
    while True:
        for pid in left:
            try:
                os.kill(pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass
        left = _started_in(workdir)  # again: one may just have forked
        if not left or time.monotonic() > deadline:
            return not left
        time.sleep(0.001)


def _started_in(workdir: str) -> list[int]:
    """Processes with this HT_WORKDIR in their environment. Limit: needs /proc, so none on macOS."""
    mark, pids = f"HT_WORKDIR={workdir}".encode(), []
    for environ in Path("/proc").glob("[0-9]*/environ"):
        try:
            if mark in environ.read_bytes().split(b"\0"):
                pids.append(int(environ.parent.name))
        except OSError:  # another user's process, or gone by now
            pass
    return pids


@dataclass
class Stream:
    """A streamed (SSE) response. `cut` closes the connection before the stream ends."""
    chunks: list[bytes]
    cut: bool = False


def _stable(body):
    """Request body minus fields clients fill with counters or random values (JSON-RPC ids,
    MCP `_meta`), so the canonical order of parallel requests depends only on what they ask."""
    if not isinstance(body, dict):
        return body
    body = {k: v for k, v in body.items() if k != "id"}
    if isinstance(body.get("params"), dict):
        body["params"] = {k: v for k, v in body["params"].items() if k != "_meta"}
    return body


MAX_BODY = 16 * 2**20  # bytes; larger request bodies are rejected with 413


def _read_chunked(rfile) -> bytes:
    """Raises ValueError on a malformed chunk size or a body over MAX_BODY."""
    out = b""
    while size := int(rfile.readline(64).split(b";")[0].strip() or b"0", 16):
        if size < 0 or len(out) + size > MAX_BODY:
            raise ValueError("request body too large")
        out += rfile.read(size)
        rfile.readline()
    while rfile.readline().strip():  # trailers
        pass
    return out


def _serve(sim: Sim, handle, model_delay: float = 0.0) -> ThreadingHTTPServer:
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"  # keep-alive, like real APIs; SDKs reuse connections

        def setup(self):
            super().setup()
            # A connection belongs to the incarnation alive when it was accepted. One accepted
            # between a kill and the restart came from the killed process: mark it stale.
            self.gen = -1 if sim.killed else sim.gen

        def do_GET(self):
            self._dispatch()

        def do_POST(self):
            self._dispatch()

        def do_DELETE(self):
            self._dispatch()

        def _reject(self, status: int, reason: str):
            """A request the tester cannot even read: answer, log it, and close the connection."""
            if not sim._stale(self.gen):
                sim.log("bad_request", method=self.command, path=self.path, reason=reason)
            self.close_connection = True
            data = json.dumps({"error": reason}).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def _dispatch(self):
            arrival = sim.arrive()  # before the body: a request sent before a Ctrl-C is numbered before it
            try:
                if "chunked" in self.headers.get("Transfer-Encoding", "").lower():
                    raw = _read_chunked(self.rfile)
                else:
                    length = int(self.headers.get("Content-Length") or 0)
                    if not 0 <= length <= MAX_BODY:
                        raise ValueError(f"Content-Length {length} is negative or over {MAX_BODY}")
                    raw = self.rfile.read(length)
            except ValueError as e:  # also int() of a garbage length
                return self._reject(413 if "large" in str(e) or "over" in str(e) else 400, str(e))
            try:
                body = json.loads(raw) if raw else None
            except (ValueError, RecursionError):  # RecursionError: absurdly deep nesting
                body = raw.decode(errors="replace")
            if (self.path.split("?")[0].rstrip("/") == SAVE_PATH
                    and not (isinstance(body, dict) and body.get("phase") == "begin")):
                # Not through the gate: an end must reach a gate its own begin holds.
                if isinstance(body, dict) and body.get("phase") == "end":
                    return self._reply(sim.save_end(self.gen, str(body.get("point"))))
                return self._reject(400, 'expected {"point": str, "phase": "begin"|"end"}')
            if model_delay and any(fmt.matches(self.command, self.path.split("?")[0].rstrip("/")) for fmt in FORMATS):
                sim.wait(model_delay)  # here, where it blocks no other request, such as a save
            order_key = f"{self.command} {self.path} {json.dumps(_stable(body), sort_keys=True)}"
            out = sim.handle(self.gen, order_key, lambda: handle(self.command, self.path, self.headers, body), arrival)
            if self.path.startswith(shell.PATH):  # held here, where it blocks no other request
                time.sleep(max(0.0, sim.hold_until - time.monotonic()))
            self._reply(out)

        def _reply(self, out):
            if out is None:  # lost response or killed harness: close without replying
                self.close_connection = True
                return
            status, payload, *extra = out  # optional third item: extra response headers
            self.send_response(status)
            for name, value in (extra[0] if extra else {}).items():
                self.send_header(name, value)
            if isinstance(payload, Stream):
                self._stream(payload)
                return
            data = b"" if payload is None else json.dumps(payload).encode()
            if payload is not None:
                self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def _stream(self, stream: Stream):
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Transfer-Encoding", "chunked")
            self.end_headers()
            for chunk in stream.chunks:
                self.wfile.write(b"%x\r\n%s\r\n" % (len(chunk), chunk))
                self.wfile.flush()
            if stream.cut:  # no terminating chunk: the client sees an incomplete response
                self.close_connection = True
                return
            self.wfile.write(b"0\r\n\r\n")

        def log_message(self, *args):
            pass

    class Server(ThreadingHTTPServer):
        daemon_threads = True

        def handle_error(self, request, client_address):
            pass  # killed harnesses reset their idle keep-alive sockets; that is expected

    server = Server(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True).start()
    return server


SAVE_PATH = "/ht/save"
APPROVAL_PATH = "/ht/approve"
SHIM_DIR = os.path.join(os.path.dirname(__file__), "shim")  # harness_tester_shim, for Python harnesses


def _save_begin(sim: Sim, body):
    """Start of a save point (docs/reference/rules.md#save-points). Ordered like any request; may crash.
    On success the gate stays held until the matching end."""
    point = body.get("point") if isinstance(body, dict) else None
    if not isinstance(point, str) or body.get("phase") != "begin":
        sim.log("bad_request", method="POST", path=SAVE_PATH, reason='expected {"point": str, "phase": "begin"|"end"}')
        return 400, {"error": 'expected {"point": str, "phase": "begin"|"end"}'}
    sim.log("save", point=point)
    if sim.fault(f"save:{point}", ["crash_before"]):
        sim.crash()
        return None
    # After a Ctrl-C nothing is held: a begin whose waiting thread the Ctrl-C interrupted would
    # never send its end, and the run ends anyway.
    sim.holding = sim.cancelled_at is None
    return 200, {}


def _shell_started(sim: Sim, scenario, tool: str):
    """A shell command says it is running (docs/reference/rules.md#shell). The tester may press Ctrl-C
    now. The command then gets its answer only at `hold_until` (see _dispatch), so the harness has
    time to stop it: if the command still goes on, its real call arrives after the Ctrl-C."""
    if tool not in scenario.tools:
        sim.log("not_found", method="GET", path=shell.PATH + tool)
        return 404, {"error": "not found"}
    sim.log("shell", tool=tool)
    if sim.fault(f"shell:{tool}", ["cancel"]):
        # Set first: the harness may exit before `cancel` returns.
        sim.hold_until = time.monotonic() + CANCEL_SETTLE + SHELL_HOLD
        sim.cancel()
    return 204, None


def _offered(body) -> list:
    """Tool names the request offers (Chat `function.name` or a top-level `name`)."""
    tools = body.get("tools") if isinstance(body, dict) else None
    offered = []
    for t in tools if isinstance(tools, list) else []:
        if isinstance(t, dict) and t.get("type") == "namespace" and isinstance(t.get("tools"), list):
            # Responses `namespace` tool (how Codex offers MCP tools): listed as `<namespace>__<tool>`
            offered += [f"{t.get('name')}__{x.get('name')}" for x in t["tools"] if isinstance(x, dict)]
            continue
        fn = t.get("function") if isinstance(t, dict) else None
        offered.append(t.get("name") or (fn.get("name") if isinstance(fn, dict) else None) if isinstance(t, dict) else None)
    return offered


def _go_panic(output: bytes) -> bool:
    start = re.search(rb"^(panic|fatal error): ", output, re.M)
    return bool(start and re.compile(rb"^goroutine \d+ ", re.M).search(output, start.end()))


def _tool_name(scripted: str, body) -> str:
    """The name to call a scenario tool by: as scripted, unless the request offers it only as
    `mcp__<server>__<tool>` (how Claude Code names MCP tools), which a real model would then use."""
    offered = _offered(body)
    if scripted in offered:
        return scripted
    namespaced = [n for n in offered if isinstance(n, str) and n.startswith("mcp__") and n.endswith(f"__{scripted}")]
    return namespaced[0] if len(namespaced) == 1 else scripted


def _in_namespace(name: str, body) -> dict:
    """A tool inside a Responses `namespace` tool is called by its own name plus `namespace`, as
    the real API does: `mcp__pay__refund` -> {"name": "refund", "namespace": "mcp__pay"}."""
    tools = body.get("tools") if isinstance(body, dict) else None
    for t in tools if isinstance(tools, list) else []:
        ns = t.get("name") if isinstance(t, dict) and t.get("type") == "namespace" else None
        if isinstance(ns, str) and name.startswith(f"{ns}__"):
            return {"name": name.removeprefix(f"{ns}__"), "namespace": ns}
    return {"name": name}


def _one_at_a_time(body) -> bool:
    """The request allows at most one tool call per reply (OpenAI and Anthropic spell it differently)."""
    choice = body.get("tool_choice")
    return body.get("parallel_tool_calls") is False \
        or isinstance(choice, dict) and choice.get("disable_parallel_tool_use") is True


def _wants_json(body) -> bool:
    """The request asks for structured output: Chat `response_format`, Responses `text.format`,
    Anthropic `output_config.format` or `output_format`."""
    nested = [body.get(k) for k in ("text", "output_config")]
    formats = [body.get("response_format"), body.get("output_format"),
               *(n.get("format") for n in nested if isinstance(n, dict))]
    return any(isinstance(f, dict) and f.get("type") in ("json_schema", "json_object") for f in formats)


def _is_json(content) -> bool:
    try:
        return isinstance(json.loads(content), dict)
    except (TypeError, ValueError):
        return False


def _rate_limited(sim: Sim, fmt):
    """429. The -ms header is what the OpenAI and Anthropic SDKs read first."""
    return 429, fmt.error(429, "injected rate limit"), {"Retry-After": "1", "retry-after-ms": str(int(RETRY_AFTER * 1000))}


def _model(sim: Sim, scenario: ModuleType, fmt, body):
    """Fake model endpoint in wire format `fmt`, driven by the scenario's script."""
    try:
        messages, stream = fmt.parse(body)
    except (ValueError, TypeError, AttributeError, KeyError, RecursionError) as e:  # the harness sent an invalid request
        reason = str(e) if isinstance(e, ValueError) else f"malformed request ({type(e).__name__}: {e})"
        sim.log("model_rejected", api=fmt.NAME, reason=reason)
        return 400, fmt.error(400, reason)
    except NotImplementedError as e:  # valid request the fake cannot serve: the tester's gap, not the harness's
        sim.log("unsupported", what=f"{fmt.NAME}: {e}")
        return 400, fmt.error(400, f"harness-tester does not support this yet: {e}")
    if stream and not hasattr(fmt, "render_stream"):
        sim.log("unsupported", what=f"{fmt.NAME} streaming")
        return 400, fmt.error(400, f"harness-tester: {fmt.NAME} streaming is not supported yet")
    sim.log("model_call", api=fmt.NAME, stream=stream, n_messages=len(messages))
    # A real API says no again to a request sent before the wait is up. Only requests that arrived
    # after the 429 count (a sibling already waiting in the tester's queue did not ignore it), the
    # window is not extended, and EARLY_SLACK spares a client whose timer fires a little early.
    # The arrival time is taken before the tester's own waits.
    if (getattr(sim._local, "ticket", 0) > sim.limited_after
            and getattr(sim._local, "arrived", 0.0) < sim.limited_until - EARLY_SLACK):
        sim.log("early_retry", api=fmt.NAME)
        return _rate_limited(sim, fmt)
    sh = shell.find(body) if scenario.shell else None
    if scenario.shell:
        messages = shell.decode(messages, scenario.tools)
        sim.shell_offered |= sh is not None
        if not sh:
            sim.log("no_shell_tool", offered=_offered(body))
    for call_id in wrong_results(messages):  # once each: every model call resends the history
        if call_id not in sim.wrong:
            sim.wrong.add(call_id)
            sim.log("wrong_result", call_id=call_id)
    choice = body.get("tool_choice")
    offered = [] if "none" in (choice, choice.get("type") if isinstance(choice, dict) else None) else _offered(body)
    if not offered:
        sim.log("no_tools_offered")
    reply = scenario.script(messages, sim.issued, list(scenario.tools) if sh and offered else offered)
    if not offered and _wants_json(body):  # a title, or a last step that puts the answer in a form
        last = scenario.steps[-1].get("content")
        reply = {"content": last if _is_json(last) else "{}"}
    calls = reply.get("tool_calls", [])
    if _one_at_a_time(body):  # the script asks for the others on the next turn
        calls = calls[:1]
    if not sh and calls and _tool_name(calls[0]["name"], body) not in offered:
        sim.log("tool_not_offered", tool=calls[0]["name"], offered=offered)
    if not calls and _wants_json(body) and not _is_json(reply.get("content")):
        sim.log("unsupported", what=f"{fmt.NAME}: a JSON reply format, but the scenario's last `content` is not JSON")
        return 400, fmt.error(400, "harness-tester: the scenario's `content` is not JSON, so it cannot answer this request")

    def required(call) -> list:
        if sh:
            return [sh[1]]
        return [f for f in scenario.tools.get(call["name"], {}).get("input_schema", {}).get("required", [])
                if f in call["arguments"]]
    # New options go last, so recorded tapes keep their meaning.
    options = (["error", "lost_reply", "crash"] + (["malformed_args"] if calls else []) + (["stream_cut"] if stream else [])
               + (["unknown_tool"] if calls else []) + (["missing_args"] if any(map(required, calls)) else [])
               + (["empty_reply"] if calls or reply.get("content") else []) + ["cancel"]
               # Some OpenAI-compatible providers hand out a call id twice; the official APIs don't.
               + (["reuse_id"] if fmt.NAME == "openai_chat" and calls and (len(calls) > 1 or sim.call_seq) else [])
               + ["rate_limited"])
    fault = sim.fault("model", options)
    if fault == "cancel":  # Ctrl-C while the reply is on its way; the reply still arrives
        sim.cancel()
        fault = None
    if fault == "error":
        return 500, fmt.error(500, "injected server error")
    if fault == "rate_limited":
        sim.limited_until, sim.limited_after = time.monotonic() + RETRY_AFTER, sim._arrivals
        return _rate_limited(sim, fmt)
    if fault == "crash":
        sim.crash()
        return None
    if fault == "empty_reply":  # no text and no tool call, as models sometimes answer
        calls, reply = [], {"content": ""}
    tool_calls = []
    for i, call in enumerate(calls):
        # ids are spent even if the reply is lost, as with a real provider. reuse_id: the last call
        # gets the id handed out just before it (a sibling's, or one from an earlier reply).
        sim.call_seq += not (fault == "reuse_id" and i == len(calls) - 1)
        args = sh[2](shell.command(scenario.tools[call["name"]], call["arguments"])) if sh else dict(call["arguments"])
        if fault == "missing_args" and required(call):  # valid JSON, but a required field is gone
            del args[required(call)[0]]
        args = json.dumps(args)
        if fault == "malformed_args":
            args = args[: len(args) // 2]
        name = sh[0] if sh else _tool_name(call["name"], body)
        if fault == "unknown_tool":  # a tool the harness never offered, named the way it names tools
            name += "_v2"
            while name in _offered(body):
                name += "_v2"
        tool_calls.append({"id": f"call_{sim.call_seq}", **_in_namespace(name, body), "arguments": args})
        if fault not in MISTAKES and f"call_{sim.call_seq}" not in sim.issued:  # a reused id keeps its first call
            sim.issued[f"call_{sim.call_seq}"] = call
    if fault == "lost_reply":
        return None
    content = reply.get("content")
    sim.log("model_reply", content=content, tool_calls=[{"id": c["id"], "name": c["name"]} for c in tool_calls])
    model = body.get("model") or "sim"
    if not stream:
        return 200, fmt.render(content, tool_calls, model)
    chunks = fmt.render_stream(content, tool_calls, model, body)
    if fault == "stream_cut":
        return 200, Stream(chunks[: max(1, len(chunks) // 2)], cut=True)
    return 200, Stream(chunks)


@dataclass
class Result:
    tape: list[int]
    events: list[dict]
    violations: list[dict]
    stderr: str = ""
    overlap: bool = False
    order: list[int] = field(default_factory=list)
    parallel: bool = False  # started with the wide arrival window; replay must do the same
    offered: list[str] = field(default_factory=list)  # faults the run could have injected


ABORT = threading.Event()  # set to call off every run in this process


class Stopped(Exception):
    """The run was called off: its result is not needed any more."""


def run(scenario: ModuleType, cmd: list[str], choices: Choices, parallel: bool = False,
        stop: threading.Event | None = None) -> Result:
    """Run the harness once under `choices` and check the scenario's contracts.
    `stop`: when set, kill the harness, clean up and raise Stopped.
    `parallel`: the harness is known to send concurrent requests; use the wide arrival window."""
    sim = Sim(choices, scenario.MAX_FAULTS, parallel)
    world = scenario.World(sim)

    def called_off() -> bool:
        return ABORT.is_set() or bool(stop and stop.is_set())

    def handle(method, path, headers, body):
        path = path.split("?")[0].rstrip("/") or "/"
        if any(t.get("http") == path for t in scenario.tools.values()):  # a scenario's own paths win
            return world.handle(method, path, headers, body)
        if path == SAVE_PATH and method == "POST":
            return _save_begin(sim, body)
        if path == APPROVAL_PATH and method == "POST":
            return world.approve(body)
        for fmt in FORMATS:
            if fmt.matches(method, path):
                return _model(sim, scenario, fmt, body)
        if path.startswith(shell.PATH) and scenario.shell:
            return _shell_started(sim, scenario, path.removeprefix(shell.PATH))
        if path == "/mcp":
            return mcp.handle(sim, scenario, world, method, headers, body)
        return world.handle(method, path, headers, body)

    server = _serve(sim, handle, getattr(scenario, "model_delay", 0.0))
    base = f"http://127.0.0.1:{server.server_address[1]}"
    workdir = sim.workdir = tempfile.mkdtemp(prefix="harness-tester-")
    env = {**os.environ, "OPENAI_BASE_URL": base + "/v1", "OPENAI_API_KEY": "sim",
           "ANTHROPIC_BASE_URL": base, "ANTHROPIC_API_KEY": "sim",
           "HT_TOOLS_URL": base, "HT_MCP_URL": base + "/mcp", "HT_SAVE_URL": base + SAVE_PATH,
           "HT_APPROVAL_URL": base + APPROVAL_PATH,
           "HT_WORKDIR": workdir, "HT_TASK": scenario.TASK, "HT_SHELL": "1" if scenario.shell else "",
           "PYTHONPATH": os.pathsep.join(filter(None, [SHIM_DIR, os.environ.get("PYTHONPATH")]))}
    # The fake services are on this machine: a company proxy must not get their requests.
    direct = [v for v in (os.environ.get("NO_PROXY"), os.environ.get("no_proxy")) if v]
    env["NO_PROXY"] = env["no_proxy"] = "*" if "*" in direct else ",".join([*direct, "127.0.0.1"])
    stderr = b""
    try:
        # Every kill spends one fault, so MAX_FAULTS + 1 incarnations always suffice.
        for n in range(scenario.MAX_FAULTS + 1):
            if called_off():
                raise Stopped
            # The output goes to a file, not a pipe: children the harness leaves behind keep a pipe
            # open, and waiting for its EOF would hang the run.
            with tempfile.TemporaryFile() as err:
                with sim.lock:
                    sim.gen, sim.killed = n, False
                    sim.log("start", n=n)
                    # New session = own process group, so a kill also reaches wrapped commands.
                    sim.proc = subprocess.Popen(cmd, env=env, stdin=subprocess.DEVNULL, stdout=err,
                                                stderr=err, start_new_session=True)
                hung, started, delay0 = False, time.monotonic(), sim.delay
                while True:
                    try:
                        sim.proc.wait(timeout=0.05)
                        break
                    except subprocess.TimeoutExpired:
                        if called_off():
                            raise Stopped from None
                        now = time.monotonic()
                        if (now > sim.cancelled_at + CANCEL_GRACE if sim.cancelled_at is not None
                                # Time the tester held the harness doesn't count, up to HELD_LIMIT: a harness
                                # that loops on requests forever must still end.
                                else now > started + INCARNATION_TIMEOUT + min(sim.delay - delay0, HELD_LIMIT)):
                            hung = True
                            break
                # A shell command may outlive the harness after a Ctrl-C. Wait for its call before the kill
                # below, which would hide a command that ignores the Ctrl-C.
                while (sim.hold_until and time.monotonic() < sim.hold_until + SHELL_LINGER
                       and not any(e["kind"] == "effect" and e.get("late") for e in list(sim.events))):
                    time.sleep(0.02)
                # Always: children it left running must not outlive their incarnation.
                _kill_all(sim.proc, workdir)
                sim.proc.wait()
                err.seek(max(0, err.seek(0, os.SEEK_END) - 2**20))  # a Go panic is followed by a long trace
                tail = err.read()
                stderr = (stderr + tail)[-8000:]
            if hung:
                sim.log("timeout")
                break
            if not sim.killed or sim.cancelled_at is not None:  # no restart after a Ctrl-C
                panic = sim.proc.returncode == 2 and _go_panic(tail)
                sim.log("exit", code=sim.proc.returncode, **({"panic": True} if panic else {}))
                break
    finally:
        with sim.lock:
            sim.closed = True
            if sim.proc:
                _kill_all(sim.proc, workdir)
        server.shutdown()
        server.server_close()
        shutil.rmtree(workdir, ignore_errors=True)
    tester = [{"contract": "tester_unsupported", "detail": f"harness used {e['what']}, which the tester "
                    "does not support yet"} for e in sim.events if e["kind"] == "unsupported"]
    tester += [{"contract": "tester_error", "detail": f"internal error in harness-tester ({e['what']}); "
                    "please report it"} for e in sim.events if e["kind"] == "tester_error"]
    if not sim.shell_offered and any(e["kind"] == "no_shell_tool" for e in sim.events):
        tester.append({"contract": "tester_unsupported", "detail": "the scenario needs a shell tool, but no model "
                       'request offered one the tester knows (https://mrkuros.github.io/harness-tester/docs/reference/rules/#shell)'})
    # When the tester could not serve the harness, the harness's own verdict means nothing.
    violations = tester or [v for check in scenario.CONTRACTS for v in check(sim.events)]
    return Result(choices.tape, sim.events, violations,
                  _private(stderr.decode(errors="replace"))[-4000:], sim.overlap, choices.order, parallel, sorted(sim.offered))


def trim(tape: list[int]) -> list[int]:
    """Drop trailing zeros: replay treats missing entries as 0 anyway."""
    tape = list(tape)
    while tape and tape[-1] == 0:
        tape.pop()
    return tape


def _size(r: Result) -> tuple:
    t, o = trim(r.tape), trim(r.order)
    return (sum(map(bool, t + o)), len(t) + len(o), t, o)


def _failure(v: dict) -> tuple:
    """Identity of a failure for shrinking: contract + detail with numbers blanked,
    so "happened 3 times" may shrink to "happened 2 times"."""
    return (v["contract"], re.sub(r"\d+", "#", v["detail"]))


def _smaller(seq: list[int]) -> list[list[int]]:
    seq = trim(seq)
    return [seq[:i] + [0] + seq[i + 1:] for i, v in enumerate(seq) if v] + [seq[:i] + seq[i + 1:] for i in range(len(seq))]


def _ahead(fn: Callable, items: Iterable, jobs: int) -> Iterator:
    """fn(item, stop) for each item, in order, with up to `jobs` running at once. When the caller
    stops early (or on Ctrl-C) the runs already started are told to stop, and are gone before
    anything else runs."""
    stop = threading.Event()
    if jobs <= 1:
        yield from (fn(item, stop) for item in items)
        return
    items = iter(items)
    with ThreadPoolExecutor(jobs) as pool:
        waiting = deque(pool.submit(fn, item, stop) for item in itertools.islice(items, jobs))
        try:
            while waiting:
                yield waiting.popleft().result()
                waiting.extend(pool.submit(fn, item, stop) for item in itertools.islice(items, 1))
        finally:
            stop.set()
            for f in waiting:
                f.cancel()


def shrink(scenario: ModuleType, cmd: list[str], failing: Result, budget: int = 200,
           contract: str | None = None, jobs: int = 1) -> Result:
    """Greedy shrink: zero out or delete single decisions (faults and orders) while the same
    failure still happens. `contract` picks which violation to keep (default: the first).
    `jobs`: candidates tried at once; the first that works, in order, is taken either way."""
    target = _failure(next(v for v in failing.violations if contract in (None, v["contract"])))
    best = failing
    improved = True
    while improved and budget > 0:
        improved = False
        candidates = [(t, trim(best.order)) for t in _smaller(best.tape)]
        candidates += [(trim(best.tape), o) for o in _smaller(best.order)]
        with closing(_ahead(lambda c, stop: run(scenario, cmd, Choices(tape=c[0], order=c[1]), failing.parallel, stop),
                            candidates[:budget], jobs)) as results:
            for r in results:
                budget -= 1
                if target in map(_failure, r.violations) and _size(r) < _size(best):
                    best, improved = r, True
                    break
    return best


def signature(r: Result) -> tuple:
    """What must match when a tape is replayed: decisions, full history, failures.
    Idempotency keys are renamed by first appearance, so a harness that makes up
    random keys still replays identically as long as it reuses them the same way."""
    names: dict = {}

    def norm(e: dict) -> dict:
        return {k: names.setdefault(v, f"key{len(names) + 1}") if k == "key" and v is not None else v
                for k, v in e.items()}

    return trim(r.tape), trim(r.order), [norm(e) for e in r.events], sorted(map(_failure, r.violations))


def replay(scenario: ModuleType, cmd: list[str], r: Result) -> Result:
    """Run `r`'s decisions again under the same conditions."""
    return run(scenario, cmd, Choices(tape=trim(r.tape), order=trim(r.order)), r.parallel)


@dataclass
class Finding:
    first: Result
    shrunk: Result
    deterministic: bool     # the replay matched exactly: decisions, history, failures
    reproduced: bool = True  # the replay at least failed the same way (same contract and detail)


@dataclass
class Survey:
    """Seeded runs; one shrunk finding per violated contract."""
    runs: int
    contracts: list[str]
    coverage: Counter = field(default_factory=Counter)
    findings: dict[str, Finding] = field(default_factory=dict)
    overlap: bool = False
    clean: int = 0  # runs with no fault injected (what completes_without_faults needs)
    only_mistakes: Counter = field(default_factory=Counter)  # mistake kind -> runs where mistakes were the only faults
    only_kills: Counter = field(default_factory=Counter)  # "point:kill" -> runs where kills were the only faults
    offered: set = field(default_factory=set)  # every fault some run could have injected
    clean_run: Result | None = None  # the first run, with no fault injected
    alone: Counter = field(default_factory=Counter)  # "point:fault" -> runs where it was the only fault


def survey(scenario: ModuleType, cmd: list[str], runs: int = 100, seed: int = 0, p: float = 0.3,
           budget: int = 200, stop: bool = False, jobs: int = 1) -> Survey:
    """Run seeds and shrink the first failure of each contract. `stop`: stop at the first failure.
    `jobs`: runs at once. Results count in seed order, so the outcome is the same as one by one.
    Once a run shows concurrent requests, all later runs (and shrinking) use the wide window."""
    out = Survey(runs=0, contracts=[c.__name__ for c in scenario.CONTRACTS])
    first: dict[str, Result] = {}
    # Before the seeds: one run that injects nothing (completes_without_faults is always checked,
    # even for a harness with so many save points that no seeded run is fault-free), then one run
    # per fault that run could have injected, forced at its first chance and alone. So every kind
    # of fault the harness can reach is tried at least once, however the seeds fall.
    clean = run(scenario, cmd, Choices(tape=[]), out.overlap)
    out.clean_run = clean
    plan = [{"tape": [], "force": kind} for kind in clean.offered]
    # A second, different answer: the desk said yes, the harness was killed right after the effect,
    # and the desk says no when asked again. A harness should keep the first answer, not ask twice.
    # Limit: pairs a tool's kill with a "no" for the same tool; a scenario with two approved calls of
    # one tool could spend the "no" on the other call. Force by call id if such a scenario is added.
    plan += [{"tape": [], "force": [kind, f"approval:{kind.split(':')[1]}:deny"]} for kind in clean.offered
             if kind.startswith("tool:") and kind.endswith(":crash_after_effect")
             and f"approval:{kind.split(':')[1]}:deny" in clean.offered]
    # The effect happened, its reply is lost, and the tries after it fail too. A harness that now tells the
    # model "error" is asked again, with a new call id: a key made from that id does the work twice.
    # Limit: a harness with more tries than MAX_FAULTS gets through.
    plan += [{"tape": [], "force": [kind] + [kind.replace("lost_ack", "fail_before_effect")] * (scenario.MAX_FAULTS - 1)}
             for kind in clean.offered if kind.startswith("tool:") and kind.endswith(":lost_ack") and scenario.MAX_FAULTS > 1]
    # The model's reply is lost on every try. Giving up is fine, crashing while giving up is not. Limits: as
    # above, and not for tools: a retry with the same key is answered, so only its first reply can be lost.
    if "model:lost_reply" in clean.offered and scenario.MAX_FAULTS > 1:
        plan.append({"tape": [], "force": ["model:lost_reply"] * scenario.MAX_FAULTS})
    plan += [{"seed": s, "p": p} for s in range(seed, seed + runs)]

    def one(kwargs: dict, stop: threading.Event | None = None) -> tuple[dict, Result]:
        return kwargs, run(scenario, cmd, Choices(**kwargs), out.overlap, stop)

    out.overlap = clean.overlap
    with closing(_ahead(one, plan, jobs)) as results:
        for kwargs, r in itertools.chain([({}, clean)], results):
            if kwargs and r.parallel != out.overlap:  # started before an earlier run showed concurrent requests
                r = one(kwargs)[1]
            out.runs += 1
            out.overlap |= r.overlap
            faults = [f"{e['point']}:{e['fault']}" for e in r.events if e["kind"] == "fault"]
            out.coverage.update(faults)
            out.clean += not faults
            if faults and all(f.split(":")[-1] in MISTAKES for f in faults):
                out.only_mistakes.update({f.split(":")[-1] for f in faults})
            if faults and all(f.split(":")[-1] in KILLS for f in faults):
                out.only_kills.update(set(faults))
            out.offered.update(r.offered)
            if len(faults) == 1:
                out.alone[faults[0]] += 1
            for v in r.violations:
                first.setdefault(v["contract"], r)
            if stop and first:
                first = dict([next(iter(first.items()))])
                break
    for name, r in first.items():
        shrunk = shrink(scenario, cmd, r, budget, contract=name, jobs=jobs)
        again = replay(scenario, cmd, shrunk)
        target = _failure(next(v for v in shrunk.violations if v["contract"] == name))
        out.findings[name] = Finding(r, shrunk, signature(again) == signature(shrunk),
                                     target in map(_failure, again.violations))
    return out


@dataclass
class Report:
    runs: int
    coverage: Counter = field(default_factory=Counter)
    failure: Result | None = None
    shrunk: Result | None = None
    deterministic: bool | None = None
    overlap: bool = False
    reproduced: bool | None = None
    clean: Result | None = None  # the run with no fault injected
    # A failure seen while runs shared the machine that did not come back in a replay on its own.
    # All runs were then redone one by one, and the fields above are about those.
    unconfirmed: Result | None = None


def explore(scenario: ModuleType, cmd: list[str], runs: int = 100, seed: int = 0, p: float = 0.3,
            jobs: int = 1) -> Report:
    """Run seeds until a contract fails; shrink that failure and check it replays identically.
    `jobs`: runs at once. A failure that does not come back on its own may come from the runs getting
    in each other's way (a fixed port or file, a busy machine), so then all of it is redone one by one."""
    s = survey(scenario, cmd, runs, seed, p, stop=True, jobs=jobs)
    unconfirmed = next((f.first for f in s.findings.values() if jobs > 1 and not f.reproduced), None)
    if unconfirmed:
        s = survey(scenario, cmd, runs, seed, p, stop=True)
    f = next(iter(s.findings.values()), None)
    return Report(s.runs, s.coverage, f and f.first, f and f.shrunk, f and f.deterministic, s.overlap,
                  f and f.reproduced, s.clean_run, unconfirmed)


REPRO_VERSION = 2  # 2: delivery order has its own decision stream (`order`)


def repro(scenario: ModuleType, cmd: list[str], r: Result) -> dict:
    """A replayable record of a run (`harness-tester replay`), run from the same directory."""
    return {"version": REPRO_VERSION, "scenario": scenario.spec, "harness": _private(cmd), "window": ARRIVAL_WINDOW,
            "parallel": r.parallel,
            "tape": trim(r.tape), "order": trim(r.order), "violations": r.violations,
            "events": _private(r.events),
            "stderr": _private(r.stderr)}


def _private(value, home: str = "~"):
    """Repros get shared: the user's home and working folder become `~` and `.`. Whole folder
    names only, the longer path first (the working folder is usually inside home)."""
    if isinstance(value, list):
        return [_private(v, home) for v in value]
    if isinstance(value, dict):
        return {k: _private(v, home) for k, v in value.items()}
    if not isinstance(value, str):
        return value
    for path, short in sorted(((os.getcwd(), "."), (os.path.expanduser("~"), home)), key=lambda p: -len(p[0])):
        if path.rstrip("/"):  # never "/"
            value = re.sub(re.escape(path.rstrip("/")) + r"(?![\w-]|\.\w)", short, value)
    return value
