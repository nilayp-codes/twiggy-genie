"""The REST routes over the services, user isolation, rate limits and CORS."""

import pytest
from fastapi.testclient import TestClient

from app.errors import ErrorCode
from app.main import create_app
from app.ratelimit import RateLimiter
from app.routes.errors import STATUS
from tests.conftest import make_token
from tests.test_accounts import DOSA, LEMON_RICE, auth, preview_id, signup


def bengaluru(client: TestClient, **body: object) -> str:
    return make_token(client, city="Bengaluru", **body)


def test_search_takes_the_mcp_filters_and_applies_the_profile(client: TestClient) -> None:
    token = bengaluru(client, allergens=["peanut"])
    r = client.get("/api/restaurants", params={"query": "masala dosa", "max_price": 400, "limit": 3}, headers=auth(token))
    body = r.json()
    assert r.status_code == 200 and 1 <= len(body["restaurants"]) <= 3
    assert all("peanut" not in d["allergens"] for h in body["restaurants"] for d in h["matching_dishes"])
    assert client.get("/api/restaurants", params={"max_price": "cheap"}, headers=auth(token)).status_code == 422


def test_menu_and_a_restaurant_of_another_city(client: TestClient) -> None:
    menu = client.get("/api/restaurants/R001/menu", headers=auth(bengaluru(client)))
    assert menu.status_code == 200 and menu.json()["dishes"]
    other = client.get("/api/restaurants/R001/menu", headers=auth(make_token(client, city="Pune")))
    assert other.status_code == 404 and other.json()["code"] == "RESTAURANT_NOT_FOUND"


def test_cart_add_change_remove(client: TestClient) -> None:
    h = auth(bengaluru(client))
    assert client.post("/api/cart/items", json={"dish_id": DOSA, "qty": 2}, headers=h).json()["item_count"] == 2
    assert client.patch(f"/api/cart/items/{DOSA}", json={"qty": 3}, headers=h).json()["item_count"] == 3
    assert client.delete(f"/api/cart/items/{DOSA}", headers=h).json()["items"] == []
    missing = client.delete(f"/api/cart/items/{DOSA}", headers=h)
    assert missing.status_code == 404 and missing.json()["code"] == "ITEM_NOT_IN_CART"
    bad = client.post("/api/cart/items", json={"dish_id": DOSA, "qty": 99}, headers=h)
    assert bad.status_code == 422 and bad.json()["code"] == "INVALID_QUANTITY"


def test_guardrails_reach_rest_as_code_message_details(client: TestClient) -> None:
    h = auth(bengaluru(client, allergens=["peanut"]))
    r = client.post("/api/cart/items", json={"dish_id": LEMON_RICE}, headers=h)
    assert r.status_code == 422 and set(r.json()) == {"code", "message", "details"}
    assert r.json()["code"] == "ALLERGEN_CONFLICT" and r.json()["details"]["allergens"] == ["peanut"]


def test_place_needs_the_confirmation_id_and_it_works_once(client: TestClient) -> None:
    token = bengaluru(client)
    h = auth(token)
    client.post("/api/cart/items", json={"dish_id": DOSA}, headers=h)
    for body, code in (({}, "CONFIRMATION_REQUIRED"), ({"confirmation_id": "nope"}, "CONFIRMATION_INVALID")):
        r = client.post("/api/orders", json=body, headers=h)
        assert r.status_code == 400 and r.json()["code"] == code
    cid = preview_id(client, token)
    placed = client.post("/api/orders", json={"confirmation_id": cid}, headers=h)
    assert placed.status_code == 201 and placed.json()["status"] == "PLACED"
    again = client.post("/api/orders", json={"confirmation_id": cid}, headers=h)
    assert again.status_code == 409 and again.json()["code"] == "CONFIRMATION_USED"
    order_id = placed.json()["order_id"]
    assert [o["order_id"] for o in client.get("/api/orders", headers=h).json()] == [order_id]
    assert client.get(f"/api/orders/{order_id}", headers=h).json()["status"] == "PLACED"
    assert client.post(f"/api/orders/{order_id}/cancel", headers=h).json()["status"] == "CANCELLED"


def test_a_cart_change_voids_the_preview(client: TestClient) -> None:
    token = bengaluru(client)
    h = auth(token)
    client.post("/api/cart/items", json={"dish_id": DOSA}, headers=h)
    cid = preview_id(client, token)
    client.patch(f"/api/cart/items/{DOSA}", json={"qty": 2}, headers=h)
    r = client.post("/api/orders", json={"confirmation_id": cid}, headers=h)
    assert r.status_code == 409 and r.json()["code"] == "CART_CHANGED"


def test_user_b_never_sees_user_a(client: TestClient) -> None:
    a, b = bengaluru(client), signup(client)[0]
    client.post("/api/cart/items", json={"dish_id": DOSA}, headers=auth(a))
    cid = preview_id(client, a)
    assert client.get("/api/cart", headers=auth(b)).json()["items"] == []
    stolen = client.post("/api/orders", json={"confirmation_id": cid}, headers=auth(b))
    assert stolen.json()["code"] == "CONFIRMATION_INVALID"
    order_id = client.post("/api/orders", json={"confirmation_id": cid}, headers=auth(a)).json()["order_id"]
    assert client.get("/api/orders", headers=auth(b)).json() == []
    for r in (
        client.get(f"/api/orders/{order_id}", headers=auth(b)),
        client.post(f"/api/orders/{order_id}/cancel", headers=auth(b)),
    ):
        assert r.status_code == 404 and r.json()["code"] == "ORDER_NOT_FOUND"


def test_every_error_code_has_a_status() -> None:
    assert set(STATUS) == set(ErrorCode)


# ---- rate limits ------------------------------------------------------------------------------


def test_login_and_signup_are_limited_per_ip(client: TestClient) -> None:
    client.app.state.auth_limiter = RateLimiter(2)  # type: ignore[attr-defined]
    body = {"email": "nobody@example.test", "password": "wrong-password"}
    assert [client.post("/api/auth/login", json=body).status_code for _ in range(3)] == [401, 401, 429]
    r = client.post("/api/auth/signup", json={**body, "diet": "veg", "city": "Pune"})
    assert r.status_code == 429 and r.json()["code"] == "RATE_LIMITED" and int(r.headers["Retry-After"]) >= 1


def test_the_eval_token_limit_is_generous(client: TestClient) -> None:
    for _ in range(100):
        make_token(client)


def test_limiter_window_slides() -> None:
    now = [0.0]
    limiter = RateLimiter(2, window_s=60, clock=lambda: now[0])
    assert limiter.hit("a") is None and limiter.hit("a") is None
    assert limiter.hit("a") == 60 and limiter.hit("b") is None
    now[0] = 61
    assert limiter.hit("a") is None


# ---- CORS -------------------------------------------------------------------------------------


def test_cors_allows_the_listed_origins_only(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.config import get_settings

    monkeypatch.setattr(get_settings(), "allowed_origins", "https://web.example.test/, http://localhost:3000, *")
    assert get_settings().cors_origins == ["https://web.example.test", "http://localhost:3000"]
    with TestClient(create_app(), base_url="http://localhost") as c:
        headers = {"Origin": "https://web.example.test", "Access-Control-Request-Method": "PUT"}
        allowed = c.options("/api/profile", headers=headers)
        assert allowed.headers["access-control-allow-origin"] == "https://web.example.test"
        refused = c.options("/api/profile", headers={**headers, "Origin": "https://evil.example.test"})
        assert "access-control-allow-origin" not in refused.headers


def test_an_invalid_eval_token_body_keeps_its_old_422_shape(client: TestClient) -> None:
    r = client.post("/api/eval/token", json={"diet": "veg", "city": "Atlantis"})
    assert r.status_code == 422 and "detail" in r.json()
