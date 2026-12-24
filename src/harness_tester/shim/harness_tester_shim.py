"""Save points for Python harnesses under harness-tester (https://mrkuros.github.io/harness-tester/docs/reference/rules/#save-points).

Stdlib only. The tester puts this file's directory on PYTHONPATH, so a harness can
`import harness_tester_shim` from any virtualenv. To run without the tester too, copy this file
next to the harness: with $HT_SAVE_URL unset everything here is a no-op.

    with save_point("session.add_items"):
        session.add_items(items)

    graph = builder.compile(checkpointer=wrap_checkpointer(SqliteSaver(conn)))  # LangGraph
    wrap_methods(session, {"add_items": "session.add_items"})                    # anything else

The tester may kill the process at `begin` (the save never happens) or at `end` (it happened,
nothing after it did), and orders concurrent saves, so a race between two saves becomes a
decision it explores and replays.
"""
import asyncio
import concurrent.futures
import contextlib
import contextvars
import functools
import inspect
import json
import os
import threading
import urllib.request

URL = os.environ.get("HT_SAVE_URL")
# The save this context is inside, as a one-item list that is cleared when the save ends: a task or
# thread started inside a save copies the context, and must not count as nested after it ended.
_inside = contextvars.ContextVar("harness_tester_save_point", default=[False])


def _nested() -> bool:
    return _inside.get()[0]


def _post(point: str, phase: str) -> None:
    req = urllib.request.Request(URL, json.dumps({"point": point, "phase": phase}).encode(),
                                 {"Content-Type": "application/json"})
    # No timeout: the tester may hold `begin` while other saves run, and it kills the process
    # rather than answer when it injects a crash.
    with urllib.request.urlopen(req) as r:
        r.read()


@contextlib.contextmanager
def save_point(point: str):
    """Mark the block as one save. `point` names the kind of save; keep it free of ids,
    counters and timestamps, since it decides the canonical order of concurrent saves."""
    if not URL or _nested():
        yield
        return
    begin = _start(_post, point, "begin")
    try:
        begin.result()
    except BaseException:
        if not begin.done():  # interrupted while waiting (Ctrl-C): the begin may still be granted
            begin.add_done_callback(lambda f: f.exception() is None and _start(_post, point, "end"))
        raise
    active = [True]
    token = _inside.set(active)
    try:
        yield
    finally:  # also on error: the tester holds every other request until `end`
        active[0] = False
        _inside.reset(token)
        _post(point, "end")


@contextlib.asynccontextmanager
async def async_save_point(point: str):
    if not URL or _nested():
        yield
        return
    begin = _start(_post, point, "begin")
    try:
        await asyncio.wrap_future(begin)
    except asyncio.CancelledError:
        # The tester may still grant this begin, then hold every request until its end.
        begin.add_done_callback(lambda f: f.exception() is None and _start(_post, point, "end"))
        raise
    active = [True]
    token = _inside.set(active)
    try:
        yield
    finally:
        active[0] = False
        _inside.reset(token)
        await asyncio.wrap_future(_start(_post, point, "end"))


def _start(fn, *args) -> concurrent.futures.Future:
    """Run `fn` on its own thread, not the default executor: a begin waits inside the tester
    while another save holds it, and with a pool, waiting begins could take every thread and
    leave none for that save's end. Cancelling the caller does not stop the request."""
    future = concurrent.futures.Future()
    future.set_running_or_notify_cancel()

    def run():
        try:
            future.set_result(fn(*args))
        except BaseException as e:
            future.set_exception(e)
    threading.Thread(target=run).start()  # not a daemon: an end still pending at exit gets sent
    return future


def _wrap(obj, name: str, point: str) -> None:
    method = getattr(obj, name)
    if inspect.iscoroutinefunction(method):
        @functools.wraps(method)  # keeps the signature: LangGraph inspects put_writes for task_path
        async def wrapper(*args, **kwargs):
            async with async_save_point(point):
                return await method(*args, **kwargs)
    else:
        @functools.wraps(method)
        def wrapper(*args, **kwargs):
            with save_point(point):
                result = method(*args, **kwargs)
            if inspect.isawaitable(result):  # the work runs when awaited, after the save point ended
                close = getattr(result, "close", None)
                if close:
                    close()  # a coroutine that will never run: no "never awaited" warning
                raise TypeError(f"harness_tester_shim.wrap_methods: {name} returned an awaitable; declare it "
                                "`async def` so the save point can wait for it")
            return result
    setattr(obj, name, wrapper)


def wrap_methods(obj, points: dict):
    """Put a save point around each named method of `obj` (sync or async), in place:
    `wrap_methods(session, {"add_items": "session.add_items"})`. Returns `obj`."""
    for name, point in points.items():
        _wrap(obj, name, point)
    return obj


def wrap_checkpointer(saver):
    """A LangGraph checkpointer with a save point around every write (sync and async)."""
    return wrap_methods(saver, {"put": "checkpoint.put", "put_writes": "checkpoint.put_writes",
                                "aput": "checkpoint.put", "aput_writes": "checkpoint.put_writes"})
