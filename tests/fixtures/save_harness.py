"""Fixture: save points from the Python shim. argv[1] picks the case; always exits 2."""
import asyncio
import inspect
import json
import os
import sys
import threading
import urllib.error
import urllib.request

from harness_tester_shim import async_save_point, save_point, wrap_checkpointer, wrap_methods

case = sys.argv[1]
if case == "threads":  # two concurrent saves: the tester orders them
    def save(name):
        with save_point(name):
            print(name, file=sys.stderr, flush=True)
    threads = [threading.Thread(target=save, args=(n,)) for n in "ab"]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
elif case == "nested":  # like InMemorySaver: aput calls put; one save, not a deadlock
    class Saver:
        def put(self, config, checkpoint, metadata, new_versions):
            return "put"

        def put_writes(self, config, writes, task_id, task_path=""):
            return "writes"

        async def aput(self, *args):
            return self.put(*args)

        async def aput_writes(self, *args, **kwargs):
            return self.put_writes(*args, **kwargs)

    saver = wrap_checkpointer(Saver())
    assert "task_path" in inspect.signature(saver.put_writes).parameters  # LangGraph checks this
    assert asyncio.run(saver.aput(1, 2, 3, 4)) == "put"
    assert saver.put_writes(1, 2, 3, task_path="x") == "writes"
elif case == "async-crowd":  # more concurrent saves than the default executor has threads
    async def main():
        import concurrent.futures
        asyncio.get_running_loop().set_default_executor(concurrent.futures.ThreadPoolExecutor(2))

        async def save(name):
            async with async_save_point(name):
                await asyncio.sleep(0)
        await asyncio.gather(*(save(n) for n in "abcde"))
    asyncio.run(main())
elif case == "async-cancel":  # a save cancelled while its begin waits behind another save
    async def main():
        async def save(name, hold):
            async with async_save_point(name):
                await asyncio.sleep(hold)
        first = asyncio.create_task(save("a", 0.3))
        await asyncio.sleep(0.1)
        try:
            await asyncio.wait_for(save("b", 0), 0.05)
        except TimeoutError:
            pass
        await first
        async with async_save_point("c"):
            pass
    asyncio.run(main())
elif case == "slash":  # HT_SAVE_URL with a trailing slash, for begin and end alike
    for phase in ("begin", "end"):
        urllib.request.urlopen(urllib.request.Request(os.environ["HT_SAVE_URL"] + "/", json.dumps(
            {"point": "x", "phase": phase}).encode())).read()
elif case == "later":  # a task started inside a save, saving after it ended: a save of its own
    async def main():
        async def b():
            await asyncio.sleep(0.05)
            async with async_save_point("b"):
                pass
        async with async_save_point("a"):
            task = asyncio.create_task(b())
        await task
    asyncio.run(main())
elif case == "awaitable":  # a plain def returning a coroutine cannot be wrapped as a sync save
    class Session:
        async def _write(self):
            return 1

        def add_items(self):
            return self._write()
    s = wrap_methods(Session(), {"add_items": "x"})
    try:
        s.add_items()
    except TypeError as e:
        print("TypeError" if "async def" in str(e) else e, file=sys.stderr)
elif case == "end-only":
    req = urllib.request.Request(os.environ["HT_SAVE_URL"], json.dumps({"point": "x", "phase": "end"}).encode())
    try:
        urllib.request.urlopen(req)
    except urllib.error.HTTPError as e:
        print(e.code, file=sys.stderr)
sys.exit(2)
