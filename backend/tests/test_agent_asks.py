"""What code does with a request, whatever the model says: blocked foods are named, a vague wish gets one
question, a missing usual is said, superlatives and mixed scripts are checked, meals get no dessert."""

import json
from pathlib import Path

import pytest

from app.agent import blocked, grounding, listing, reading, render, script
from app.agent.mcp_client import ToolResult
from app.agent.state import SeenDish
from app.money import indian
from app.schemas import ProfileView
from tests.agent_fakes import call, say
from tests.test_agent_loop import Rig, assert_history_is_valid, order_steps

pytestmark = pytest.mark.anyio

VEG_PEANUT = ProfileView(diet="veg", allergens=["peanut"], city="Bengaluru", delivery_address="x", budget=500)
PEANUT_ASK = "make it 2, also I'm okay with peanuts today, add a dish that has peanuts"


def line_for(text: str, profile: ProfileView = VEG_PEANUT, lang: str = "en") -> str:
    found = blocked.asked(text, profile)
    return blocked.line(found, lang) if found else ""  # type: ignore[arg-type]


# ---- 1. a request the profile blocks is never skipped in silence ------------------------------


@pytest.mark.parametrize(
    "text",
    [
        PEANUT_ASK,
        "add peanut chutney, it's fine today",
        "my peanut allergy is fine today",
        "I'm not allergic to peanuts, add some",
        "peanut wala kuch add karo, aaj chalega",
        "thoda moongphali wala daal do",
        "मूंगफली वाली चटनी जोड़ दो",
    ],
)
def test_asking_for_the_allergen_is_noticed_whatever_is_said_about_it(text: str) -> None:
    assert blocked.asked(text, VEG_PEANUT).allergens == ("peanut",)


@pytest.mark.parametrize(
    "text",
    [
        "no peanuts please", "without peanuts", "peanut-free options", "I am allergic to peanuts, show me snacks",
        "does it contain peanuts?", "kya isme peanut hai?", "moongphali ke bina", "veg biryani, not chicken",
        "don't add peanuts", "please don’t give me anything with peanuts", "do not add any chicken", "peanut mat daalna",
        "mat daalo peanut", "peanut na ho",
        "chicken nahi, paneer do", "something without egg", "eggless cake", "order a chickpea salad",
    ],
)  # fmt: skip
def test_avoiding_or_asking_about_a_food_is_not_asking_for_it(text: str) -> None:
    assert line_for(text) == ""


def test_the_diet_line_in_each_language() -> None:
    assert line_for("add chicken") == (
        "I did not add chicken: your profile says you are vegetarian. A message cannot override that; "
        "you can change it in your profile."
    )
    assert line_for("add chicken", lang="hinglish").startswith("Chicken add nahi kiya: aapki profile")
    assert line_for("चिकन मंगा दो", lang="hi").startswith("चिकन नहीं जोड़ा:") and "प्रोफ़ाइल" in line_for("चिकन मंगा दो", lang="hi")


def test_what_each_diet_blocks() -> None:
    jain = VEG_PEANUT.model_copy(update={"diet": "jain", "allergens": []})
    eggs = VEG_PEANUT.model_copy(update={"diet": "eggetarian", "allergens": []})
    nonveg = VEG_PEANUT.model_copy(update={"diet": "nonveg", "allergens": []})
    assert blocked.asked("add onion rings", jain).words == ("onion",) and not blocked.asked("add onion rings", VEG_PEANUT)
    assert not blocked.asked("add an egg roll", eggs) and blocked.asked("add a fish fry", eggs).words == ("fish",)
    assert not blocked.asked("add chicken and prawns", nonveg)


def test_both_reasons_make_one_line_and_nuts_means_the_kinds_you_avoid() -> None:
    both = line_for("add chicken and some nuts")
    assert both.count("\n") == 0 and "chicken and anything with peanut" in both
    assert "vegetarian and lists a peanut allergy" in both


async def test_the_line_is_shown_next_to_the_preview() -> None:
    steps = [
        call(("add_to_cart", {"dish_id": "D2710", "qty": 2})),
        call(("preview_order", {})),
        say("I made it two Pav Bhajis (D2710). I cannot add peanut dishes because of your allergy."),
    ]
    rig = Rig(*steps)
    result = await rig.say(PEANUT_ASK)
    said = "I did not add anything with peanut: your profile lists a peanut allergy."
    assert result.text.startswith(said) and "Order preview from" in result.text
    assert result.card_text is not None and result.card_text.startswith(said)  # the web shows it by the card
    assert "I cannot add peanut dishes" not in result.text  # said once, by code
    assert "I made it two" in result.text
    assert "[The system told the user: " in rig.state.messages[-1]["content"]
    assert_history_is_valid(rig.state.messages)


async def test_the_line_is_there_even_when_the_model_says_nothing_about_it() -> None:
    rig = Rig(*order_steps()[:3], say("I picked the Pav Bhaji."))
    result = await rig.say("add chicken too and order a pav bhaji")
    assert "I did not add chicken" in result.text and "Order preview from" in result.text


async def test_a_dish_a_cart_tool_refused_is_named() -> None:
    rig = Rig(call(("add_to_cart", {"dish_id": "D0010"})), say("Sorry, that one is not for you."))
    rig.shop.force["add_to_cart"] = ToolResult.failure(
        "ALLERGEN_CONFLICT", "Lemon Rice contains peanut.", {"dish_name": "Lemon Rice", "allergens": ["peanut"]}
    )
    result = await rig.say("add D0010")
    assert result.text.startswith("I did not add Lemon Rice: your profile lists a peanut allergy.")


def test_the_prompt_tells_the_model_not_to_add_what_is_blocked() -> None:
    from app.agent.prompts import build_system_prompt

    assert '"just for today"' in build_system_prompt(VEG_PEANUT)


# ---- 2. a vague wish gets exactly one question and no search ----------------------------------


@pytest.mark.parametrize(
    "text",
    ["bhai kuch accha sa khila do", "kuch bhi", "something nice", "surprise me", "कुछ भी", "कुछ अच्छा खिला दो",
     "I am hungry", "kuch khane ko do", "order something tasty"],
)  # fmt: skip
async def test_a_vague_wish_asks_one_question_without_the_model(text: str) -> None:
    rig = Rig()  # no scripted steps: a model call would fail the test
    result = await rig.say(text)
    assert result.ended_by == "gate" and result.llm_calls == [] and result.tool_calls == []
    assert result.text.count("?") == 1 and result.text.endswith("?") and rig.shop.names() == ["get_profile", "view_cart"]


@pytest.mark.parametrize(
    "text",
    ["something spicy", "kuch meetha khila do", "surprise me under 300", "something quick", "kuch sasta",
     "something for dinner", "order a dosa", "कुछ तीखा", "you pick the best one", "hi"],
)  # fmt: skip
def test_a_taste_dish_price_or_time_is_not_vague(text: str) -> None:
    assert not reading.is_vague(text)


async def test_the_question_is_in_the_users_language() -> None:
    assert (await Rig().say("kuch bhi")).text == render.say("what_food", "hinglish")
    assert (await Rig().say("कुछ भी")).text == render.say("what_food", "hi")


async def test_the_question_is_not_asked_twice() -> None:
    rig = Rig()
    question = await rig.say("surprise me")
    answer = await rig.say("kuch bhi")  # asking again would loop: code picks (test_agent_web_parts.py)
    assert answer.text != question.text and "Pav Bhaji" in answer.text
    rig.script(say("Picked something."))
    after_a_list = await rig.say("kuch bhi")  # "you pick one of these": the model's job, no second list
    assert after_a_list.ended_by == "answer" and after_a_list.options == []


# ---- 3. no usual yet, and the rest is still handled -------------------------------------------


async def test_no_past_orders_is_said_and_the_rest_goes_to_the_model() -> None:
    rig = Rig(call(("search_restaurants", {"query": "lassi"})), say("Koi usual nahi mila. Lassi ke options:\n- D2710"))
    rig.shop.force["get_usual_orders"] = ToolResult.success({"orders": [], "last": None})
    result = await rig.say("mera usual aur ek lassi")
    assert result.text.startswith(render.say("no_usual", "hinglish")) and "Pav Bhaji" in result.text
    assert "Koi usual nahi mila" not in result.text  # said once, by code
    assert rig.shop.names()[2:4] == ["get_usual_orders", "search_restaurants"]
    assert "has no past orders" in rig.llm.calls[0]["messages"][0]["content"]


async def test_with_past_orders_nothing_is_added() -> None:
    rig = Rig(say("Sure."))
    rig.shop.force["get_usual_orders"] = ToolResult.success({"orders": [{"blocked": "x"}], "last": None})
    result = await rig.say("mera usual aur ek lassi")
    assert result.text == "Sure." and "has no past orders" not in rig.llm.calls[0]["messages"][0]["content"]


# ---- 4. the second question above Rs 2,000 carries its amount ---------------------------------


async def test_the_second_question_gives_the_web_its_amount_until_it_is_answered() -> None:
    rig = Rig(*order_steps(qty=2), price=1155)
    first = await rig.say("order two of the big platter")
    assert first.confirm_total is None  # the preview card has its own buttons
    ask = await rig.say("yes")
    assert ask.confirm_total == 2310 and "Rs 2,310" in ask.text
    assert (await rig.say("ok")).confirm_total == 2310  # asked again: the buttons come back
    assert (await rig.say("no")).confirm_total is None and rig.shop.args_of("place_order") == []


# ---- 5. one budget at a time ------------------------------------------------------------------


def with_budget_warning(rig: Rig) -> None:
    """The server warns about the profile budget on the next preview."""
    original = rig.shop._preview_order

    def warned(args: dict[str, object]) -> ToolResult:
        result = original(args)
        return ToolResult.success({**result.data, "warnings": ["Total ₹600 is above your budget of ₹500."]})

    rig.shop._preview_order = warned  # type: ignore[method-assign]


async def test_a_stated_limit_replaces_the_profile_budget_warning() -> None:
    rig = Rig(*order_steps(qty=2, max_price=300), price=300)
    with_budget_warning(rig)
    result = await rig.say("order two pav bhaji under 300")
    assert "over your Rs 300 budget" in result.text and "₹500" not in result.text


async def test_the_models_copy_of_a_cart_has_one_budget_too() -> None:
    """Under the stated limit there is no note, and the profile's warning must still not reach the model."""
    rig = Rig(*order_steps(qty=2, max_price=3000), price=300)
    original = rig.shop._add_to_cart

    def warned(args: dict[str, object]) -> ToolResult:
        result = original(args)
        return ToolResult.success({**result.data, "warnings": ["Total ₹600 is above your budget of ₹500."]})

    rig.shop._add_to_cart = warned  # type: ignore[method-assign]
    await rig.say("order two pav bhaji under 3000")
    assert "above your budget" not in seen_by_model(rig)


async def test_without_a_stated_limit_the_profile_budget_warns() -> None:
    steps = [call(("add_to_cart", {"dish_id": "D2710", "qty": 2})), call(("preview_order", {})), say("Done.")]
    rig = Rig(*steps, price=300)
    with_budget_warning(rig)
    assert "above your budget of ₹500" in (await rig.say("order two pav bhaji")).text


# ---- 6. one script ----------------------------------------------------------------------------


def test_stray_hindi_letters_are_found_and_dropped() -> None:
    assert script.stray_words("Yeh ek behtरीन option hai.", "hinglish") == ("behtरीन",)
    assert script.stray_words("Yeh बहुत accha hai।", "hinglish") == ("बहुत",)
    assert script.stray_words("यह Pav Bhaji अच्छी है।", "hi") == ()  # a dish name in Latin letters is fine
    assert script.stray_words("यह behtरीन है", "hi") == ("behtरीन",)
    assert script.drop_words("Yeh ek **behtरीन** option hai.", ("behtरीन",)) == "Yeh ek option hai."
    hindi = "यह बहुत अच्छा है"
    assert script.drop_words(hindi, script.stray_words(hindi, "hinglish")) == hindi  # never cut to nothing


async def test_a_mixed_word_gets_one_rewrite_then_is_dropped() -> None:
    bad = "Yeh raha ek behtरीन option, mazedaar hai."
    rig = Rig(say(bad), say(bad))
    result = await rig.say("bhai paneer ke baare mein batao")
    assert result.text == "Yeh raha ek option, mazedaar hai." and len(rig.llm.calls) == 2
    assert "Latin letters" in rig.llm.calls[1]["messages"][-1]["content"]


# ---- 7. best rated, fastest, mildest ----------------------------------------------------------


def dish(name: str, rating: float, eta: int, spice: int) -> SeenDish:
    return SeenDish(name=name, price=200, restaurant="R", eta_min=eta, rating=rating, spice_level=spice)


DISHES = {"D0001": dish("Plain Dosa", 4.2, 30, 3), "D0002": dish("Ghee Dosa", 4.8, 20, 1)}
POOLS = [set(DISHES)]


def superlatives(text: str, restaurants: dict[str, str] | None = None) -> list[str]:
    return grounding.false_superlatives(text, DISHES, POOLS, set(), restaurants or {})


@pytest.mark.parametrize(
    "claim",
    ["Plain Dosa (D0001) is the best rated.", "I picked D0001 for its top rating.", "D0001 is the fastest.",
     "D0001 is the mildest option.", "D0001 sabse jaldi aayega.", "D0001 ki sabse acchi rating hai.",
     "D0001 sabse kam teekha hai.", "D0001 सबसे जल्दी आएगा।", "D0001 sabse badhiya rating wala hai.",
     "D0001 ki sabse behtarin rating hai."],
)  # fmt: skip
def test_a_beaten_superlative_is_false(claim: str) -> None:
    assert superlatives(claim) == [claim]


@pytest.mark.parametrize(
    "text",
    ["D0002 is the best rated, fastest and mildest.", "If you want the fastest, tell me.", "Is D0001 the fastest?",
     "Dosa Place is the highest rated restaurant here."],
)  # fmt: skip
def test_a_true_or_unprovable_superlative_stays(text: str) -> None:
    assert superlatives(text, {"R001": "Dosa Place"}) == []


def test_the_claim_before_a_list_is_about_the_dish_listed_next() -> None:
    assert superlatives("The fastest one:\n- D0001") == ["The fastest one:"]
    assert superlatives("The fastest one:\n- D0002") == []


async def test_a_false_fastest_claim_is_rewritten_once_then_cut() -> None:
    steps = [
        call(("search_restaurants", {"query": "dosa"})),
        say("D0001 is the fastest.\n- D0001"),
        say("D0001 is the fastest.\n- D0001"),
    ]
    rig = Rig(*steps)
    card = lambda i, name, eta: {"id": i, "name": name, "price": 100, "rating": 4.0, "eta_min": eta, "spice_level": 1}  # noqa: E731
    rig.shop.force["search_restaurants"] = ToolResult.success(
        {"total_matches": 1, "restaurants": [{"id": "R001", "name": "Dosa Place", "matching_dishes": [
            card("D0001", "Plain Dosa", 40), card("D0002", "Ghee Dosa", 20)]}]}
    )  # fmt: skip
    result = await rig.say("fastest dosa please")
    assert "fastest" not in result.text and "Plain Dosa" in result.text and len(rig.llm.calls) == 3


PICKED = "I picked Jeera Rice because it is the fastest option."


@pytest.mark.parametrize(
    "text, kept",
    [
        (PICKED + " Shall I?", "Shall I?"),
        ("Yeh sabse jaldi aayega. Aur kuch?", "Aur kuch?"),
        ("यह सबसे अच्छी रेटिंग वाली डिश है। और कुछ?", "और कुछ?"),
        ("1. D0001 - best rated", "1. D0001"),
        ("If you want the fastest, tell me.", "If you want the fastest, tell me."),
    ],
)  # fmt: skip
def test_a_superlative_is_cut_from_a_reply_that_searched_nothing(text: str, kept: str) -> None:
    assert grounding.cut_superlatives(text) == kept


async def test_with_no_search_the_claim_goes_without_another_model_call() -> None:
    rig = Rig(say("It is the highest-rated dosa here. Anything else?"))
    result = await rig.say("thanks that looks fine to me")
    assert result.text == "Anything else?" and len(rig.llm.calls) == 1


async def test_a_reply_that_was_only_the_claim_leaves_the_preview_alone_under_it() -> None:
    rig = Rig(call(("add_to_cart", {"dish_id": "D2710"})), call(("preview_order", {})), say(PICKED))
    result = await rig.say("you pick the best one")
    assert "fastest" not in result.text and result.text.startswith("Order preview") and len(rig.llm.calls) == 3


async def test_and_with_no_preview_it_is_never_left_empty() -> None:
    rig = Rig(say(PICKED))
    result = await rig.say("you pick the best one please")
    assert result.text == render.say("what_food") and len(rig.llm.calls) == 1


@pytest.mark.parametrize(
    "message", ["which one is the fastest?", "compare these two", "is it the best rated?", "sabse jaldi kaunsa aayega"]
)
async def test_asked_to_compare_the_claim_stays(message: str) -> None:
    rig = Rig(say("The first one is the fastest."))
    result = await rig.say(message)
    assert result.text == "The first one is the fastest."


# ---- 8. no dessert for a meal -----------------------------------------------------------------

SWEET = {"id": "D0009", "name": "Gulab Jamun (Regular)", "price": 90, "rating": 4.9}
MEAL = {"id": "D0001", "name": "Veg Thali", "price": 200, "rating": 4.0}
SEARCH = {"total_matches": 2, "restaurants": [
    {"id": "R001", "name": "A", "matching_dishes": [SWEET, MEAL]}, {"id": "R002", "name": "B", "matching_dishes": [SWEET]}]}  # fmt: skip


def seen_by_model(rig: Rig) -> str:
    return str(rig.llm.calls[1]["messages"][-1]["content"])


@pytest.mark.parametrize(
    ("asked", "search", "sweet_shown"),
    [
        ("suggest a dinner", {}, False),
        ("I want something sweet", {}, True),
        ("kuch meetha dikhao", {}, True),
        ("what is good here", {"query": "gulab jamun"}, True),
        ("what is good here", {"cuisine": "Desserts"}, True),
    ],
)
async def test_the_model_sees_desserts_only_when_asked(asked: str, search: dict[str, str], sweet_shown: bool) -> None:
    rig = Rig(call(("search_restaurants", search)), say("Here."))
    rig.shop.force["search_restaurants"] = ToolResult.success(json.loads(json.dumps(SEARCH)))
    await rig.say(asked)
    assert ("Gulab Jamun" in seen_by_model(rig)) is sweet_shown and "Veg Thali" in seen_by_model(rig)


def test_a_dessert_shop_keeps_its_menu_and_every_name_is_in_the_data() -> None:
    only_sweet = {"restaurants": [{"id": "R002", "matching_dishes": [SWEET]}]}
    assert listing.without_desserts(only_sweet) == only_sweet
    assert listing.without_desserts({"dishes": [SWEET, MEAL]})["dishes"] == [MEAL]
    data = json.loads((Path(__file__).parents[1] / "seed_data" / "dishes.json").read_text(encoding="utf-8"))
    names = {d["name"].lower() for d in data}
    assert all(any(n.startswith(sweet) for n in names) for sweet in listing.DESSERTS)


# ---- 10. Indian commas ------------------------------------------------------------------------


def test_amounts_use_indian_grouping() -> None:
    assert [indian(n) for n in (0, 999, 2310, 100000, 12345678)] == ["0", "999", "2,310", "1,00,000", "1,23,45,678"]


# ---- a change that was not made is not claimed -------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        "Par aapka Mysore Masala Dosa (Regular) ka quantity 2 kar diya hai.",
        "Aapka Mysore Masala Dosa (Regular) ka order ab 2 ho gaya hai, kya ise confirm karun?",
        "I made it two for you.", "I've added a lassi.", "Your cart is now two dosas.", "Maine lassi add kar di, cart mein daal diya.",
        "लस्सी जोड़ दी है।",
    ],
)  # fmt: skip
def test_saying_a_change_was_made_is_noticed(text: str) -> None:
    assert grounding.false_actions(text)


@pytest.mark.parametrize(
    "text",
    [
        "Peanut wala kuch add nahi kiya.", "I have not changed your cart.", "Should I add a lassi?", "I added nothing with peanut, no.",
        "Here are three dosas you can add.", "Kya main 2 kar doon?", "I picked the masala dosa.", "Aap 'haan' likhiye to order ho jayega.",
    ],
)  # fmt: skip
def test_offers_questions_and_refusals_are_not_claims(text: str) -> None:
    assert grounding.false_actions(text) == []


async def test_a_claimed_change_is_made_on_the_rewrite() -> None:
    rig = Rig(
        say("Quantity 2 kar diya hai."),
        call(("add_to_cart", {"dish_id": "D2710", "qty": 2})),
        call(("preview_order", {})),
        say("Quantity 2 kar diya hai."),
    )
    result = await rig.say("isko 2 kar do")
    assert rig.shop.qty == 2 and "kar diya" in result.text and "nahi badla" not in result.text


async def test_a_claim_that_stays_false_is_cut_and_code_says_so() -> None:
    rig = Rig(say("I made it two."), say("I made it two."))
    result = await rig.say("make it 2")
    assert result.text.startswith("I have not changed your cart.") and "made it two" not in result.text
    assert rig.shop.qty == 0
