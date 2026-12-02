"""Fixture: a harness that fires several model requests at once (not sequential)."""
import json
import os
import threading
import urllib.request

URL = os.environ["OPENAI_BASE_URL"] + "/chat/completions"
BODY = json.dumps({"model": "sim", "messages": [{"role": "user", "content": "hi"}]}).encode()


def call():
    try:
        urllib.request.urlopen(urllib.request.Request(URL, BODY, {"Content-Type": "application/json"}), timeout=5)
    except Exception:
        pass


threads = [threading.Thread(target=call) for _ in range(8)]
for t in threads:
    t.start()
for t in threads:
    t.join()
raise SystemExit(2)
