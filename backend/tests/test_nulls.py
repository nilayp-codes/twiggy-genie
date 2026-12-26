"""A null character anywhere in a request is a clean refusal. SQLite would accept one; Postgres, which
the live site runs on, raises, so these tests check the refusal itself rather than the absence of a 500."""

import json
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.guards import has_nul
from tests.conftest import make_token
from tests.mcp_http import call

NUL = "\x00"


def refused(r: Any) -> None:
    assert r.status_code == 422, r.text
    assert r.json() == {"code": "INVALID_INPUT", "message": "Text may not contain the null character.", "details": {}}


@pytest.mark.parametrize(
    ("method", "path", "body"),
    [
        ("POST", "/api/auth/signup", {"email": "n@example.com", "password": "password123", "name": f"a{NUL}"}),
        ("POST", "/api/auth/login", {"email": f"a{NUL}@example.com", "password": "password123"}),
        ("POST", "/api/eval/token", {"diet": "veg", "city": "Pune", "allergens": [f"x{NUL}"]}),
        ("PUT", "/api/profile", {f"name{NUL}": "a"}),  # in a key
        ("POST", "/api/chat", {"message": f"hi{NUL}"}),
        ("POST", "/api/chat", {"message": "hi", "conversation_id": NUL}),
        ("POST", "/api/cart/items", {"dish_id": NUL}),
        ("GET", "/api/restaurants?query=%00", None),
        ("GET", "/api/catalog/summary?city=a%00b", None),
        ("GET", "/api/restaurants/%00/menu", None),
        ("GET", "/api/orders/%00", None),
        ("GET", "/api/orders/%00/stream", None),
        ("POST", "/api/orders/%00/cancel", None),
        ("GET", "/api/conversations/%00", None),
        ("DELETE", "/api/cart/items/%00", None),
    ],
)
def test_rest_refuses_it(client: TestClient, method: str, path: str, body: dict[str, Any] | None) -> None:
    headers = {"Authorization": f"Bearer {make_token(client)}", "Content-Type": "application/json"}
    refused(client.request(method, path, content=None if body is None else json.dumps(body), headers=headers))


def test_a_raw_null_byte_in_utf_16_is_found_too(client: TestClient) -> None:
    body = json.dumps({"email": f"a{NUL}@example.com", "password": "password123"}).encode("utf-16")
    refused(client.post("/api/auth/login", content=body, headers={"Content-Type": "application/json"}))


@pytest.mark.parametrize("text", ["100%", "a %00 written out", "\\u0000 written out"])
def test_text_that_only_looks_like_one_is_let_through(client: TestClient, text: str) -> None:
    headers = {"Authorization": f"Bearer {make_token(client)}"}
    assert client.get("/api/restaurants", params={"query": text}, headers=headers).status_code == 200
    r = client.put("/api/profile", json={"name": text}, headers=headers)
    assert r.status_code == 200 and r.json()["name"] == text


@pytest.mark.parametrize(
    ("tool", "arguments"),
    [
        ("search_restaurants", {"query": f"a{NUL}"}),
        ("get_menu", {"restaurant_id": f"R{NUL}"}),
        ("add_to_cart", {"dish_id": f"D{NUL}"}),
        ("track_order", {"order_id": NUL}),
        ("cancel_order", {"order_id": NUL}),
        ("place_order", {"confirmation_id": NUL}),
    ],
)
def test_mcp_answers_with_a_tool_error(client: TestClient, tool: str, arguments: dict[str, Any]) -> None:
    reply = call(client, make_token(client), tool, **arguments)
    assert reply.error == {"code": "INVALID_INPUT", "message": "Text may not contain the null character.", "details": {}}


def test_deeply_nested_json_does_not_blow_up() -> None:
    value: Any = NUL
    for _ in range(100_000):
        value = [value]
    assert has_nul(value) and not has_nul([1, None, {"a": ["b"]}])
