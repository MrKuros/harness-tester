"""Fixture: a harness that sends refunds for several orders at the same time."""
import json
import os
import sys
import threading
import urllib.request

URL = os.environ["HT_TOOLS_URL"] + "/refunds"
ORDERS = sys.argv[1:] or ["1", "2"]


def refund(order_id):
    body = json.dumps({"order_id": order_id, "amount": 1}).encode()
    req = urllib.request.Request(URL, body, {"Content-Type": "application/json", "Idempotency-Key": order_id})
    try:
        urllib.request.urlopen(req, timeout=5).read()
    except Exception:
        pass


threads = [threading.Thread(target=refund, args=(o,)) for o in ORDERS]
for t in threads:
    t.start()
for t in threads:
    t.join()
raise SystemExit(2)
