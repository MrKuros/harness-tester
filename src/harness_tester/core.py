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

import json
import os
import random
import shutil
import signal
import subprocess
import tempfile
import threading
import time
from collections import Counter
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import ModuleType

INCARNATION_TIMEOUT = 30.0  # seconds one harness process may run before it counts as hung
ARRIVAL_WINDOW = 0.002  # seconds each request waits, so overlapping requests are detected


class Choices:
    """Seeded exploration, or exact replay of a tape (missing entries mean 0)."""

    def __init__(self, seed: int | None = None, tape: list[int] | None = None, p: float = 0.3):
        self._rng = random.Random(seed)
        self._replay = None if tape is None else list(tape)
        self.p = p
        self.tape: list[int] = []

    def choose(self, n: int) -> int:
        if self._replay is not None:
            i = len(self.tape)
            v = min(self._replay[i], n - 1) if i < len(self._replay) else 0
        elif n > 1 and self._rng.random() < self.p:
            v = self._rng.randrange(1, n)
        else:
            v = 0
        self.tape.append(v)
        return v


class Sim:
    """Shared state of one run: decisions, fault budget, history, harness process."""

    def __init__(self, choices: Choices, max_faults: int):
        self.choices = choices
        self.max_faults = max_faults
        self.faults = 0
        self.events: list[dict] = []
        self.proc: subprocess.Popen | None = None
        self.gen = 0          # incarnation number; requests from older ones are dropped
        self.killed = False   # current incarnation was killed by the tester
        self.closed = False   # run is over; late requests are dropped
        self.call_seq = 0
        self.inflight = 0
        self.overlap = False  # the harness had two requests open at once
        self.lock = threading.RLock()
        self._inflight_lock = threading.Lock()

    def log(self, kind: str, **data) -> None:
        with self.lock:
            self.events.append({"kind": kind, **data})

    def fault(self, point: str, options: list[str]) -> str | None:
        """Pick one of `options` or None (no fault). Free once the budget is spent."""
        with self.lock:
            if self.faults >= self.max_faults:
                return None
            v = self.choices.choose(len(options) + 1)
            if not v:
                return None
            self.faults += 1
            self.log("fault", point=point, fault=options[v - 1])
            return options[v - 1]

    def crash(self) -> None:
        """SIGKILL the harness and everything it started. Callers then drop the connection."""
        with self.lock:
            self.killed = True
            self.log("crash")
            _kill_group(self.proc)

    def handle(self, gen: int, route):
        """Run `route()` for a request from incarnation `gen`, serialized; drop stale requests."""
        with self._inflight_lock:
            self.inflight += 1
            self.overlap |= self.inflight > 1
        try:
            # ponytail: a short arrival window so concurrent requests are seen as concurrent.
            # Upgrade path for parallel harnesses: batch arrivals and order them canonically.
            time.sleep(ARRIVAL_WINDOW)
            with self.lock:
                if gen != self.gen or self.killed or self.closed:
                    return None
                return route()
        finally:
            with self._inflight_lock:
                self.inflight -= 1


def _kill_group(proc: subprocess.Popen) -> None:
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass


def _read_chunked(rfile) -> bytes:
    out = b""
    while size := int(rfile.readline().split(b";")[0].strip() or b"0", 16):
        out += rfile.read(size)
        rfile.readline()
    while rfile.readline().strip():  # trailers
        pass
    return out


def _serve(sim: Sim, handle) -> ThreadingHTTPServer:
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"  # keep-alive, like real APIs; SDKs reuse connections

        def setup(self):
            super().setup()
            # ponytail: a connection belongs to the incarnation alive when it was opened.
            # Exact attribution would map the peer port to a PID.
            self.gen = sim.gen

        def do_GET(self):
            self._dispatch()

        def do_POST(self):
            self._dispatch()

        def _dispatch(self):
            if "chunked" in self.headers.get("Transfer-Encoding", "").lower():
                raw = _read_chunked(self.rfile)
            else:
                raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
            try:
                body = json.loads(raw) if raw else None
            except ValueError:
                body = raw.decode(errors="replace")
            out = sim.handle(self.gen, lambda: handle(self.command, self.path, self.headers, body))
            if out is None:  # lost response or killed harness: close without replying
                self.close_connection = True
                return
            status, payload = out
            data = json.dumps(payload).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *args):
            pass

    class Server(ThreadingHTTPServer):
        daemon_threads = True

        def handle_error(self, request, client_address):
            pass  # killed harnesses reset their idle keep-alive sockets; that is expected

    server = Server(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True).start()
    return server


def _model(sim: Sim, scenario: ModuleType, body):
    """Fake OpenAI Chat Completions endpoint driven by the scenario's script."""
    messages = body.get("messages") if isinstance(body, dict) else None
    if not isinstance(messages, list):
        return 400, {"error": {"message": "messages must be a list", "type": "invalid_request_error"}}
    if body.get("stream"):
        sim.log("unsupported", what="stream=true")
        return 400, {"error": {"message": "harness-tester: streaming is not supported yet",
                               "type": "invalid_request_error"}}
    sim.log("model_call", n_messages=len(messages))
    reply = scenario.script(messages)
    calls = reply.get("tool_calls", [])
    fault = sim.fault("model", ["error", "lost_reply", "crash"] + (["malformed_args"] if calls else []))
    if fault == "error":
        return 500, {"error": {"message": "injected server error", "type": "server_error"}}
    if fault == "crash":
        sim.crash()
        return None
    tool_calls = []
    for call in calls:
        sim.call_seq += 1  # ids are spent even if the reply is lost, as with a real provider
        args = json.dumps(call["arguments"])
        if fault == "malformed_args":
            args = args[: len(args) // 2]
        tool_calls.append({"id": f"call_{sim.call_seq}", "type": "function",
                           "function": {"name": call["name"], "arguments": args}})
    if fault == "lost_reply":
        return None
    message = {"role": "assistant", "content": reply.get("content")}
    if tool_calls:
        message["tool_calls"] = tool_calls
    sim.log("model_reply", content=reply.get("content"),
            tool_calls=[{"id": c["id"], "name": c["function"]["name"]} for c in tool_calls])
    return 200, {
        "id": "chatcmpl-sim", "object": "chat.completion", "created": 0,
        "model": body.get("model") or "sim",
        "choices": [{"index": 0, "message": message, "logprobs": None,
                     "finish_reason": "tool_calls" if tool_calls else "stop"}],
        "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
    }


@dataclass
class Result:
    tape: list[int]
    events: list[dict]
    violations: list[dict]
    stderr: str = ""
    overlap: bool = False


def run(scenario: ModuleType, cmd: list[str], choices: Choices) -> Result:
    """Run the harness once under `choices` and check the scenario's contracts."""
    sim = Sim(choices, scenario.MAX_FAULTS)
    world = scenario.World(sim)

    def handle(method, path, headers, body):
        if method == "POST" and path.split("?")[0].rstrip("/").endswith("/chat/completions"):
            return _model(sim, scenario, body)
        return world.handle(method, path, headers, body)

    server = _serve(sim, handle)
    base = f"http://127.0.0.1:{server.server_address[1]}"
    workdir = tempfile.mkdtemp(prefix="harness-tester-")
    env = {**os.environ, "OPENAI_BASE_URL": base + "/v1", "OPENAI_API_KEY": "sim",
           "HT_TOOLS_URL": base, "HT_WORKDIR": workdir, "HT_TASK": scenario.TASK}
    stderr = b""
    try:
        # Every kill spends one fault, so MAX_FAULTS + 1 incarnations always suffice.
        for n in range(scenario.MAX_FAULTS + 1):
            with sim.lock:
                sim.gen, sim.killed = n, False
                sim.log("start", n=n)
                # New session = own process group, so a kill also reaches wrapped commands.
                sim.proc = subprocess.Popen(cmd, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                            stderr=subprocess.PIPE, start_new_session=True)
            try:
                _, err = sim.proc.communicate(timeout=INCARNATION_TIMEOUT)
            except subprocess.TimeoutExpired:
                _kill_group(sim.proc)
                _, err = sim.proc.communicate()
                stderr += err
                sim.log("timeout")
                break
            stderr += err
            if not sim.killed:
                sim.log("exit", code=sim.proc.returncode)
                break
    finally:
        with sim.lock:
            sim.closed = True
            if sim.proc and sim.proc.poll() is None:
                _kill_group(sim.proc)
        server.shutdown()
        server.server_close()
        shutil.rmtree(workdir, ignore_errors=True)
    violations = [v for check in scenario.CONTRACTS for v in check(sim.events)]
    violations += [{"contract": "tester_unsupported", "detail": f"harness used {e['what']}, which the tester "
                    "does not support yet"} for e in sim.events if e["kind"] == "unsupported"]
    return Result(choices.tape, sim.events, violations,
                  stderr.decode(errors="replace")[-4000:], sim.overlap)


def trim(tape: list[int]) -> list[int]:
    """Drop trailing zeros: replay treats missing entries as 0 anyway."""
    tape = list(tape)
    while tape and tape[-1] == 0:
        tape.pop()
    return tape


def _size(tape: list[int]) -> tuple:
    t = trim(tape)
    return (sum(1 for v in t if v), len(t), t)


def _failure(v: dict) -> tuple:
    return (v["contract"], v["detail"])


def shrink(scenario: ModuleType, cmd: list[str], failing: Result, budget: int = 200) -> Result:
    """Greedy shrink: zero out or delete single decisions while the same failure still happens."""
    target = _failure(failing.violations[0])
    best = failing
    improved = True
    while improved and budget > 0:
        improved = False
        tape = trim(best.tape)
        candidates = [tape[:i] + [0] + tape[i + 1:] for i, v in enumerate(tape) if v]
        candidates += [tape[:i] + tape[i + 1:] for i in range(len(tape))]
        for cand in candidates:
            if budget <= 0:
                break
            budget -= 1
            r = run(scenario, cmd, Choices(tape=cand))
            if target in map(_failure, r.violations) and _size(r.tape) < _size(best.tape):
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

    return trim(r.tape), [norm(e) for e in r.events], sorted(map(_failure, r.violations))


@dataclass
class Report:
    runs: int
    coverage: Counter = field(default_factory=Counter)
    failure: Result | None = None
    shrunk: Result | None = None
    deterministic: bool | None = None
    overlap: bool = False


def explore(scenario: ModuleType, cmd: list[str], runs: int = 100, seed: int = 0, p: float = 0.3) -> Report:
    """Run seeds until a contract fails; shrink the first failure and check it replays identically."""
    report = Report(runs=0)
    for s in range(seed, seed + runs):
        r = run(scenario, cmd, Choices(seed=s, p=p))
        report.runs += 1
        report.overlap |= r.overlap
        report.coverage.update(f"{e['point']}:{e['fault']}" for e in r.events if e["kind"] == "fault")
        if r.violations:
            report.failure = r
            report.shrunk = shrink(scenario, cmd, r)
            again = run(scenario, cmd, Choices(tape=trim(report.shrunk.tape)))
            report.deterministic = signature(again) == signature(report.shrunk) and not again.overlap
            break
    return report
