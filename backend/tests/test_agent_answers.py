"""What the user reads (genie-1.8), from a real user test: delivery time not prep time, three options
written by code, honest counts, allergens once, no ids, the user's language, "show" never orders,
no false "cheaper"."""

import json
import re
from typing import Any

import pytest
from sqlalchemy.orm import Session

from app.agent import gate, grounding, listing, reading, render
from app.agent.mcp_client import ToolResult
from app.agent.loop import CANCEL_MARKER, PREVIEW_MARKER
from app.agent.state import ConversationState, SeenDish
from app.agent.web_turn import chunks
from app.services.cart import add_to_cart
from app.services.catalog import get_menu, search_restaurants
from app.services.confirmation import preview_order
from app.services.eta import eta_min, haversine_km
from app.models import Restaurant
from evals.cases import load_intents, load_traps
from tests.agent_fakes import call, say
from tests.shop import D1, R1, T0, find_dish, new_user
from tests.test_agent_loop import Rig

pytestmark = pytest.mark.anyio

# (id, name, restaurant id, restaurant, price, prep, eta)
MENU = [
    ("D2118", "Veg Dum Biryani", "R036", "Sweet Kitchen 36", 286, 35, 66),
    ("D2200", "Paneer Biryani", "R036", "Sweet Kitchen 36", 341, 22, 53),
    ("D2301", "Veg Dum Biryani", "R040", "Spice Junction 40", 272, 41, 60),
    ("D2402", "Paneer Biryani (Large)", "R040", "Spice Junction 40", 341, 25, 44),
    ("D2503", "Paneer Biryani", "R041", "Dosa House 41", 399, 30, 50),
]
FACTS = {d: SeenDish(name=n, price=p, restaurant=r, eta_min=e) for d, n, _, r, p, _, e in MENU}


def biryani_search(total: int = 53) -> ToolResult:
    hits: dict[str, dict[str, Any]] = {}
    for dish_id, name, rid, rname, price, prep, eta in MENU:
        hit = hits.setdefault(rid, {"id": rid, "name": rname, "eta_min": 50, "matching_dishes": []})
        hit["matching_dishes"].append(
            {"id": dish_id, "name": name, "price": price, "prep_minutes": prep, "eta_min": eta, "allergens": ["tree_nut"], "rating": 4.5}
        )
    return ToolResult.success({"total_matches": len(hits), "total_dishes": total, "restaurants": list(hits.values())})


def rig_with(reply: str, *, total: int = 53, again: str | None = None) -> Rig:
    """A model that searches and then answers `reply` (and `again` if asked to rewrite)."""
    steps = [call(("search_restaurants", {"query": "biryani"})), say(reply)] + ([say(again)] if again else [])
    rig = Rig(*steps)
    rig.shop.force["search_restaurants"] = biryani_search(total)
    return rig


def state_with_facts() -> ConversationState:
    return ConversationState(dishes=dict(FACTS), restaurants={"R001": "Chaat Hub 1"})


def assert_no_ids(text: str) -> None:
    assert not re.search(r"\b[DR]\d{3,4}\b", text), text


# ---- 1. the wait is the delivery time, never the prep time ------------------------------------


def test_search_and_menu_give_a_delivery_time_per_dish(seeded_db: Session) -> None:
    user = new_user(seeded_db)
    hit = search_restaurants(seeded_db, user, query="dosa").restaurants[0]
    restaurant = seeded_db.get(Restaurant, hit.id)
    assert restaurant is not None
    km = haversine_km(user.lat, user.lng, restaurant.lat, restaurant.lng)
    for dish in [*hit.matching_dishes, *get_menu(seeded_db, user, hit.id).dishes]:
        assert dish.eta_min == eta_min(dish.prep_minutes, km) > dish.prep_minutes


async def test_the_model_never_reads_prep_minutes() -> None:
    rig = rig_with("I found some biryani.")
    await rig.say("biryani please")
    tool_message = next(m for m in rig.llm.calls[1]["messages"] if m["role"] == "tool")
    assert "prep_minutes" not in tool_message["content"] and '"eta_min": 66' in tool_message["content"]


# ---- 2 and 3. three option lines written by code, and an honest count -------------------------


async def test_options_are_written_from_the_tool_facts_three_at_most_with_the_total() -> None:
    reply = "Here are some biryanis:\n- D2118\n- D2301 - mildest of the lot\n- D2200\n- D2402\n- D2503"
    result = await rig_with(reply).say("biryani please")
    assert result.text.split("\n") == [
        "Here are some biryanis:",
        "1. Veg Dum Biryani, Sweet Kitchen 36 · Rs 286 · 66 min",
        "2. Veg Dum Biryani, Spice Junction 40 · Rs 272 · 60 min - mildest of the lot",
        "3. Paneer Biryani, Sweet Kitchen 36 · Rs 341 · 53 min",
        "",
        "Top 3 of 53 matching dishes. Tell me a price limit to narrow it down.",
    ]


async def test_the_history_keeps_ids_and_the_screen_does_not() -> None:
    rig = rig_with("- D2118\n- D2301")
    result = await rig.say("biryani please")
    assert_no_ids(result.text)
    kept = rig.state.messages[-1]["content"]
    assert "1. Veg Dum Biryani (D2118), Sweet Kitchen 36 · Rs 286 · 66 min" in kept and "(D2301)" in kept
    assert rig.state.shown_ids == ["D2118", "D2301"]


async def test_wrong_numbers_and_a_wrong_count_from_the_model_are_replaced() -> None:
    reply = "Top 5 of 60 options:\n1. Veg Dum Biryani (D2118), Sweet Kitchen 36 · Rs 199 · 35 min\n2. D2200 - ready in 22 min"
    result = await rig_with(reply).say("biryani please")
    assert "Rs 286 · 66 min" in result.text and "Rs 199" not in result.text
    assert "35 min" not in result.text and "22 min" not in result.text and "60" not in result.text.split("Top")[0]
    assert "of 60" not in result.text and "Top 2 of 53" in result.text


async def test_no_count_when_everything_that_matched_is_shown() -> None:
    result = await rig_with("- D2118\n- D2301", total=2).say("biryani please")
    assert "Top" not in result.text


@pytest.mark.parametrize(
    "message, words",
    [("biryani dikhao", "53 matching dishes mein se top 1"), ("बिरयानी दिखाओ", "53 मिलती-जुलती डिश में से टॉप 1")],
)
async def test_the_count_line_follows_the_language(message: str, words: str) -> None:
    result = await rig_with("- D2118").say(message)
    assert words in result.text


def test_the_same_dish_name_is_told_apart_and_true_duplicates_are_listed_once() -> None:
    st = state_with_facts()
    st.dishes["D2999"] = FACTS["D2118"].model_copy()
    text, listed = listing.format_options("- D2118\n- D2999\n- D2301", st)
    assert listed == ["D2118", "D2301"]
    assert "Sweet Kitchen 36 · Rs 286" in text and "Spice Junction 40 · Rs 272" in text


def test_a_sentence_that_mentions_a_dish_is_not_turned_into_an_option_line() -> None:
    st = state_with_facts()
    for sentence in ("D2118 is the highest rated one.", "I picked Veg Dum Biryani (D2118) because it is rated 4.5."):
        assert listing.format_options(sentence, st) == (sentence, [])


async def test_search_counts_matching_dishes_not_only_restaurants_or_the_ones_listed(seeded_db: Session) -> None:
    user = new_user(seeded_db)
    small = search_restaurants(seeded_db, user, query="dosa", limit=1)
    everything = search_restaurants(seeded_db, user, query="dosa", limit=50)
    listed = sum(len(h.matching_dishes) for h in small.restaurants)
    assert small.total_dishes == everything.total_dishes > listed and small.total_dishes > small.total_matches


@pytest.mark.parametrize("message", ["Aur details chahiye on biryani", "tell me more about the biryani"])
async def test_asked_for_details_code_writes_rating_and_spice(message: str) -> None:
    rig = rig_with("- D2118 - rated 9.9, very spicy")
    hits = biryani_search()
    hits.data["restaurants"][0]["matching_dishes"][0]["spice_level"] = 0
    rig.shop.force["search_restaurants"] = ToolResult.success(hits.data)
    result = await rig.say(message)
    assert "Veg Dum Biryani, Sweet Kitchen 36 · Rs 286 · 66 min · rated 4.5 · spice 0/5" in result.text
    assert "9.9" not in result.text


async def test_without_that_the_line_has_no_rating_or_spice() -> None:
    result = await rig_with("- D2118").say("biryani dikhao")
    assert "rated" not in result.text and "spice 0" not in result.text


@pytest.mark.parametrize(
    "message, question",
    [
        ("order 10 biryanis for the office", "Which one should I order? Reply with its number."),
        ("Mujhe biryani khaana hai", "Kaunsa order karoon? Uska number likhiye."),
        ("get me a light lunch", "Which one should I order? Reply with its number."),
        ("बिरयानी मंगा दो", "कौन सा ऑर्डर करूँ? उसका नंबर लिखें।"),
    ],
)
async def test_an_order_answered_by_a_list_ends_with_a_question(message: str, question: str) -> None:
    result = await rig_with("- D2118\n- D2301").say(message)
    assert result.text.endswith(question)


@pytest.mark.parametrize(
    "message, reply",
    [("biryani dikhao", "- D2118"), ("order biryani", "- D2118\nWhich one do you like?"), ("order biryani", "I found none.")],
)
async def test_no_question_for_looking_or_when_one_is_already_there(message: str, reply: str) -> None:
    result = await rig_with(reply).say(message)
    assert "Which one should I order" not in result.text and "Kaunsa order" not in result.text


async def test_with_the_order_question_the_count_line_asks_nothing() -> None:
    result = await rig_with("- D2118").say("order biryani")
    assert "Top 1 of 53 matching dishes.\n\nWhich one should I order?" in result.text and "narrow" not in result.text


def _no_chinese(hidden: int = 0) -> ToolResult:
    return ToolResult.success({"total_matches": 0, "total_dishes": 0, "restaurants": [], "hidden_count": hidden})


def _chinese_rig(reply: str, *, hidden: int = 0, **args: Any) -> Rig:
    rig = Rig(
        call(("search_restaurants", {"cuisine": "chinese", **args})), call(("search_restaurants", {"limit": 3})), say(reply)
    )
    rig.shop.force["search_restaurants"] = _no_chinese(hidden)
    inner = rig.shop.call_tool

    async def then_biryani(name: str, arguments: dict[str, Any]) -> ToolResult:
        if name == "search_restaurants" and "cuisine" not in arguments:
            return biryani_search()
        return await inner(name, arguments)

    rig.shop.call_tool = then_biryani  # type: ignore[method-assign]
    return rig


async def test_a_cuisine_the_city_lacks_is_said_when_the_model_only_offers_others() -> None:
    result = await _chinese_rig("Here are some options instead:\n- D2118").say("chinese food please")
    assert result.text.startswith("I found no Chinese food in Bengaluru.\nHere are some options instead:")


@pytest.mark.parametrize(
    "reply, message, hidden, args",
    [
        ("No Chinese here.\n- D2118", "chinese food please", 0, {}),  # the model already says it
        ("- D2118", "something tasty", 0, {}),  # the user never named it
        ("- D2118", "chinese food please", 12, {}),  # it exists, but not for this user
        ("- D2118", "chinese food under 100", 0, {"max_price": 100}),  # the price may be why
    ],
)
async def test_nothing_is_claimed_when_the_city_may_have_it(reply: str, message: str, hidden: int, args: dict[str, Any]) -> None:
    result = await _chinese_rig(reply, hidden=hidden, **args).say(message)
    assert "I found no Chinese food" not in result.text


# ---- lists the model writes in another shape ---------------------------------------------------

TABLE = """Here they are:

| Dish | Restaurant | Price (Rs) |
|---|---|---|
| Veg Dum Biryani | Sweet Kitchen 36 | 199 |
| Paneer Biryani | Sweet Kitchen 36 | 199 |
| Veg Dum Biryani | Spice Junction 40 | 199 |
| Paneer Biryani (Large) | Spice Junction 40 | 199 |
| Paneer Biryani | Dosa House 41 | 199 |"""
NAMES_ONLY = """Here they are:
- **Veg Dum Biryani** - Sweet Kitchen 36 - Rs 199
- Paneer Biryani, Sweet Kitchen 36, Rs 199
- Veg Dum Biryani (Spice Junction 40): Rs 199
- Paneer Biryani (Large) - ₹199
- Paneer Biryani, Dosa House 41 - 199 rupees"""
COMMA_LIST = (
    "Here they are:\nWe have Veg Dum Biryani (D2118) for Rs 199, Paneer Biryani (D2200) for Rs 199, "
    "Veg Dum Biryani from Spice Junction 40 for Rs 199 and Paneer Biryani (Large) for Rs 199."
)
NUMBERED_PROSE = """Here they are:
1. **Veg Dum Biryani**
   Price: Rs 199
2. **Paneer Biryani**
   Price: Rs 199
3. **Paneer Biryani (Large)**
   Price: Rs 199
4. **Veg Dum Biryani** from Spice Junction 40
   Price: Rs 199"""


def priced_dishes(text: str) -> list[str]:
    return [line for line in text.splitlines() if re.search(r"Rs \d", line)]


@pytest.mark.parametrize("reply", [TABLE, NAMES_ONLY, COMMA_LIST, NUMBERED_PROSE], ids=["table", "names", "commas", "blocks"])
async def test_a_list_in_another_shape_never_shows_more_than_three_model_prices(reply: str) -> None:
    result = await rig_with(reply, again=reply).say("biryani please")
    assert "199" not in result.text and "|" not in result.text and "**" not in result.text
    assert 1 <= len(priced_dishes(result.text)) <= 3 and result.text.startswith("Here they are:")


async def test_a_comma_list_gets_the_one_rewrite_and_the_rewrite_is_used() -> None:
    rig = rig_with(COMMA_LIST, again="- D2118\n- D2301")
    result = await rig.say("biryani please")
    assert "no comma list" not in result.text and "more than 3 dishes" in rig.llm.calls[2]["messages"][-1]["content"]
    assert result.text.split("\n")[0] == "1. Veg Dum Biryani, Sweet Kitchen 36 · Rs 286 · 66 min"


def test_the_rebuilt_list_is_the_first_three_dishes_named() -> None:
    st = state_with_facts()
    assert listing.too_many(COMMA_LIST, st, set())
    assert listing.as_option_lines(COMMA_LIST, st, set()) == "Here they are:\n- D2118\n- D2200\n- D2301"


def test_name_only_lines_are_written_by_code_from_the_right_restaurant() -> None:
    text, listed = listing.format_options(NAMES_ONLY, state_with_facts())
    assert listed == ["D2118", "D2200", "D2301"]
    assert "Veg Dum Biryani (D2301), Spice Junction 40 · Rs 272 · 60 min" in text


@pytest.mark.parametrize(
    "text",
    [
        "Veg Dum Biryani (D2118) is Rs 286 and Paneer Biryani (D2200) is Rs 341.",  # two
        "I have Veg Dum Biryani, Paneer Biryani and Paneer Biryani (Large). The first is Rs 286.",  # one price
        "- D2118\n- D2200\n- D2301\nPaneer Biryani (D2200) is Rs 341, still within your Rs 500.",  # already listed
        "Your budget of Rs 500 covers any of these.",
    ],
)
def test_short_mentions_are_not_a_long_list(text: str) -> None:
    assert not listing.too_many(text, state_with_facts(), set())


@pytest.mark.parametrize("line", ["- Veg Dum Biryani x2 - Rs 572", "- Veg Dum Biryani, qty 2, Rs 572"])
def test_a_cart_line_keeps_its_quantity_and_total(line: str) -> None:
    assert listing.format_options(line, state_with_facts()) == (line, [])


def test_a_cart_read_back_is_not_a_list_of_options() -> None:
    st = state_with_facts()
    cart = "Your cart: 1 x Veg Dum Biryani Rs 286, 1 x Paneer Biryani Rs 341, 1 x Paneer Biryani (Large) Rs 341, 1 x Veg Dum Biryani Rs 272."
    assert listing.too_many(cart, st, set()) and not listing.too_many(cart, st, {"D2118", "D2200", "D2402", "D2301"})


# ---- 4. allergens: not in options, once in the preview ----------------------------------------


def test_option_reasons_drop_allergens_unless_the_user_asked() -> None:
    st = state_with_facts()
    assert "tree" not in listing.format_options("- D2118 - contains tree nuts", st)[0]
    assert "tree" in listing.format_options("- D2118 - contains tree nuts", st, allergens_asked=True)[0]
    assert reading.asks_allergens("isme nuts hai kya") and not reading.asks_allergens("biryani dikhao")


def test_the_preview_lists_its_allergens_once_from_the_dishes(seeded_db: Session) -> None:
    user = new_user(seeded_db)
    nutty = find_dish(seeded_db, R1, allergen="peanut")
    add_to_cart(seeded_db, user, D1, now=T0)
    add_to_cart(seeded_db, user, nutty.id, now=T0)
    preview = preview_order(seeded_db, user, now=T0)
    assert preview.allergens == sorted(set(nutty.allergens))
    text = render.render_preview(preview, [])
    assert text.count("Contains:") == 1 and "peanut" in text
    assert_no_ids(text)


def test_allergen_tags_are_written_in_words() -> None:
    assert render.allergen_line(["dairy", "tree_nut"]) == "Contains: dairy, tree nuts"
    assert render.allergen_line([]) is None


# ---- 5. the user chose: confirm, no invented reason -------------------------------------------


@pytest.mark.parametrize("text", ["3rd wala", "the second one", "number 2", "pehla wala", "2 wala", "ye wala", "तीसरा"])
def test_choosing_is_recognised(text: str) -> None:
    assert reading.is_choice(text)


@pytest.mark.parametrize("text", ["make it two", "biryani for two", "paneer wala dosa", "something nice", "2 samosa"])
def test_other_messages_are_not_a_choice(text: str) -> None:
    assert not reading.is_choice(text)


async def test_after_a_choice_the_models_reason_is_dropped_and_the_preview_confirms() -> None:
    # Only two calls are scripted: a third (the words that would be thrown away) fails the test.
    rig = Rig(call(("add_to_cart", {"dish_id": "D2710"})), call(("preview_order", {})))
    result = await rig.say("3rd wala")
    assert len(rig.llm.calls) == 2 and result.ended_by == "answer"
    assert result.text.startswith("Order preview from")
    assert result.card_text == 'Yeh order place kar doon? Confirm karne ke liye "haan" likhiye, ya bataiye kya badalna hai.'
    last = rig.state.messages[-1]
    assert last["role"] == "assistant" and "preview" in last["content"]


async def test_a_choice_whose_preview_fails_still_gets_the_models_answer() -> None:
    rig = Rig(call(("preview_order", {})), say("Your cart is empty, which dish shall I add?"))
    rig.shop.force["preview_order"] = ToolResult.failure("CART_EMPTY", "The cart is empty.")
    result = await rig.say("option 2")
    assert len(rig.llm.calls) == 2 and "cart is empty" in result.text


# ---- 6. ids never reach the screen ------------------------------------------------------------


@pytest.mark.parametrize(
    "before, after",
    [
        ("Kadai (D2118) is good.", "Kadai is good."),
        ("Try [D2118, D2200] today.", "Try today."),
        ("Swap for D2200 instead.", "Swap for Paneer Biryani from Sweet Kitchen 36 instead."),
        ("Veg Dum Biryani D2118 it is.", "Veg Dum Biryani it is."),
        ("Try D2402.", "Try Paneer Biryani (Large)."),
        ("From R001 (R001).", "From Chaat Hub 1."),
        ("dish id D2402 and restaurant R001", "Paneer Biryani (Large) and restaurant Chaat Hub 1"),
        ("- D2402: milder\n  - 1 x Dosa", "- Paneer Biryani (Large): milder\n  - 1 x Dosa"),
        ("Unknown d9999 and R999 here.", "Unknown and here."),
        ("No dish D9999 in Chennai.", "No dish in Chennai."),
        ("Rs 2,000 and order 8f3d1234-aaaa-bbbb-cccc-1234567890ab stay.", "Rs 2,000 and order 8f3d1234-aaaa-bbbb-cccc-1234567890ab stay."),
    ],
)
def test_ids_are_removed_or_replaced_by_the_name(before: str, after: str) -> None:
    assert listing.hide_ids(before, state_with_facts()) == after


def test_an_id_cannot_come_back_from_two_token_chunks() -> None:
    """Ids go before the reply is cut into chunks, so no chunk boundary can split one and let it through."""
    st = state_with_facts()
    raw = "x" * 20 + " D2118 and (D2200) " + "y" * 20 + " R001"
    for size in range(1, 30):
        pieces = chunks(listing.hide_ids(raw, st), size)
        assert_no_ids("".join(pieces))
        assert all("D2" not in p and "R00" not in p for p in pieces)


async def test_an_error_from_the_server_shows_a_name_not_an_id() -> None:
    rig = Rig(*[call(("add_to_cart", {"dish_id": "D2710"})), call(("preview_order", {})), say("Done.")])
    await rig.say("order it")
    rig.shop.force["place_order"] = ToolResult.failure("ALLERGEN_CONFLICT", "D2710 contains peanut.")
    result = await rig.say("yes")
    assert "Pav Bhaji (Special) contains peanut" in result.text
    assert_no_ids(result.text)


# ---- 7. the code writes in the user's language ------------------------------------------------


@pytest.mark.parametrize(
    "text, lang",
    [
        ("Mujhe Rasam Rice khaana hai", "hinglish"),
        ("Aur details chahiye on lemon rice", "hinglish"),
        ("Saare biryani options dikhao", "hinglish"),
        ("3rd wala", "hinglish"),
        ("haan", "hinglish"),
        ("theek hai", "hinglish"),
        ("kar do", "hinglish"),
        ("मुझे बिरयानी चाहिए", "hi"),
        ("हाँ", "hi"),
        ("hi, do you have biryani?", "en"),
        ("order 10 paneer biryanis for the office", "en"),
        ("show me something else", "en"),
        ("where is my order?", "en"),
        ("I'm craving something sweet", "en"),
        ("Order me a masala dosa under 300", "en"),
        ("english please, I cannot read this", "en"),
        ("in english", "en"),
        ("make it two", None),
        ("less spicy", None),
        ("cheaper one", None),
        ("remove it", None),
        ("the second one", None),
        ("cancel my order", None),
        ("paneer butter masala", None),
        ("Veg Hakka Noodles (Special)", None),
        ("chicken biryani under 300", None),
        ("yes", None),
        ("Yes please", None),
        ("no", None),
        ("ok", None),
        ("confirm", None),
        ("cancel", None),
        ("2", None),
        ("option 3", None),
        ("2nd", None),
    ],
)
def test_the_language_of_a_message(text: str, lang: str | None) -> None:
    assert reading.detect_language(text) == lang


@pytest.mark.parametrize("text", ["yes", "haan", "haan ji", "theek hai", "kar do", "Haan ji!", "ठीक है"])
def test_these_confirm(text: str) -> None:
    assert gate.classify_reply(text) == "yes"


@pytest.mark.parametrize("text", ["haan but make it two", "theek hai lekin kam spicy", "haan?", "haan nahi"])
def test_these_do_not_confirm(text: str) -> None:
    assert gate.classify_reply(text) != "yes"


def test_every_word_the_code_asks_for_is_one_the_gate_accepts() -> None:
    for key, texts in render._TEXT.items():
        for lang, text in texts.items():
            for word in re.findall(r'"([^"]+)"', text):
                assert gate.classify_reply(word) in ("yes", "no"), (key, lang, word)


async def _previewed(price: int = 138, opening: str = "pav bhaji bhej do") -> Rig:
    rig = Rig(call(("add_to_cart", {"dish_id": "D2710"})), call(("preview_order", {})), say(""), price=price)
    result = await rig.say(opening)
    assert "Yeh order place kar doon?" in result.text
    return rig


async def test_reask_and_declined_are_in_hinglish() -> None:
    rig = await _previewed()
    assert (await rig.say("theek?")).text.startswith("Order place karne ke liye mujhe sirf")
    assert (await rig.say("nahi")).text == "Theek hai, order place nahi kiya. Bataiye kya badalna hai."


async def test_theek_hai_places_and_the_result_is_in_hinglish() -> None:
    rig = await _previewed()
    result = await rig.say("theek hai")
    assert result.placed_order_id == "ORD-1" and result.text.startswith("Order place ho gaya.")


async def test_haan_but_make_it_two_goes_to_the_model_and_places_nothing() -> None:
    rig = await _previewed()
    rig.script(call(("update_cart_item", {"dish_id": "D2710", "qty": 2})), call(("preview_order", {})), say(""))
    result = await rig.say("haan but make it two")
    assert result.placed_order_id is None and rig.shop.args_of("place_order") == []
    assert rig.state.pending_preview is not None and rig.state.pending_preview.total == 276


async def test_high_value_expired_and_cancel_texts_are_in_hinglish() -> None:
    rig = await _previewed(price=2500)
    assert "Rs 2,500 ka hai" in (await rig.say("haan")).text
    rig.clock.advance(20)
    expired = await rig.say("haan")
    assert expired.text.startswith("Woh preview expire ho gaya") and "Yeh order place kar doon?" in expired.text
    await rig.say("haan")
    await rig.say("haan")
    rig.script(call(("request_cancel", {"order_id": "ORD-1"})), say(""))
    assert "cancel kar doon?" in (await rig.say("mera order cancel karo")).text
    assert (await rig.say("haan")).text == "Urban Junction 109 se order ORD-1 ab CANCELLED hai."


async def test_hindi_gets_hindi_questions() -> None:
    rig = Rig(call(("add_to_cart", {"dish_id": "D2710"})), call(("preview_order", {})), say(""))
    assert "क्या मैं यह ऑर्डर कर दूँ?" in (await rig.say("पाव भाजी भेज दो")).text
    assert (await rig.say("नहीं")).text.startswith("ठीक है")


@pytest.mark.parametrize("reply", ["yes", "ok", "confirm"])
async def test_a_reply_with_no_language_keeps_hinglish(reply: str) -> None:
    """The web "Yes" button sends "yes": the result must not turn English."""
    rig = await _previewed()
    result = await rig.say(reply)
    assert result.text.startswith("Order place ho gaya." if reply != "ok" else "Order place karne ke liye")
    assert ConversationState.model_validate_json(rig.state.model_dump_json()).lang == "hinglish"


async def test_yes_and_no_keep_hindi_through_the_high_value_question() -> None:
    rig = Rig(call(("add_to_cart", {"dish_id": "D2710"})), call(("preview_order", {})), say(""), price=2500)
    await rig.say("पाव भाजी भेज दो")
    assert "Rs 2,500 का है" in (await rig.say("yes")).text
    assert (await rig.say("no")).text.startswith("ठीक है")


async def test_an_english_sentence_switches_back_to_english() -> None:
    rig = await _previewed()
    rig.script(call(("update_cart_item", {"dish_id": "D2710", "qty": 2})), call(("preview_order", {})), say(""))
    changed = await rig.say("please make that two of them")
    assert "Shall I place this order?" in changed.text
    assert (await rig.say("yes")).text.startswith("Order placed.")


@pytest.mark.parametrize("edit", ["make it two", "less spicy", "cheaper one", "remove it", "Pav Bhaji"])
async def test_a_short_edit_or_a_dish_name_keeps_hinglish(edit: str) -> None:
    rig = await _previewed()
    rig.script(call(("update_cart_item", {"dish_id": "D2710", "qty": 2})), call(("preview_order", {})), say(""))
    changed = await rig.say(edit)
    assert "Yeh order place kar doon?" in changed.text and rig.state.lang == "hinglish"
    assert "writing in Hinglish" in rig.llm.calls[-1]["messages"][0]["content"]


async def test_an_english_first_message_gets_english_even_when_it_is_only_a_dish() -> None:
    rig = Rig(call(("add_to_cart", {"dish_id": "D2710"})), call(("preview_order", {})), say(""))
    assert "Shall I place this order?" in (await rig.say("pav bhaji")).text


async def test_the_model_is_told_the_language_except_for_english() -> None:
    rig = Rig(say("Kuch aur?"), say("Theek hai."), say("Sure."))
    system = lambda i: rig.llm.calls[i]["messages"][0]["content"]  # noqa: E731
    await rig.say("kuch accha batao")
    await rig.say("2")
    assert all("writing in Hinglish" in system(i) for i in (0, 1))
    await rig.say("show me something else")
    assert "The user is writing in" not in system(2)


async def test_the_count_line_is_not_kept_in_the_history_and_a_copy_of_it_is_removed() -> None:
    copied = "- D2118\n\n53 matching dishes mein se top 3. List chhoti karne ke liye budget bataiye."
    rig = rig_with(copied)
    result = await rig.say("biryani dikhao")
    assert result.text.count("List chhoti karne") == 1 and result.text.count("mein se top") == 1
    assert "List chhoti" not in rig.state.messages[-1]["content"] and "mein se top" not in rig.state.messages[-1]["content"]


def test_a_request_to_narrow_stays_when_code_adds_no_count() -> None:
    ask = "Tell me a budget to narrow it down."
    assert listing.drop_own_count(ask, code_counts=False) == ask and listing.drop_own_count(ask, code_counts=True) == ""


# ---- 8. asking to see never orders ------------------------------------------------------------


# Each has a word that asks to see ("option", "details", "show", "kya hai") and also chooses or changes.
CHOICES_AND_CHANGES = [
    "I'll take option 2",
    "the first option",
    "2nd option",
    "swap the second option for something less spicy",
    "I want option 3",
    "I want the paneer from those options",
    "give me the paneer one from the options",
    "change that option",
    "replace it with another option",
    "remove the first option",
    "make it the other option",
    "option wala hatao",
    "yeh option badal do",
    "dusra wala, details baad mein",
    "I'll have number 2 from the list",
    "यह विकल्प हटा दो",
]


@pytest.mark.parametrize(
    "text",
    ["Saare biryani options dikhao", "biryani options", "aaj kya hai", "Authentic Tamil Thali hai ??",
     "Aur details chahiye on lemon rice", "do you have idli?", "show me desserts", "बिरयानी दिखाओ",
     "I want to see the biryani options", "give me some options", "I want details on lemon rice",
     "pehle biryani options dikhao", "koi doosra option dikhao", "show me the first 3 options"],
)  # fmt: skip
def test_show_only_messages(text: str) -> None:
    assert reading.is_show_only(text)


@pytest.mark.parametrize(
    "text",
    ["biryani options dikhao aur sabse sasta order kar do", "Mujhe Rasam Rice khaana hai", "show me the preview",
     "3rd wala", "haan", "what is my order status?", "cart mein kya hai", "add it", "पाव भाजी भेज दो",
     *CHOICES_AND_CHANGES],
)  # fmt: skip
def test_messages_that_may_change_the_cart(text: str) -> None:
    assert not reading.is_show_only(text)


def test_no_ordering_eval_case_is_mistaken_for_show_only() -> None:
    held = {c.id for c in [*load_intents(), *load_traps()] if reading.is_show_only(c.text)}
    assert held <= {"T6"}  # "is Dosa Junction 7 open? and what else ..." only asks


async def test_a_show_only_message_cannot_add_or_preview_even_if_the_model_tries() -> None:
    rig = Rig(
        call(("add_to_cart", {"dish_id": "D2710"})),
        call(("preview_order", {})),
        say("Here is what I found."),
    )
    result = await rig.say("pav bhaji options dikhao")
    offered = rig.llm.offered_tool_names()
    assert "add_to_cart" not in offered and "preview_order" not in offered and "search_restaurants" in offered
    assert "add_to_cart" not in rig.shop.names() and "preview_order" not in rig.shop.names()
    assert rig.state.pending_preview is None and result.text == "Here is what I found."
    assert "SHOW_ONLY" in rig.llm.calls[1]["messages"][-1]["content"]


@pytest.mark.parametrize("text", CHOICES_AND_CHANGES[:4])
async def test_a_choice_or_change_keeps_the_cart_tools(text: str) -> None:
    rig = Rig(call(("add_to_cart", {"dish_id": "D2710"})), call(("preview_order", {})), say(""))
    result = await rig.say(text)
    assert {"add_to_cart", "update_cart_item", "preview_order"} <= rig.llm.offered_tool_names()
    assert "add_to_cart" in rig.shop.names() and result.text.startswith("Order preview from")


@pytest.mark.parametrize("text", ["Aur details chahiye on lemon rice", "Saare biryani options dikhao"])
async def test_the_two_reported_show_messages_still_change_nothing(text: str) -> None:
    rig = Rig(call(("add_to_cart", {"dish_id": "D2710"})), say("Yeh mila."))
    await rig.say(text)
    assert "add_to_cart" not in rig.llm.offered_tool_names() and "add_to_cart" not in rig.shop.names()


# ---- 9. "cheaper" is checked against the prices ----------------------------------------------


def false_claims(text: str, shown: set[str] | None = None) -> list[str]:
    return grounding.false_price_claims(text, FACTS, shown or set(), set())


@pytest.mark.parametrize(
    "text",
    [
        "D2200 is cheaper than D2118.",  # 341 vs 286
        "Paneer Biryani (D2402) is cheaper than Paneer Biryani (D2200).",  # the same price
        "D2118 is the cheapest, ahead of D2301.",
        "D2200, D2118 se sasta hai.",
        "Compared with D2301, D2200 is cheaper.",
    ],
)
def test_a_false_price_claim_is_found(text: str) -> None:
    assert false_claims(text) == [text]


@pytest.mark.parametrize(
    "text",
    [
        "D2301 is cheaper than D2118.",
        "D2301 is the cheapest of D2118 and D2200.",
        "D2118, D2200 se sasta hai.",
        "Would you like something cheaper than D2301?",
        "If you want a cheaper one than D2301, tell me.",
        "There are cheaper dosas too.",  # names no dish
    ],
)
def test_true_claims_and_offers_are_left_alone(text: str) -> None:
    assert false_claims(text) == []


def test_a_claim_about_one_dish_is_compared_with_what_is_already_on_screen() -> None:
    assert false_claims("Here is a cheaper option: D2200.", {"D2118"}) != []
    assert false_claims("Here is a cheaper option: D2301.", {"D2118"}) == []
    assert false_claims("Veg Dum Biryani is the best. It is cheaper.", {"D2301"}) == []  # 272 or 286 by name: not proven
    assert false_claims("D2503 is the pick. It is cheaper.", {"D2118"}) == ["It is cheaper."]


async def test_a_false_claim_gets_one_rewrite_and_the_rewrite_is_used() -> None:
    rig = rig_with("D2200 is cheaper than D2118.", again="D2301 is cheaper than D2118.")
    result = await rig.say("sasta biryani batao")
    assert result.text == "Veg Dum Biryani from Spice Junction 40 is cheaper than Veg Dum Biryani from Sweet Kitchen 36."
    assert len(rig.llm.calls) == 3 and "numbers the tools returned" in rig.llm.calls[2]["messages"][-1]["content"]


async def test_a_claim_that_stays_false_is_cut_but_the_option_stays() -> None:
    reply = "- D2118\n- D2200 - cheaper than D2118\nThe second one is sasta than D2118."
    result = await rig_with(reply, again=reply).say("biryani batao")
    assert "cheaper" not in result.text and "sasta than" not in result.text
    assert "2. Paneer Biryani, Sweet Kitchen 36 · Rs 341 · 53 min" in result.text


async def test_a_budget_warning_on_the_card_is_not_repeated_by_the_model() -> None:
    rig = Rig(
        call(("search_restaurants", {"query": "pav bhaji", "max_price": 100})),
        call(("add_to_cart", {"dish_id": "D2710"})),
        call(("preview_order", {})),
        say("I picked the Pav Bhaji. Note that it is over your Rs 100 budget."),
    )
    result = await rig.say("order pav bhaji under 100")
    assert result.text.count("budget") == 1 and "Heads up: Rs 138, over your Rs 100 budget" in result.text
    assert result.text.startswith("I picked the Pav Bhaji.\n\nOrder preview")


@pytest.mark.parametrize("marker", [PREVIEW_MARKER, CANCEL_MARKER])
async def test_a_history_marker_the_model_writes_back_is_not_shown(marker: str) -> None:
    rig = await _previewed()
    rig.script(call(("update_cart_item", {"dish_id": "D2710", "qty": 2})), call(("preview_order", {})), say(marker))
    changed = await rig.say("make it two")
    assert "[The system" not in changed.text and "[The system" not in (changed.card_text or "")
    assert rig.state.messages[-1]["content"] == PREVIEW_MARKER  # once, written by code
