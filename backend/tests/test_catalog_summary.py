"""GET /api/catalog/summary: the counts are what search allows, and nothing about a user comes out."""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.cities import CITY_CENTRES
from app.models import Restaurant
from app.services.catalog import catalog_summary, search_restaurants
from tests.shop import new_user


@pytest.mark.parametrize(
    "city, diet, allergens, max_price",
    [
        ("Bengaluru", "veg", ["peanut"], None),
        ("Pune", "jain", [], 300),
        ("Delhi", "eggetarian", ["dairy", "gluten"], 150),
        ("Chennai", "nonveg", ["shellfish", "tree_nut"], None),
        ("Mumbai", "veg", ["dairy", "gluten", "soy", "peanut", "tree_nut"], 1),
    ],
)
def test_counts_are_what_search_allows(seeded_db: Session, city: str, diet: str, allergens: list[str], max_price: int | None) -> None:
    user = new_user(seeded_db, city=city, diet=diet, allergens=allergens)
    found = search_restaurants(seeded_db, user, max_price=max_price)
    summary = catalog_summary(seeded_db, diet, allergens, city, max_price)
    assert (summary.dish_count, summary.restaurant_count) == (found.total_dishes, found.total_matches)


def test_with_no_city_it_is_the_sum_of_the_six(seeded_db: Session) -> None:
    every = catalog_summary(seeded_db, "veg", ["peanut"])
    per_city = [catalog_summary(seeded_db, "veg", ["peanut"], city) for city in CITY_CENTRES]
    assert every.dish_count == sum(s.dish_count for s in per_city) > 0
    assert every.restaurant_count == sum(s.restaurant_count for s in per_city)


def test_samples_are_orderable_and_different(seeded_db: Session) -> None:
    summary = catalog_summary(seeded_db, "jain", ["dairy"], "Pune", 250)
    assert 0 < len(summary.samples) <= 3
    assert len({s.name for s in summary.samples}) == len({s.restaurant for s in summary.samples}) == len(summary.samples)
    user = new_user(seeded_db, city="Pune", diet="jain", allergens=["dairy"])
    listed = {(d.name, d.price, h.name) for h in search_restaurants(seeded_db, user, max_price=250, limit=50).restaurants for d in h.matching_dishes}
    open_names = {r.name for r in seeded_db.query(Restaurant).filter_by(city="Pune", is_open=True)}
    for sample in summary.samples:
        assert sample.price <= 250 and sample.city == "Pune" and sample.restaurant in open_names
        assert (sample.name, sample.price, sample.restaurant) in listed


def test_the_route_is_public_cached_and_holds_no_user_data(client: TestClient) -> None:
    first = client.get("/api/catalog/summary", params={"city": "bangalore", "diet": "veg", "allergens": "Peanuts,made-up"})
    assert first.status_code == 200 and first.headers["cache-control"] == "public, max-age=300"
    body = first.json()
    assert set(body) == {"dish_count", "restaurant_count", "samples"}
    assert all(set(s) == {"name", "price", "restaurant", "city"} for s in body["samples"])
    again = client.get("/api/catalog/summary", params={"city": "Bengaluru", "diet": "veg", "allergens": "peanut"})
    assert again.json() == body
    assert len(client.app.state.summary_cache) == 1  # type: ignore[attr-defined]


@pytest.mark.parametrize("params", [{"diet": "vegan"}, {"city": "Goa"}, {"max_price": 0}, {"max_price": "cheap"}])
def test_bad_input_is_refused(client: TestClient, params: dict[str, object]) -> None:
    assert client.get("/api/catalog/summary", params=params).status_code == 422


def test_it_is_rate_limited(client: TestClient) -> None:
    client.app.state.summary_limiter.max_calls = 2  # type: ignore[attr-defined]
    codes = [client.get("/api/catalog/summary").status_code for _ in range(3)]
    assert codes == [200, 200, 429]
