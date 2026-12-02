"""Fixture: the first incarnation sends two refunds STAGGER seconds apart, a restart sends them
together. Which ones batch depends on the arrival window, so replay must use the same window."""
import http.client
import json
import os
import threading
import time

host, port = os.environ["HT_TOOLS_URL"].split("//")[1].split(":")
marker = os.path.join(os.environ["HT_WORKDIR"], "started")
first = not os.path.exists(marker)
open(marker, "w").close()
conns = {o: http.client.HTTPConnection(host, int(port), timeout=5) for o in ("43", "42")}
for c in conns.values():
    c.connect()


def refund(order_id, delay):
    time.sleep(delay)
    try:
        conns[order_id].request("POST", "/refunds", json.dumps({"order_id": order_id, "amount": 1}),
                                {"Content-Type": "application/json"})
        conns[order_id].getresponse().read()
    except Exception:
        pass


delay = float(os.environ["STAGGER"]) if first else 0
threads = [threading.Thread(target=refund, args=("43", 0)), threading.Thread(target=refund, args=("42", delay))]
for t in threads:
    t.start()
for t in threads:
    t.join()
raise SystemExit(2)
