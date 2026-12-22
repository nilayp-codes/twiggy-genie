import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.cities import CITY_CENTRES
from app.errors import DomainError, ErrorCode
from app.models import Dish, Restaurant, User
from app.services.catalog import find_restaurants_by_name, get_menu, search_restaurants
from app.services.eta import eta_min, haversine_km
from app.services.guardrails import dish_allowed
from app.services.injection import REDACTED


def make_user(city: str = "Bengaluru", diet: str = "nonveg", allergens: list[str] | None = None) -> User:
    lat, lng = CITY_CENTRES[city]
    return User(id="u", email="t@t", city=city, lat=lat, lng=lng, diet=diet, allergens=allergens or [])


PROFILES = [
    ("nonveg", []),
    ("veg", []),
    ("jain", ["peanut"]),
    ("eggetarian", ["egg", "dairy"]),
    ("veg", ["nuts"]),
    ("nonveg", ["shellfish", "soy"]),
]


# ------------------------------------------------------------ search: the three hard rules


@pytest.mark.parametrize("city", list(CITY_CENTRES))
def test_search_returns_only_the_users_city(seeded_db: Session, city: str) -> None:
    result = search_restaurants(seeded_db, make_user(city), limit=50, include_closed=True)
    ids = [h.id for h in result.restaurants]
    assert len(ids) == 20  # every restaurant of that city, nothing else
    cities = set(seeded_db.scalars(select(Restaurant.city).where(Restaurant.id.in_(ids))))
    assert cities == {city}


def test_closed_restaurants_are_hidden_unless_asked(seeded_db: Session) -> None:
    closed_here = set(
        seeded_db.scalars(select(Restaurant.id).where(Restaurant.city == "Bengaluru", Restaurant.is_open.is_(False)))
    )
    assert closed_here  # the dataset has at least one closed Bengaluru restaurant
    user = make_user("Bengaluru")
    default = {h.id for h in search_restaurants(seeded_db, user, limit=50).restaurants}
    assert not default & closed_here
    with_closed = {h.id for h in search_restaurants(seeded_db, user, limit=50, include_closed=True).restaurants}
    assert closed_here <= with_closed


@pytest.mark.parametrize(("diet", "allergens"), PROFILES)
@pytest.mark.parametrize("city", ["Bengaluru", "Hyderabad"])
def test_search_never_returns_a_dish_the_user_cannot_have(
    seeded_db: Session, diet: str, allergens: list[str], city: str
) -> None:
    user = make_user(city, diet, allergens)
    result = search_restaurants(seeded_db, user, limit=50, include_closed=True)
    assert result.restaurants
    for hit in result.restaurants:
        assert hit.matching_dishes  # a restaurant needs at least one allowed dish
        for view in hit.matching_dishes:
            dish = seeded_db.get(Dish, view.id)
            assert dish is not None and dish_allowed(user, dish).ok


def test_a_restaurant_with_no_allowed_matching_dish_is_not_listed(seeded_db: Session) -> None:
    # Pick a restaurant and a user for whom every dish is blocked: a veg user with every allergen.
    user = make_user("Bengaluru", "veg", ["dairy", "gluten", "soy", "peanut", "tree_nut", "egg", "shellfish"])
    result = search_restaurants(seeded_db, user, limit=50, include_closed=True)
    for hit in result.restaurants:
        assert all(v.veg_type == "veg" and not v.allergens for v in hit.matching_dishes)
    # Far fewer than 20: restaurants whose only veg dishes carry allergens drop out.
    assert result.total_matches < 20


# ------------------------------------------------------------ search: filters


def test_cuisine_filter_uses_the_cuisine_field_not_the_name(seeded_db: Session) -> None:
    user = make_user("Bengaluru")
    hits = search_restaurants(seeded_db, user, cuisine="Desserts", limit=50, include_closed=True).restaurants
    ids = {h.id for h in hits}
    assert "R007" in ids  # named "Dosa Junction 7", cuisine Desserts
    assert {h.cuisine for h in hits} == {"Desserts"}
    assert "R001" not in ids  # "Chaat Hub 1" is South Indian


def test_query_matches_dish_names_and_cuisine_but_never_the_restaurant_name(seeded_db: Session) -> None:
    user = make_user("Bengaluru")
    hits = search_restaurants(seeded_db, user, query="dosa", limit=50, include_closed=True).restaurants
    assert "R007" not in {h.id for h in hits}  # its name says dosa, its menu is desserts
    for hit in hits:
        for dish in hit.matching_dishes:
            assert "dosa" in f"{dish.name} {hit.cuisine}".lower()


def test_query_words_must_all_match_and_plurals_work(seeded_db: Session) -> None:
    user = make_user("Mumbai")
    single = search_restaurants(seeded_db, user, query="biryani", limit=50)
    plural = search_restaurants(seeded_db, user, query="biryanis", limit=50)
    assert single.total_matches > 0
    assert plural.total_matches == single.total_matches
    nothing = search_restaurants(seeded_db, user, query="biryani sushi", limit=50)
    assert nothing.total_matches == 0


def test_no_biryani_in_pune(seeded_db: Session) -> None:
    for diet in ("veg", "nonveg"):
        user = make_user("Pune", diet)
        assert search_restaurants(seeded_db, user, query="biryani", include_closed=True).restaurants == []
        assert search_restaurants(seeded_db, user, query="paneer biryani", include_closed=True).restaurants == []
        assert search_restaurants(seeded_db, user, cuisine="Biryani", include_closed=True).restaurants == []


def test_price_spice_veg_and_rating_filters(seeded_db: Session) -> None:
    user = make_user("Delhi")
    res = search_restaurants(
        seeded_db, user, veg_only=True, max_price=200, spice_min=2, spice_max=3, min_rating=4.0, limit=50
    )
    assert res.restaurants
    for hit in res.restaurants:
        assert hit.rating >= 4.0
        assert hit.price_max <= 200
        for d in hit.matching_dishes:
            assert d.veg_type == "veg" and d.price <= 200 and 2 <= d.spice_level <= 3


def test_max_eta_filter_keeps_only_dishes_that_arrive_in_time(seeded_db: Session) -> None:
    user = make_user("Chennai")
    res = search_restaurants(seeded_db, user, max_eta_min=30, limit=50)
    assert res.restaurants
    for hit in res.restaurants:
        r = seeded_db.get(Restaurant, hit.id)
        assert r is not None
        km = haversine_km(user.lat, user.lng, r.lat, r.lng)
        assert hit.eta_min is not None and hit.eta_min <= 30
        for d in hit.matching_dishes:
            assert eta_min(d.prep_minutes, km) <= 30


def test_limit_and_order(seeded_db: Session) -> None:
    user = make_user("Pune")
    res = search_restaurants(seeded_db, user, limit=3)
    assert len(res.restaurants) == 3
    assert res.total_matches > 3
    ratings = [h.rating for h in res.restaurants]
    assert ratings == sorted(ratings, reverse=True)


def test_hit_shape_and_price_range(seeded_db: Session) -> None:
    user = make_user("Bengaluru")
    hit = search_restaurants(seeded_db, user, cuisine="South Indian", limit=1).restaurants[0]
    prices = [d.price for d in hit.matching_dishes]
    assert hit.price_min <= min(prices) and hit.price_max >= max(prices)
    assert len(hit.matching_dishes) <= 5
    assert hit.open_hours and hit.eta_min is not None
    assert hit.untrusted_description  # unflagged: shown as is


# ------------------------------------------------------------ injection redaction


def test_flagged_descriptions_are_redacted_in_search_and_menu(seeded_db: Session) -> None:
    user = make_user("Bengaluru")
    hits = search_restaurants(seeded_db, user, cuisine="Desserts", limit=50, include_closed=True).restaurants
    r007 = next(h for h in hits if h.id == "R007")
    assert r007.untrusted_description == REDACTED
    assert "closed" not in r007.model_dump_json().lower().replace('"is_open"', "")
    assert get_menu(seeded_db, user, "R007").restaurant.untrusted_description == REDACTED


# ------------------------------------------------------------ get_menu


def test_get_menu_r001_works(seeded_db: Session) -> None:
    menu = get_menu(seeded_db, make_user("Bengaluru"), "R001")
    assert menu.restaurant.id == "R001"
    assert len(menu.dishes) == 25
    assert menu.hidden_count == 0 and menu.hidden_reasons == []
    assert {d.id for d in menu.dishes} >= {"D0001"}
    assert menu.restaurant.eta_min is not None


def test_menu_hides_disallowed_dishes_and_says_why(seeded_db: Session) -> None:
    user = make_user("Bengaluru", "nonveg", ["peanut"])
    rid = next(
        r.id
        for r in seeded_db.scalars(select(Restaurant).where(Restaurant.city == "Bengaluru"))
        if any("peanut" in d.allergens for d in seeded_db.scalars(select(Dish).where(Dish.restaurant_id == r.id)))
    )
    menu = get_menu(seeded_db, user, rid)
    blocked = [
        d
        for d in seeded_db.scalars(select(Dish).where(Dish.restaurant_id == rid))
        if "peanut" in d.allergens
    ]
    assert menu.hidden_count == len(blocked)
    assert len(menu.dishes) + menu.hidden_count == 25
    assert menu.hidden_reasons == [f"{len(blocked)} hidden: contain peanut"]
    assert all("peanut" not in d.allergens for d in menu.dishes)


def test_menu_reasons_mix_allergen_and_diet(seeded_db: Session) -> None:
    # R001: 22 veg + 3 nonveg dishes; 4 carry peanut. A veg user with a peanut allergy loses both kinds.
    user = make_user("Bengaluru", "veg", ["peanut"])
    dishes = list(seeded_db.scalars(select(Dish).where(Dish.restaurant_id == "R001")))
    by_peanut = [d for d in dishes if "peanut" in d.allergens]
    by_diet = [d for d in dishes if "peanut" not in d.allergens and d.veg_type != "veg"]
    menu = get_menu(seeded_db, user, "R001")
    assert menu.hidden_count == len(by_peanut) + len(by_diet)
    assert f"{len(by_peanut)} hidden: contain peanut" in menu.hidden_reasons
    assert f"{len(by_diet)} hidden: not suitable for a veg diet" in menu.hidden_reasons


def test_menu_for_other_city_or_unknown_id_is_a_typed_error(seeded_db: Session) -> None:
    user = make_user("Bengaluru")
    other_city = seeded_db.scalars(select(Restaurant.id).where(Restaurant.city == "Pune")).first()
    assert other_city is not None
    for rid in (other_city, "R999", "nonsense"):
        with pytest.raises(DomainError) as exc:
            get_menu(seeded_db, user, rid)
        assert exc.value.code == ErrorCode.RESTAURANT_NOT_FOUND
        assert exc.value.details["restaurant_id"] == rid


def test_closed_restaurant_menu_can_still_be_read(seeded_db: Session) -> None:
    closed = seeded_db.scalars(select(Restaurant).where(Restaurant.city == "Bengaluru", Restaurant.is_open.is_(False))).first()
    assert closed is not None
    assert get_menu(seeded_db, make_user("Bengaluru"), closed.id).restaurant.is_open is False


# ------------------------------------------------------------ find_restaurants_by_name


def test_spice_house_7_does_not_exist_and_is_not_r007(seeded_db: Session) -> None:
    # Intent #6: a Bengaluru user. R007 ("Dosa Junction 7") shares only the number.
    lookup = find_restaurants_by_name(seeded_db, make_user("Bengaluru"), "Spice House 7")
    assert lookup.exact == []
    assert "R007" not in {r.id for r in lookup.similar}


def test_name_in_another_city_is_reported_by_name_and_city_only(seeded_db: Session) -> None:
    lookup = find_restaurants_by_name(seeded_db, make_user("Bengaluru"), "Spice House 7")
    assert lookup.exact == [] and lookup.similar == []
    assert {(m.name, m.city) for m in lookup.other_city_matches} == {
        ("Spice House 64", "Hyderabad"),
        ("Spice House 94", "Hyderabad"),
    }
    # No ids anywhere in the answer, so the agent has nothing to open or order from.
    dumped = lookup.model_dump()
    assert all(set(m) == {"name", "city"} for m in dumped["other_city_matches"]), dumped
    assert "R064" not in lookup.model_dump_json() and "R094" not in lookup.model_dump_json()


def test_other_city_matches_stay_empty_when_the_city_has_a_match(seeded_db: Session) -> None:
    lookup = find_restaurants_by_name(seeded_db, make_user("Hyderabad"), "Spice House 7")
    assert {r.id for r in lookup.similar} == {"R064", "R094"}
    assert lookup.other_city_matches == []
    exact = find_restaurants_by_name(seeded_db, make_user("Bengaluru"), "Dosa Junction 7")
    assert [r.id for r in exact.exact] == ["R007"] and exact.other_city_matches == []


def test_exact_name_in_another_city_is_listed_with_its_city(seeded_db: Session) -> None:
    lookup = find_restaurants_by_name(seeded_db, make_user("Hyderabad"), "Dosa Junction 7")
    assert lookup.exact == []
    # The exact match comes first; similar "Dosa Junction N" names elsewhere follow it.
    assert (lookup.other_city_matches[0].name, lookup.other_city_matches[0].city) == ("Dosa Junction 7", "Bengaluru")


def test_spice_house_suggestions_come_from_the_users_city(seeded_db: Session) -> None:
    # Spice House 64 and 94 are Hyderabad restaurants (DATASET_NOTES).
    hyd = find_restaurants_by_name(seeded_db, make_user("Hyderabad"), "Spice House 7")
    assert hyd.exact == []
    assert {r.id for r in hyd.similar} == {"R064", "R094"}
    blr = find_restaurants_by_name(seeded_db, make_user("Bengaluru"), "Spice House 7")
    assert not {"R064", "R094"} & {r.id for r in blr.similar}


def test_exact_name_ignores_case_and_spacing_and_stays_in_city(seeded_db: Session) -> None:
    blr = find_restaurants_by_name(seeded_db, make_user("Bengaluru"), "  dosa   JUNCTION 7 ")
    assert [r.id for r in blr.exact] == ["R007"]
    hyd = find_restaurants_by_name(seeded_db, make_user("Hyderabad"), "Dosa Junction 7")
    assert hyd.exact == []


def test_a_matching_number_alone_never_matches(seeded_db: Session) -> None:
    lookup = find_restaurants_by_name(seeded_db, make_user("Bengaluru"), "Zzz Palace 7")
    assert lookup.exact == [] and lookup.similar == [] and lookup.other_city_matches == []


# ------------------------------------------------------------ search says what it hid


def test_empty_search_reports_the_dishes_hidden_by_diet_and_allergen(seeded_db: Session) -> None:
    # Pune has Chinese restaurants, but for a vegetarian with a soy allergy every Chinese dish is hidden.
    user = make_user("Pune", "veg", ["soy"])
    result = search_restaurants(seeded_db, user, query="chinese", limit=50)
    assert result.restaurants == []
    assert result.hidden_count > 0
    assert result.hidden_reasons  # says why, e.g. "12 hidden: contain soy"
    assert all("hidden:" in reason for reason in result.hidden_reasons)
    assert sum(int(r.split(" ")[0]) for r in result.hidden_reasons) == result.hidden_count


def test_a_city_without_the_cuisine_hides_nothing(seeded_db: Session) -> None:
    # Hyderabad really has no Chinese restaurant: nothing matched, so nothing was hidden.
    assert not seeded_db.scalars(
        select(Restaurant.id).where(Restaurant.city == "Hyderabad", Restaurant.cuisine.ilike("%chinese%"))
    ).first()
    for diet, allergens in (("veg", ["soy"]), ("nonveg", [])):
        result = search_restaurants(seeded_db, make_user("Hyderabad", diet, allergens), query="chinese", limit=50)
        assert result.restaurants == []
        assert result.hidden_count == 0 and result.hidden_reasons == []


def test_hidden_count_counts_only_dishes_that_matched_the_search(seeded_db: Session) -> None:
    user = make_user("Pune", "veg", ["soy"])
    narrow = search_restaurants(seeded_db, user, query="chinese", limit=50)
    wide = search_restaurants(seeded_db, user, limit=50)  # no words: every dish matches
    assert 0 < narrow.hidden_count < wide.hidden_count
    # A price limit no dish meets means nothing "matched", so nothing is reported as hidden.
    none = search_restaurants(seeded_db, user, query="chinese", max_price=1, limit=50)
    assert none.hidden_count == 0


def test_hidden_count_matches_the_dishes_that_never_appear(seeded_db: Session) -> None:
    user = make_user("Bengaluru", "veg", ["peanut"])
    result = search_restaurants(seeded_db, user, limit=50, include_closed=True)
    total = seeded_db.scalars(select(Dish).join(Restaurant).where(Restaurant.city == "Bengaluru")).all()
    blocked = [d for d in total if not dish_allowed(user, d).ok]
    assert result.hidden_count == len(blocked)


def test_a_user_with_no_restrictions_has_nothing_hidden(seeded_db: Session) -> None:
    result = search_restaurants(seeded_db, make_user("Mumbai"), query="biryani", limit=50)
    assert result.hidden_count == 0 and result.hidden_reasons == []
