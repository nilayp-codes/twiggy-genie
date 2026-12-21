"""Call MCP tools over real HTTP with a bearer token (the in-memory client would skip auth)."""

import json
from typing import Any

from fastapi.testclient import TestClient

HEADERS = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}


def rpc(method: str, params: dict[str, Any], id_: int = 1) -> str:
    return json.dumps({"jsonrpc": "2.0", "id": id_, "method": method, "params": params})


def body(r: Any) -> dict[str, Any]:
    """The response is JSON or one SSE `data:` line; return the JSON-RPC message."""
    text: str = r.text
    for line in text.splitlines():
        if line.startswith("data:"):
            text = line[5:].strip()
            break
    parsed: dict[str, Any] = json.loads(text)
    return parsed


def post(client: TestClient, token: str, method: str, params: dict[str, Any]) -> dict[str, Any]:
    r = client.post("/mcp", headers={**HEADERS, "Authorization": f"Bearer {token}"}, content=rpc(method, params))
    assert r.status_code == 200, r.text
    return body(r)


def list_tools(client: TestClient, token: str) -> list[dict[str, Any]]:
    tools: list[dict[str, Any]] = post(client, token, "tools/list", {})["result"]["tools"]
    return tools


class Reply:
    def __init__(self, result: dict[str, Any]) -> None:
        self.is_error: bool = bool(result.get("isError"))
        self.text: str = result["content"][0]["text"]
        self.data: dict[str, Any] = result.get("structuredContent") or {}

    @property
    def error(self) -> dict[str, Any]:
        """The {code, message, details} JSON of a failed call."""
        assert self.is_error, f"expected an error, got {self.text[:200]}"
        parsed: dict[str, Any] = json.loads(self.text)
        return parsed

    @property
    def code(self) -> str:
        return str(self.error["code"])


def call(client: TestClient, token: str, tool: str, **arguments: Any) -> Reply:
    return Reply(post(client, token, "tools/call", {"name": tool, "arguments": arguments})["result"])


def ok(client: TestClient, token: str, tool: str, **arguments: Any) -> dict[str, Any]:
    """Call a tool that must succeed; return its structured result."""
    reply = call(client, token, tool, **arguments)
    assert not reply.is_error, reply.text
    return reply.data
