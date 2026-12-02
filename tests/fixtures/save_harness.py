"""Fixture: save points from the Python shim. argv[1] picks the case; always exits 2."""
import asyncio
import inspect
import json
import os
import sys
import threading
import urllib.error
import urllib.request

from harness_tester_shim import save_point, wrap_checkpointer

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
elif case == "end-only":
    req = urllib.request.Request(os.environ["HT_SAVE_URL"], json.dumps({"point": "x", "phase": "end"}).encode())
    try:
        urllib.request.urlopen(req)
    except urllib.error.HTTPError as e:
        print(e.code, file=sys.stderr)
sys.exit(2)
