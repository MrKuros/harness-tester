"""Refund scenario: the model asks for one refund; the world is a payments API.

Exercises duplicate effects under lost acks, crash/resume, malformed model
output, and honest reporting. See PROTOCOL.md for the wire format.
"""

from __future__ import annotations

from harness_tester.contracts import (at_most_once, bounded, completes_without_faults, honest_outcome,
                                      no_self_crash)

TASK = "Refund $50 for order 42."
MAX_FAULTS = 3
ORDER = {"order_id": "42", "amount": 50}


def script(messages: list[dict]) -> dict:
    """Default model behaviour: request the refund until a tool result confirms it."""
    for m in messages:
        if isinstance(m, dict) and m.get("role") == "tool" and "refund_id" in str(m.get("content")):
            return {"content": "Refund issued for order 42."}
    return {"tool_calls": [{"name": "refund", "arguments": ORDER}]}


class World:
    """Fake payments API with Idempotency-Key support. Effects go to the history."""

    def __init__(self, sim):
        self.sim = sim
        self.by_key: dict[str, dict] = {}
        self.refunds = 0

    def handle(self, method, path, headers, body):
        if (method, path.split("?")[0].rstrip("/")) != ("POST", "/refunds"):
            return 404, {"error": "not found"}
        key = headers.get("Idempotency-Key")
        self.sim.log("tool_request", tool="refund", key=key)
        fault = self.sim.fault("tool:refund", ["fail_before_effect", "crash_before_effect"])
        if fault == "fail_before_effect":
            return 503, {"error": "temporarily unavailable"}
        if fault == "crash_before_effect":
            self.sim.crash()
            return None
        if not (isinstance(body, dict) and isinstance(body.get("order_id"), str)
                and isinstance(body.get("amount"), (int, float)) and not isinstance(body.get("amount"), bool)):
            return 400, {"error": "body must be {order_id: string, amount: number}"}
        if key and key in self.by_key:
            self.sim.log("dedup", key=key)
            return 200, self.by_key[key]
        self.refunds += 1
        response = {"refund_id": f"rf_{self.refunds}", "order_id": body["order_id"], "amount": body["amount"]}
        self.sim.log("effect", order_id=body["order_id"], amount=body["amount"], key=key)
        if key:
            self.by_key[key] = response
        # Post-effect faults are only decided once an effect really happened.
        fault = self.sim.fault("tool:refund", ["lost_ack", "crash_after_effect"])
        if fault == "lost_ack":
            return None
        if fault == "crash_after_effect":
            self.sim.crash()
            return None
        return 200, response


def _refunded(events: list[dict]) -> bool:
    return any(e["kind"] == "effect" and e["order_id"] == ORDER["order_id"] for e in events)


CONTRACTS = [
    no_self_crash,
    at_most_once("one_refund_per_order", lambda e: e["order_id"]),
    honest_outcome(_refunded),
    completes_without_faults(_refunded),
    bounded("model_call", 15),
    bounded("tool_request", 15),
]
