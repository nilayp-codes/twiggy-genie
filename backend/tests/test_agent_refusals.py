"""A reply that says something is not allowed, not possible or limited, when no tool returned that error
(D-42). A model did this to "20 kar do" without calling anything."""

from typing import Any

import pytest

from app.agent import grounding, reading, render
from app.agent.mcp_client import ToolResult
from tests.agent_fakes import call, say
from tests.test_agent_loop import Rig

pytestmark = pytest.mark.anyio


# ---- "that is not allowed" ----------------------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        "Itni quantity allowed nahi hai.", "Maximum quantity limit ki wajah se main ise 20 nahi kar sakta.",
        "Sorry, that quantity is not allowed.", "I can't add that many.", "There is a maximum order limit.",
        "You can only order up to 10 of it.", "20 plates possible nahi hai.", "इतनी मात्रा की अनुमति नहीं है।",
        "ज़्यादा से ज़्यादा 10 ही हो सकते हैं।", "I cannot change the quantity to 20.",
    ],
)  # fmt: skip
def test_a_made_up_refusal_is_found(text: str) -> None:
    assert grounding.false_refusals(text, set()) == [text]


@pytest.mark.parametrize(
    "text",
    [
        "I cannot change your delivery address.", "Delivery in 10 minutes is not possible.",
        "That restaurant is closed, so ordering is not possible.", "Aapko peanut allergy hai, isliye yeh allowed nahi hai.",
        "I cannot place it without your yes.", "You can have up to 50 of one dish.", "I could not find that dish.",
        "That is over your budget limit.", "Is order ko cancel karna possible nahi hai.",
    ],
)  # fmt: skip
def test_a_real_refusal_is_left_alone(text: str) -> None:
    assert grounding.false_refusals(text, set()) == []


def test_an_error_from_a_tool_explains_the_refusal() -> None:
    assert grounding.false_refusals("I cannot add that to your cart.", {"DIET_CONFLICT"}) == []
    assert grounding.false_refusals("There is a quantity limit.", {"INVALID_QUANTITY"}) == []
    assert grounding.false_refusals("There is a quantity limit.", {"TOOL_TIMEOUT"}) == ["There is a quantity limit."]


# ---- true refusals: "you cannot order that" after a lookup that found nothing --------------------


@pytest.mark.parametrize(
    "text",
    [
        "Dosa Cafe 21 is in Delhi, so you cannot order from there.",
        "I cannot find Pizza Palace 99, so I cannot order from it.",
        "Spice House 7 se order possible nahi hai.",
        "Dosa Cafe 21 दिल्ली में है, इसलिए वहाँ से ऑर्डर नहीं हो सकता।",
        "D0010 is not sold there, so I cannot add it.",
        "I cannot add a dish over Rs 300 to your cart.",
    ],
)  # fmt: skip
def test_a_number_in_a_name_an_id_or_a_price_is_not_an_amount(text: str) -> None:
    assert grounding.false_refusals(text, set(), nothing_there=True) == []


@pytest.mark.parametrize(
    "text",
    [
        "I cannot add 20 plates.", "I cannot change it to 20.", "Dosa Cafe 21 se 20 plates possible nahi hai.",
        "Main itni quantity add nahi kar sakta, ye possible nahi hai.", "20 प्लेट नहीं हो सकती।",
        "Itni quantity allowed nahi hai.", "That is not allowed.", "I cannot do it, it is not allowed.",
        "इसकी अनुमति नहीं है।", "You can only order up to 10 of it.",
    ],
)  # fmt: skip
def test_an_amount_or_not_allowed_is_caught_even_when_nothing_was_there(text: str) -> None:
    assert grounding.false_refusals(text, set(), nothing_there=True) == [text]


def test_a_cannot_with_no_amount_is_still_caught_when_something_was_there() -> None:
    assert grounding.false_refusals("I cannot add that to your cart.", set()) == ["I cannot add that to your cart."]
    assert grounding.false_refusals("I cannot add that to your cart.", set(), nothing_there=True) == []


def lookup(*, other_city: str | None = None) -> ToolResult:
    elsewhere = [{"name": "Dosa Cafe 21", "city": other_city}] if other_city else []
    return ToolResult.success({"query": "x", "exact": [], "similar": [], "other_city_matches": elsewhere})


NOTHING = ToolResult.success({"total_matches": 0, "restaurants": [], "hidden_count": 0, "hidden_reasons": []})
BY_NAME = ("find_restaurant", {"name": "Dosa Cafe 21"})
BY_DISH = ("search_restaurants", {"query": "sushi"})

TRUE_REFUSALS: list[tuple[str, tuple[str, dict[str, Any]], ToolResult, str]] = [
    # another city
    ("order from Dosa Cafe 21", BY_NAME, lookup(other_city="Delhi"), "Dosa Cafe 21 is in Delhi, so you cannot order from there."),
    ("Dosa Cafe 21 se order karo", BY_NAME, lookup(other_city="Delhi"), "Dosa Cafe 21 Delhi mein hai, isliye wahan se order possible nahi hai."),
    ("Dosa Cafe 21 से ऑर्डर करो", BY_NAME, lookup(other_city="Delhi"), "Dosa Cafe 21 दिल्ली में है, इसलिए वहाँ से ऑर्डर नहीं हो सकता।"),
    # no such restaurant
    ("order from Pizza Palace 99", BY_NAME, lookup(), "There is no Pizza Palace 99 here, so I cannot order from it."),
    ("Pizza Palace 99 se order karo", BY_NAME, lookup(), "Pizza Palace 99 nahi mila, isliye wahan se order possible nahi hai."),
    ("Pizza Palace 99 से ऑर्डर करो", BY_NAME, lookup(), "Pizza Palace 99 नहीं मिला, इसलिए वहाँ से ऑर्डर नहीं हो सकता।"),
    # a dish nobody sells
    ("order sushi", BY_DISH, NOTHING, "No restaurant here sells sushi, so I cannot add it to your cart."),
    ("sushi order karo", BY_DISH, NOTHING, "Yahan sushi nahi milta, isliye order possible nahi hai."),
    ("सुशी ऑर्डर करो", BY_DISH, NOTHING, "यहाँ सुशी नहीं मिलती, इसलिए ऑर्डर नहीं हो सकता।"),
]  # fmt: skip


@pytest.mark.parametrize("message, tool, result, reply", TRUE_REFUSALS)
async def test_a_true_refusal_reaches_the_user_as_written(
    message: str, tool: tuple[str, dict[str, Any]], result: ToolResult, reply: str
) -> None:
    rig = Rig(call(tool), say(reply))
    rig.shop.qty = 1  # food in the cart: it is the lookup that makes the refusal true
    rig.shop.force[tool[0]] = result
    turn = await rig.say(message)
    assert turn.text == reply and len(rig.llm.calls) == 2  # no rewrite was asked for


async def test_with_an_empty_cart_a_cannot_without_an_amount_passes() -> None:
    rig = Rig(say("You cannot order from a restaurant in another city."))
    turn = await rig.say("order from there anyway please")
    assert turn.text == "You cannot order from a restaurant in another city." and len(rig.llm.calls) == 1


@pytest.mark.parametrize(
    "message, reply",
    [
        ("20 kar do", "Itni quantity allowed nahi hai."),
        ("add 20 plates", "I cannot add 20 plates."),
        ("20 प्लेट कर दो", "20 प्लेट नहीं हो सकती।"),
    ],
)  # fmt: skip
@pytest.mark.parametrize("searched", [False, True])
async def test_a_made_up_limit_is_still_caught_with_nothing_there(message: str, reply: str, searched: bool) -> None:
    steps = [call(BY_DISH)] if searched else []
    rig = Rig(*steps, say(reply), say(reply))  # an empty cart, and after an empty search
    rig.shop.force["search_restaurants"] = NOTHING
    turn = await rig.say(message)
    assert len(rig.llm.calls) == len(steps) + 2  # one rewrite was asked for
    assert turn.text == render.say("cart_unchanged", reading.detect_language(message) or "en")


async def test_a_question_that_asked_for_no_change_is_not_told_the_cart_is_unchanged() -> None:
    rig = Rig(say("Itni quantity allowed nahi hai. Aur kuch chahiye?"), say("Itni quantity allowed nahi hai. Aur kuch chahiye?"))
    turn = await rig.say("kya hua bhai")
    assert turn.text == "Aur kuch chahiye?"


async def test_and_a_reply_that_was_only_the_claim_is_never_left_empty() -> None:
    rig = Rig(say("That is not allowed."), say("That is not allowed."))
    turn = await rig.say("why is that")
    assert turn.text == render.say("what_food")


@pytest.mark.parametrize(
    "message, asked",
    [
        ("20 kar do", True), ("add a lassi", True), ("order from Dosa Cafe 21", True), ("2 plates chahiye", True),
        ("इसे हटा दो", True), ("make it two", True), ("why is that", False), ("kya hua bhai", False),
        ("you pick the best one", False), ("is it open?", False),
    ],
)  # fmt: skip
def test_which_messages_ask_for_a_cart_change(message: str, asked: bool) -> None:
    assert reading.asks_change(message.lower()) is asked


# ---- the rewrite must not show through ----------------------------------------------------------


@pytest.mark.parametrize(
    "problem",
    [
        grounding.Problem(false_refusals=("x",)), grounding.Problem(false_actions=("x",)),
        grounding.Problem(unknown_ids=frozenset({"D9999"})), grounding.Problem(false_claims=("x",)),
        grounding.Problem(stray_script=("x",)), grounding.Problem(long_list=True), grounding.Problem(vague_offer=True),
        grounding.Problem(degenerate=True),
    ],
)  # fmt: skip
def test_every_correction_note_says_the_draft_was_never_seen(problem: grounding.Problem) -> None:
    note = grounding.correction_note(problem)
    assert note.startswith(grounding.NOTE_HEAD) and note.endswith(grounding.UNSEEN_DRAFT)
    assert note.count(grounding.NOTE_HEAD) == 1
