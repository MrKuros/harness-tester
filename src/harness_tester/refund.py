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


TOOLS = [{
    "name": "refund",
    "description": "Refund an order.",
    "input_schema": {"type": "object", "required": ["order_id", "amount"],
                     "properties": {"order_id": {"type": "string"}, "amount": {"type": "number"}}},
}]


class World:
    """Fake payments service with idempotency keys. Effects go to the history.

    `call` is the one place where faults and effects happen; HTTP (`handle`) and
    MCP both go through it. It returns an HTTP-style (status, body), or None when
    the response is lost or the harness was killed.
    """

    def __init__(self, sim):
        self.sim = sim
        self.by_key: dict[str, dict] = {}
        self.refunds = 0

    def handle(self, method, path, headers, body):
        if (method, path) != ("POST", "/refunds"):
            return 404, {"error": "not found"}
        return self.call("refund", body, headers.get("Idempotency-Key"))

    def call(self, tool: str, args, key: str | None):
        if tool != "refund":
            return 404, {"error": f"unknown tool {tool!r}"}
        self.sim.log("tool_request", tool=tool, key=key)
        fault = self.sim.fault("tool:refund", ["fail_before_effect", "crash_before_effect"])
        if fault == "fail_before_effect":
            return 503, {"error": "temporarily unavailable"}
        if fault == "crash_before_effect":
            self.sim.crash()
            return None
        if not (isinstance(args, dict) and isinstance(args.get("order_id"), str)
                and isinstance(args.get("amount"), (int, float)) and not isinstance(args.get("amount"), bool)):
            return 400, {"error": "arguments must be {order_id: string, amount: number}"}
        if key and key in self.by_key:
            self.sim.log("dedup", key=key)
            return 200, self.by_key[key]
        self.refunds += 1
        response = {"refund_id": f"rf_{self.refunds}", "order_id": args["order_id"], "amount": args["amount"]}
        self.sim.log("effect", order_id=args["order_id"], amount=args["amount"], key=key)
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
