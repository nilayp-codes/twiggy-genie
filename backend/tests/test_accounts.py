"""Signup, login, profile and get_current_user."""

import asyncio
import uuid
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.auth import decode_token
from app.db import SessionLocal
from app.models import User
from app.services import accounts
from tests.conftest import make_token
from tests.mcp_http import ok

PASSWORD = "correct-horse-1"


def new_email() -> str:
    return f"{uuid.uuid4().hex[:12]}@example.test"


def auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def signup(client: TestClient, **extra: Any) -> tuple[str, str]:
    """(token, email) of a new account."""
    email = extra.pop("email", None) or new_email()
    body = {"email": email, "password": PASSWORD, "diet": "veg", "city": "Bengaluru", **extra}
    r = client.post("/api/auth/signup", json=body)
    assert r.status_code == 201, r.text
    return r.json()["token"], email


def user_of(token: str) -> User:
    uid = decode_token(token)
    assert uid is not None
    with SessionLocal() as db:
        user = db.get(User, uid)
        assert user is not None
        return user


def test_signup_creates_a_user_and_the_token_works_everywhere(client: TestClient) -> None:
    token, email = signup(client, allergens=["Peanuts"], name="Asha", budget="800", city="bangalore")
    profile = client.get("/api/profile", headers=auth(token)).json()
    assert profile == {
        "email": email, "name": "Asha", "city": "Bengaluru", "address": "Bengaluru (city centre)",
        "diet": "veg", "allergens": ["peanut"], "budget": 800,
    }  # fmt: skip
    user = user_of(token)
    assert user.password_hash and PASSWORD not in user.password_hash and not user.is_eval
    assert ok(client, token, "get_profile")["allergens"] == ["peanut"]  # the same token type as the eval token


def test_email_is_lower_cased_and_unique(client: TestClient) -> None:
    email = new_email()
    signup(client, email=f"  {email.upper()} ")
    token = client.post("/api/auth/login", json={"email": email.upper(), "password": PASSWORD}).json()["token"]
    assert user_of(token).email == email
    again = client.post("/api/auth/signup", json={"email": email, "password": PASSWORD, "diet": "veg", "city": "Pune"})
    assert again.status_code == 409 and again.json()["code"] == "EMAIL_TAKEN"


def test_a_signup_race_on_one_email_is_409_not_500(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    email = new_email()
    signup(client, email=email)
    from sqlalchemy.orm import Session

    monkeypatch.setattr(Session, "scalar", lambda self, *a, **k: None)  # both requests passed the "taken?" check
    r = client.post("/api/auth/signup", json={"email": email, "password": PASSWORD, "diet": "veg", "city": "Pune"})
    assert r.status_code == 409 and r.json()["code"] == "EMAIL_TAKEN"


@pytest.mark.parametrize(
    "changes",
    [
        {"password": "short77"},
        {"password": "x" * 73},
        {"password": "é" * 37},  # 37 characters, 74 bytes
        {"email": "not-an-email"},
        {"diet": "vegan"},
        {"city": "Atlantis"},
        {"budget": 0},
        {"budget": 10**12},
        {"allergens": ["x" * 41]},
        {"is_eval": True},
    ],
)
def test_bad_signups_are_422_and_never_echo_the_password(client: TestClient, changes: dict[str, Any]) -> None:
    body = {"email": new_email(), "password": "secret-value-99", "diet": "veg", "city": "Pune", **changes}
    r = client.post("/api/auth/signup", json=body)
    assert r.status_code == 422 and r.json()["code"] == "INVALID_INPUT", r.text
    assert str(body["password"]) not in r.text


@pytest.mark.parametrize("missing", ["diet", "city", "password", "email"])
def test_signup_has_no_default_for_diet_or_city(client: TestClient, missing: str) -> None:
    body = {"email": new_email(), "password": PASSWORD, "diet": "veg", "city": "Pune"}
    del body[missing]
    assert client.post("/api/auth/signup", json=body).status_code == 422


def test_a_72_byte_password_works(client: TestClient) -> None:
    email = new_email()
    body = {"email": email, "password": "p" * 72, "diet": "veg", "city": "Pune"}
    assert client.post("/api/auth/signup", json=body).status_code == 201
    assert client.post("/api/auth/login", json={"email": email, "password": "p" * 72}).status_code == 200
    assert client.post("/api/auth/login", json={"email": email, "password": "p" * 73}).status_code == 401


def test_unknown_email_wrong_password_and_eval_user_look_the_same(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    _, email = signup(client)
    eval_email = user_of(make_token(client)).email
    checks: list[str] = []
    real = accounts.verify_password

    def counting(password: str, password_hash: str) -> bool:
        checks.append(password_hash)
        return real(password, password_hash)

    monkeypatch.setattr(accounts, "verify_password", counting)
    attempts = [(email, "wrong-password"), (new_email(), PASSWORD), (eval_email, PASSWORD), (eval_email, "")]
    replies = [client.post("/api/auth/login", json={"email": e, "password": p}) for e, p in attempts]
    assert {r.status_code for r in replies} == {401}
    assert len({r.text for r in replies}) == 1 and replies[0].json()["code"] == "INVALID_CREDENTIALS"
    assert len(checks) == len(attempts)  # the same bcrypt work happens whether or not the account exists


def test_bcrypt_runs_off_the_event_loop(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    on_loop: list[bool] = []
    real_hash, real_verify = accounts.hash_password, accounts.verify_password

    def note() -> None:
        try:
            asyncio.get_running_loop()
            on_loop.append(True)
        except RuntimeError:
            on_loop.append(False)

    def hashing(password: str) -> str:
        note()
        return real_hash(password)

    def verifying(password: str, password_hash: str) -> bool:
        note()
        return real_verify(password, password_hash)

    monkeypatch.setattr(accounts, "hash_password", hashing)
    monkeypatch.setattr(accounts, "verify_password", verifying)
    _, email = signup(client)
    assert client.post("/api/auth/login", json={"email": email, "password": PASSWORD}).status_code == 200
    assert on_loop and not any(on_loop)


@pytest.mark.parametrize("path", ["/api/profile", "/api/cart", "/api/orders", "/api/restaurants"])
def test_a_missing_or_bad_token_is_401(client: TestClient, path: str) -> None:
    for headers in ({}, auth("garbage"), {"Authorization": "Basic abc"}):
        r = client.get(path, headers=headers)
        assert r.status_code == 401 and r.json()["code"] == "UNAUTHENTICATED", r.text


def test_a_token_of_a_user_that_does_not_exist_is_401(client: TestClient) -> None:
    from app.auth import create_token

    assert client.get("/api/profile", headers=auth(create_token("no-such-user"))).status_code == 401


# ---- profile changes --------------------------------------------------------------------------


def test_put_changes_only_what_it_is_given(client: TestClient) -> None:
    token, _ = signup(client, allergens=["dairy"], name="Asha")
    r = client.put("/api/profile", json={"budget": 900, "allergens": None, "name": None}, headers=auth(token))
    body = r.json()
    assert r.status_code == 200 and (body["budget"], body["allergens"], body["name"]) == (900, ["dairy"], "Asha")
    cleared = client.put("/api/profile", json={"allergens": []}, headers=auth(token)).json()
    assert cleared["allergens"] == []


@pytest.mark.parametrize("body", [{"allergen": ["peanut"]}, {"email": "x@y.zz"}, {"city": "Atlantis"}, {"diet": "vegan"}])
def test_put_refuses_unknown_fields_and_bad_values(client: TestClient, body: dict[str, Any]) -> None:
    token, _ = signup(client)
    assert client.put("/api/profile", json=body, headers=auth(token)).status_code == 422


DOSA = "D0001"  # veg, no allergens
LEMON_RICE = "D0010"  # veg, contains peanut, same restaurant


def preview_id(client: TestClient, token: str) -> str:
    r = client.post("/api/orders/preview", headers=auth(token))
    assert r.status_code == 200, r.text
    cid: str = r.json()["confirmation_id"]
    return cid


def test_changing_city_moves_the_coordinates_empties_the_cart_and_voids_the_preview(client: TestClient) -> None:
    token, _ = signup(client)
    assert client.post("/api/cart/items", json={"dish_id": DOSA}, headers=auth(token)).status_code == 200
    cid = preview_id(client, token)
    before = user_of(token)
    body = client.put("/api/profile", json={"city": "Mumbai"}, headers=auth(token)).json()
    after = user_of(token)
    assert (after.lat, after.lng) != (before.lat, before.lng)
    assert body["address"] == "Mumbai (city centre)" and body["removed_from_cart"]
    assert client.get("/api/cart", headers=auth(token)).json()["items"] == []
    placed = client.post("/api/orders", json={"confirmation_id": cid}, headers=auth(token))
    assert placed.status_code == 409 and client.get("/api/orders", headers=auth(token)).json() == []


def test_a_new_allergy_removes_the_dish_that_breaks_it(client: TestClient) -> None:
    token, _ = signup(client)
    for dish in (DOSA, LEMON_RICE):
        assert client.post("/api/cart/items", json={"dish_id": dish}, headers=auth(token)).status_code == 200
    cid = preview_id(client, token)
    body = client.put("/api/profile", json={"allergens": ["peanut"]}, headers=auth(token)).json()
    assert len(body["removed_from_cart"]) == 1
    cart = client.get("/api/cart", headers=auth(token)).json()
    assert [i["dish_id"] for i in cart["items"]] == [DOSA]
    assert client.post("/api/orders", json={"confirmation_id": cid}, headers=auth(token)).status_code == 409
    again = client.post("/api/cart/items", json={"dish_id": LEMON_RICE}, headers=auth(token))
    assert again.status_code == 422 and again.json()["code"] == "ALLERGEN_CONFLICT"


def test_a_new_address_voids_an_open_preview(client: TestClient) -> None:
    token, _ = signup(client)
    client.post("/api/cart/items", json={"dish_id": DOSA}, headers=auth(token))
    cid = preview_id(client, token)
    client.put("/api/profile", json={"address": "9 New Road"}, headers=auth(token))
    r = client.post("/api/orders", json={"confirmation_id": cid}, headers=auth(token))
    assert r.status_code == 409 and r.json()["code"] == "CONFIRMATION_EXPIRED"
    placed = client.post("/api/orders", json={"confirmation_id": preview_id(client, token)}, headers=auth(token))
    assert placed.status_code == 201 and placed.json()["delivery_address"] == "9 New Road"
