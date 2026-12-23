import json
from typing import Any

from fastapi.testclient import TestClient

from tests.conftest import make_token

_HEADERS = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}


def _rpc(method: str, params: dict[str, Any], id_: int = 1) -> str:
    return json.dumps({"jsonrpc": "2.0", "id": id_, "method": method, "params": params})


def _body(r: Any) -> dict[str, Any]:
    """The response is JSON or one SSE `data:` line; return the JSON-RPC message."""
    text: str = r.text
    for line in text.splitlines():
        if line.startswith("data:"):
            text = line[5:].strip()
            break
    parsed: dict[str, Any] = json.loads(text)
    return parsed


def test_health(client: TestClient) -> None:
    body = client.get("/health").json()
    assert {k: body[k] for k in ("ok", "seeded", "restaurants", "dishes")} == {"ok": True, "seeded": True, "restaurants": 120, "dishes": 3000}


def test_mcp_without_token_is_401(client: TestClient) -> None:
    r = client.post("/mcp", headers=_HEADERS, content=_rpc("tools/list", {}))
    assert r.status_code == 401


def test_mcp_with_bad_token_is_401(client: TestClient) -> None:
    r = client.post("/mcp", headers={**_HEADERS, "Authorization": "Bearer nope"}, content=_rpc("tools/list", {}))
    assert r.status_code == 401


def test_get_profile_returns_the_callers_profile(client: TestClient) -> None:
    token = make_token(client, diet="eggetarian", allergens=["soy"], city="Delhi")
    headers = {**_HEADERS, "Authorization": f"Bearer {token}"}
    # Stateless mode: no initialize/session needed, each POST stands alone.
    r = client.post("/mcp", headers=headers, content=_rpc("tools/call", {"name": "get_profile", "arguments": {}}))
    assert r.status_code == 200, r.text
    result = _body(r)["result"]
    assert not result.get("isError"), result
    data = result["structuredContent"]
    assert (data["diet"], data["allergens"], data["city"]) == ("eggetarian", ["soy"], "Delhi")
