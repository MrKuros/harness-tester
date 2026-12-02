"""Fake MCP server (Streamable HTTP) exposing the scenario's tools. Placeholder until implemented."""

NAME = "mcp"


def handle(sim, scenario, world, method: str, headers, body):
    return 404, {"error": "MCP is not implemented yet"}
