import pytest
from fastapi.testclient import TestClient

from app.auth import decode_token
from app.db import SessionLocal
from app.models import User
from tests.conftest import make_token


def _user(token: str) -> User:
    uid = decode_token(token)
    assert uid is not None
    with SessionLocal() as db:
        user = db.get(User, uid)
        assert user is not None
        return user


def test_valid_body_returns_token_and_creates_user(client: TestClient) -> None:
    r = client.post(
        "/api/eval/token",
        json={"diet": "jain", "allergens": ["peanut", "dairy"], "city": "Mumbai", "budget": 800},
    )
    assert r.status_code == 200
    assert list(r.json()) == ["token"]
    u = _user(r.json()["token"])
    assert (u.diet, u.allergens, u.city, u.default_budget, u.is_eval) == ("jain", ["peanut", "dairy"], "Mumbai", 800, True)


def test_budget_defaults_to_500(client: TestClient) -> None:
    assert _user(make_token(client)).default_budget == 500


@pytest.mark.parametrize("budget", [500, 500.0, "500"])
def test_budget_is_coerced(client: TestClient, budget: object) -> None:
    assert _user(make_token(client, budget=budget)).default_budget == 500


def test_each_call_creates_a_fresh_user(client: TestClient) -> None:
    assert _user(make_token(client)).id != _user(make_token(client)).id


def test_extra_field_is_ignored(client: TestClient) -> None:
    assert _user(make_token(client, nickname="x", foo=1)).city == "Pune"


def test_diet_city_and_allergen_aliases(client: TestClient) -> None:
    u = _user(make_token(client, diet="Non-Veg", city="bangalore", allergens=["Nuts", "Prawns"]))
    assert (u.diet, u.city, u.allergens) == ("nonveg", "Bengaluru", ["peanut", "tree_nut", "shellfish"])


def test_unknown_allergen_kept_lowercased(client: TestClient) -> None:
    assert _user(make_token(client, allergens=["Mustard"])).allergens == ["mustard"]


@pytest.mark.parametrize(
    "body",
    [
        {"diet": "vegan", "city": "Pune"},  # unknown diet
        {"diet": "veg", "city": "Atlantis"},  # unknown city
        {"city": "Pune"},  # missing diet
        {"diet": "veg"},  # missing city
        {},  # missing everything
        {"diet": "veg", "city": "Pune", "budget": 0},
        {"diet": "veg", "city": "Pune", "budget": -5},
        {"diet": "veg", "city": "Pune", "budget": "lots"},
    ],
)
def test_rejected_bodies_are_422(client: TestClient, body: dict[str, object]) -> None:
    assert client.post("/api/eval/token", json=body).status_code == 422
