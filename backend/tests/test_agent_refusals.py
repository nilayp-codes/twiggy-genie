"""A reply that says something is not allowed, not possible or limited, when no tool returned that error
(D-42). A model did this to "20 kar do" without calling anything."""

import pytest

from app.agent import grounding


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
