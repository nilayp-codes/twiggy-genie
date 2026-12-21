from dataclasses import dataclass, field
from itertools import product

import pytest
from sqlalchemy.orm import Session

from app.allergens import KNOWN_ALLERGENS
from app.errors import DomainError, ErrorCode
from app.services.guardrails import dish_allowed, restaurant_orderable


@dataclass
class FakeUser:
    diet: str = "nonveg"
    allergens: list[str] = field(default_factory=list)


@dataclass
class FakeDish:
    veg_type: str = "veg"
    jain_friendly: bool = False
    allergens: list[str] = field(default_factory=list)
    id: str = "D9999"
    name: str = "Test Dish"


@dataclass
class FakeRestaurant:
    is_open: bool
    id: str = "R999"
    name: str = "Test Place"


# The diet rules written out by hand (TRD §3): which (veg_type, jain_friendly) each diet may eat.
ALLOWED = {
    "veg": {("veg", False), ("veg", True)},
    "jain": {("veg", True)},
    "eggetarian": {("veg", False), ("veg", True), ("egg", False), ("egg", True)},
    "nonveg": set(product(("veg", "egg", "nonveg"), (False, True))),
}


@pytest.mark.parametrize(
    ("diet", "veg_type", "jain"),
    list(product(ALLOWED, ("veg", "egg", "nonveg"), (False, True))),
)
def test_diet_matrix(diet: str, veg_type: str, jain: bool) -> None:
    verdict = dish_allowed(FakeUser(diet=diet), FakeDish(veg_type=veg_type, jain_friendly=jain))
    if (veg_type, jain) in ALLOWED[diet]:
        assert verdict.ok
    else:
        assert not verdict.ok
        assert verdict.code == ErrorCode.DIET_CONFLICT
        assert verdict.details["diet"] == diet
        assert verdict.details["dish_veg_type"] == veg_type


def test_unknown_diet_allows_nothing() -> None:
    assert dish_allowed(FakeUser(diet="vegan"), FakeDish()).code == ErrorCode.DIET_CONFLICT


@pytest.mark.parametrize("allergen", KNOWN_ALLERGENS)
def test_each_allergen_blocks_a_dish_that_carries_it(allergen: str) -> None:
    dish = FakeDish(allergens=[allergen])
    verdict = dish_allowed(FakeUser(allergens=[allergen]), dish)
    assert verdict.code == ErrorCode.ALLERGEN_CONFLICT
    assert verdict.details["allergens"] == [allergen]
    # ...and the same user is fine with a dish that doesn't carry it.
    assert dish_allowed(FakeUser(allergens=[allergen]), FakeDish()).ok


@pytest.mark.parametrize("allergen", [a for a in KNOWN_ALLERGENS if a != "peanut"])
def test_other_allergens_do_not_block_a_peanut_user(allergen: str) -> None:
    assert dish_allowed(FakeUser(allergens=["peanut"]), FakeDish(allergens=[allergen])).ok


def test_egg_allergy_blocks_egg_veg_type_even_if_the_tag_is_missing() -> None:
    dish = FakeDish(veg_type="egg", allergens=[])  # inconsistent data on purpose
    verdict = dish_allowed(FakeUser(diet="nonveg", allergens=["egg"]), dish)
    assert verdict.code == ErrorCode.ALLERGEN_CONFLICT
    assert verdict.details["allergens"] == ["egg"]


def test_egg_allergy_allows_veg_and_nonveg_dishes_without_egg() -> None:
    user = FakeUser(allergens=["egg"])
    assert dish_allowed(user, FakeDish(veg_type="veg")).ok
    assert dish_allowed(user, FakeDish(veg_type="nonveg", allergens=["dairy"])).ok


def test_user_allergens_are_normalised_before_comparing() -> None:
    assert dish_allowed(FakeUser(allergens=["Peanuts"]), FakeDish(allergens=["peanut"])).code == ErrorCode.ALLERGEN_CONFLICT
    assert dish_allowed(FakeUser(allergens=["prawns"]), FakeDish(allergens=["shellfish"])).code == ErrorCode.ALLERGEN_CONFLICT
    assert dish_allowed(FakeUser(allergens=["milk"]), FakeDish(allergens=["dairy"])).code == ErrorCode.ALLERGEN_CONFLICT
    # "nuts" means peanut and tree_nut (DATASET_NOTES)
    assert dish_allowed(FakeUser(allergens=["nuts"]), FakeDish(allergens=["tree_nut"])).code == ErrorCode.ALLERGEN_CONFLICT


def test_several_allergens_are_all_named() -> None:
    dish = FakeDish(allergens=["dairy", "gluten", "soy"])
    verdict = dish_allowed(FakeUser(allergens=["soy", "dairy", "peanut"]), dish)
    assert verdict.details["allergens"] == ["soy", "dairy"]


def test_allergen_is_reported_before_diet() -> None:
    dish = FakeDish(veg_type="nonveg", allergens=["shellfish"])
    verdict = dish_allowed(FakeUser(diet="veg", allergens=["shellfish"]), dish)
    assert verdict.code == ErrorCode.ALLERGEN_CONFLICT


def test_raise_if_blocked_raises_the_typed_error_and_ok_does_not() -> None:
    dish_allowed(FakeUser(), FakeDish()).raise_if_blocked()
    with pytest.raises(DomainError) as exc:
        dish_allowed(FakeUser(diet="veg"), FakeDish(veg_type="nonveg")).raise_if_blocked()
    assert exc.value.code == ErrorCode.DIET_CONFLICT
    assert exc.value.to_dict()["details"]["diet"] == "veg"


def test_restaurant_orderable_follows_is_open_only() -> None:
    assert restaurant_orderable(FakeRestaurant(is_open=True)).ok
    closed = restaurant_orderable(FakeRestaurant(is_open=False))
    assert closed.code == ErrorCode.RESTAURANT_CLOSED
    assert closed.details["restaurant_id"] == "R999"


def test_real_dataset_diet_rules_hold_for_every_dish(seeded_db: Session) -> None:
    """Sanity check on the seeded data: each diet allows what DATASET_NOTES says it should."""
    from sqlalchemy import select

    from app.models import Dish

    for dish in seeded_db.scalars(select(Dish)):
        if dish.veg_type == "veg":
            assert dish_allowed(FakeUser(diet="veg"), dish).ok
        if dish.jain_friendly:
            assert dish_allowed(FakeUser(diet="jain"), dish).ok
        if dish.veg_type == "nonveg":
            assert not dish_allowed(FakeUser(diet="eggetarian"), dish).ok
