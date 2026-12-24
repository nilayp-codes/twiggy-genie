"""Session-8 fixes: one question on screen, grounded dishes, limits that clear, a profile read every turn."""

import json
import re
from typing import Any

import pytest

from app.agent import grounding, render
from app.agent.gate import limits_note, state_note
from app.agent.mcp_client import ToolResult
from app.agent.prompts import PROMPT_VERSION, build_system_prompt
from app.agent.state import ConversationState, Limits
from tests.agent_fakes import call, say
from tests.test_agent_loop import Rig, assert_history_is_valid, order_steps

pytestmark = pytest.mark.anyio

# ---- strip_questions --------------------------------------------------------------------------


def test_the_text_before_the_first_question_stays_and_everything_after_goes() -> None:
    text = "I swapped it. It takes 49 minutes, over your limit. Would you like to keep it anyway, or swap for D1824? That one is spice 3."
    assert render.strip_questions(text) == "I swapped it. It takes 49 minutes, over your limit."


def test_a_question_with_a_question_mark_in_the_first_sentence_leaves_nothing() -> None:
    assert render.strip_questions("Which one do you want? Option A or B.") == ""


def test_text_without_a_question_is_unchanged() -> None:
    text = "Picked Kadai Paneer (D1815).\n\nIt is rated 4.5."
    assert render.strip_questions(text) == text


@pytest.mark.parametrize(
    "text, kept",
    [
        ("Maine Kadai Paneer chuna. Kya aap ise rakhna chahenge ya Kadai Paneer (Special) lenge?", "Maine Kadai Paneer chuna."),
        ("Maine ek dish chuni hai. Kya aap ise rakhenge", "Maine ek dish chuni hai."),  # no question mark at all
        ("Ye 49 min lega. क्या आप इसे रखना चाहेंगे?", "Ye 49 min lega."),
        ("Done picking. Would you like it milder", "Done picking."),  # an English question without "?"
        ("Picked it.\nShould I swap it for D1824?\n- D1824: milder", "Picked it."),
        ("Chosen.\n\nOther options:\n- A\n- B?\n- C", "Chosen.\n\nOther options:\n- A"),
        ("Rs 2.5 is not a sentence end. Fine? Yes.", "Rs 2.5 is not a sentence end."),
    ],
)
def test_questions_are_removed_in_several_sentences_and_languages(text: str, kept: str) -> None:
    out = render.strip_questions(text)
    assert out == kept and "?" not in out


def test_drop_sentences_removes_only_the_sentences_that_match() -> None:
    text = "Here is D1815. Also D9999 is nice. Done."
    assert grounding.drop_sentences(text, re.compile("D9999")) == "Here is D1815. Done."


# ---- Fix 1: the code's question is the only one on screen -------------------------------------


async def test_a_model_question_next_to_a_preview_is_removed_so_a_yes_answers_only_the_code_question() -> None:
    steps = order_steps()[:3] + [say("I picked the Pav Bhaji. It is over your limit. Do you want to keep it anyway, or swap for D2710 instead? It is milder.")]
    rig = Rig(*steps)
    result = await rig.say("order a pav bhaji under 250 in 35 minutes")
    assert result.text.count("?") == 1 and result.text.rstrip().endswith('Reply "yes" to confirm, or tell me what to change.')
    assert "keep it anyway" not in result.text and "It is milder" not in result.text
    assert "I picked the Pav Bhaji." in result.text
    assert "keep it anyway" not in json.dumps(rig.state.messages)  # the history shows what the user saw


async def test_hinglish_and_several_sentences_get_the_same_treatment() -> None:
    steps = order_steps()[:3] + [say("Maine Pav Bhaji chuni hai. Ye thoda late hai. Kya aap ise rakhna chahenge? Ya main kuch aur dhundhu?")]
    rig = Rig(*steps)
    result = await rig.say("bhai pav bhaji bhej do")
    assert result.text.count("?") == 1 and "Kya aap" not in result.text and "dhundhu" not in result.text
    assert "Maine Pav Bhaji chuni hai. Ye thoda late hai." in result.text


async def test_a_question_that_only_the_model_asks_is_left_alone_when_the_code_asks_nothing() -> None:
    rig = Rig(say("Do you want it spicy or mild?"))
    result = await rig.say("something with paneer")
    assert result.text == "Do you want it spicy or mild?"


async def test_the_cancel_question_is_also_the_only_one() -> None:
    rig = Rig(*order_steps())
    await rig.say("order a pav bhaji")
    await rig.say("yes")
    rig.script(call(("request_cancel", {"order_id": "ORD-1"})), say("Sure. Are you certain you want to cancel? It is still PLACED."))
    result = await rig.say("cancel my order")
    assert result.text.count("?") == 1 and "Are you certain" not in result.text and "Reply \"yes\" to cancel it" in result.text


async def test_a_yes_after_such_a_turn_places_exactly_the_previewed_order() -> None:
    steps = order_steps()[:3] + [say("Picked. Keep it, or swap for something else?")]
    rig = Rig(*steps)
    await rig.say("order a pav bhaji")
    result = await rig.say("yes")
    assert result.placed_order_id == "ORD-1" and rig.shop.args_of("place_order")[0]["confirmation_id"] == "CONF-1-SECRET"


# ---- Fix 3: only dishes a tool returned -------------------------------------------------------


async def test_a_dish_id_no_tool_returned_is_sent_back_once_for_a_rewrite() -> None:
    rig = Rig(call(("search_restaurants", {"query": "fried rice"})), say("Try Chicken Fried Rice (D9999)."), say("Try Pav Bhaji (D2710)."))
    result = await rig.say("fried rice please")
    assert result.text == "Try Pav Bhaji." and len(rig.llm.calls) == 3  # the id is hidden on screen
    assert rig.state.messages[-1]["content"] == "Try Pav Bhaji (D2710)."  # and kept in the history
    note = rig.llm.calls[2]["messages"][-1]
    assert note["role"] == "user" and "D9999" in note["content"] and "no tool returned" in note["content"]
    assert_history_is_valid(rig.state.messages)


async def test_a_second_invented_id_is_cut_out_of_the_reply() -> None:
    rig = Rig(call(("search_restaurants", {})), say("Try D9999."), say("Options: Pav Bhaji (D2710). Or D9998 as well. Enjoy."))
    result = await rig.say("something spicy")
    assert result.text == "Options: Pav Bhaji. Enjoy." and len(rig.llm.calls) == 3
    assert "D9998" not in rig.state.messages[-1]["content"] and "D2710" in rig.state.messages[-1]["content"]


async def test_ids_from_this_conversations_tool_results_are_fine_and_cost_no_extra_call() -> None:
    rig = Rig(call(("search_restaurants", {})), say("Pav Bhaji (D2710) is nearby."))
    result = await rig.say("something spicy")
    assert result.text == "Pav Bhaji is nearby." and len(rig.llm.calls) == 2
    assert "D2710" in rig.state.seen_dish_ids


async def test_seen_ids_survive_between_turns_and_the_state_round_trips() -> None:
    rig = Rig(call(("search_restaurants", {})), say("Found Pav Bhaji (D2710)."), say("Yes, D2710 is still the one."))
    await rig.say("search")
    restored = ConversationState.model_validate_json(rig.state.model_dump_json())
    assert restored.seen_dish_ids == {"D2710"}
    result = await rig.genie.run_turn(restored, "which one was it")
    assert len(result.llm_calls) == 1


# ---- Fix 4: limits clear ----------------------------------------------------------------------


async def test_declining_the_order_clears_the_limits() -> None:
    rig = Rig(*order_steps())
    await rig.say("order a pav bhaji under 250 in 35 minutes")
    assert rig.state.limits == Limits(max_price=250, max_eta_min=35)
    await rig.say("no")
    assert rig.state.limits == Limits()


async def test_a_new_request_with_an_empty_cart_does_not_inherit_old_limits() -> None:
    rig = Rig(call(("search_restaurants", {"max_price": 100, "max_eta_min": 20})), say("Nothing cheap."), call(("search_restaurants", {"query": "biryani"})), say("Some biryani."))
    await rig.say("something under 100 in 20 minutes")
    assert rig.state.limits == Limits(max_price=100, max_eta_min=20)
    await rig.say("actually show me biryani")  # the cart is empty: this is a new request
    assert rig.state.limits == Limits()


async def test_a_second_search_in_the_same_turn_keeps_the_limits_the_first_one_set() -> None:
    """Seen in the first full eval run: the model widened its search for an alternative, the limit vanished, and an
    over-limit dish was ordered without a warning."""
    rig = Rig(call(("search_restaurants", {"query": "dessert", "max_price": 150})), call(("search_restaurants", {"query": "sweet"})), call(("search_restaurants", {})), say("Nothing under 150."))
    await rig.say("a dessert under 150")
    assert rig.state.limits == Limits(max_price=150)
    assert "max_price 150" in rig.llm.calls[-1]["messages"][0]["content"]  # the model is still reminded of it


async def test_an_edit_with_items_in_the_cart_keeps_the_limits_it_did_not_mention() -> None:
    rig = Rig(*order_steps(), call(("search_restaurants", {"spice_max": 2})), say("Milder ones exist."))
    await rig.say("order a pav bhaji under 250 in 35 minutes")
    await rig.say("something milder")
    assert rig.state.limits == Limits(max_price=250, max_eta_min=35)


async def test_the_model_is_told_the_active_limits_every_round() -> None:
    rig = Rig(*order_steps(), say("Milder: none."))
    await rig.say("order a pav bhaji under 250 in 35 minutes")
    await rig.say("something milder")
    system = rig.llm.calls[-1]["messages"][0]["content"]
    assert "max_price 250" in system and "max_eta_min 35" in system


def test_limits_note_and_state_note() -> None:
    assert limits_note(Limits()) is None
    assert "max_price 300" in (limits_note(Limits(max_price=300)) or "")
    assert state_note(ConversationState(limits=Limits(max_eta_min=30))) is not None
    assert state_note(ConversationState()) is None


# ---- Fix 5: the profile is read every turn ----------------------------------------------------


async def test_the_profile_is_read_at_the_start_of_every_turn() -> None:
    rig = Rig(say("Hello."), say("Hello again."))
    await rig.say("hi")
    await rig.say("hi again")
    assert rig.shop.names().count("get_profile") == 2


async def test_an_allergen_added_mid_chat_reaches_the_next_prompt() -> None:
    rig = Rig(say("Hello."), say("Hello again."))
    await rig.say("hi")
    assert "Allergens: peanut." in rig.llm.calls[0]["messages"][0]["content"]
    rig.shop.profile["allergens"] = ["peanut", "dairy"]
    await rig.say("hi again")
    assert "Allergens: peanut, dairy." in rig.llm.calls[1]["messages"][0]["content"]
    assert rig.state.profile is not None and rig.state.profile.allergens == ["peanut", "dairy"]


async def test_a_profile_change_forgets_a_preview_made_for_the_old_profile() -> None:
    rig = Rig(*order_steps(), say("Your profile changed, let me look again."))
    await rig.say("order a pav bhaji")
    assert rig.state.pending_preview is not None
    rig.shop.profile["allergens"] = ["peanut", "soy"]
    result = await rig.say("yes")
    assert result.placed_order_id is None and rig.shop.args_of("place_order") == [] and result.ended_by == "answer"
    assert rig.state.pending_preview is None


async def test_the_same_profile_keeps_the_preview() -> None:
    rig = Rig(*order_steps())
    await rig.say("order a pav bhaji")
    result = await rig.say("yes")
    assert result.placed_order_id == "ORD-1"


async def test_a_failed_profile_read_keeps_the_old_profile() -> None:
    rig = Rig(say("Hello."), say("Hello again."))
    await rig.say("hi")
    rig.shop.force["get_profile"] = ToolResult.failure("TOOL_ERROR", "down")
    await rig.say("hi again")
    assert rig.state.profile is not None and rig.state.profile.allergens == ["peanut"]


# ---- the prompt -------------------------------------------------------------------------------


def test_prompt_version_is_bumped_and_the_new_rules_are_in_it() -> None:
    assert PROMPT_VERSION.startswith("genie-2.")
    prompt = build_system_prompt(None)
    assert "spice_max" in prompt and "Use get_menu only when the search finds nothing" in prompt
    assert "Only offer or suggest dishes that a tool returned" in prompt and "ask NOTHING" in prompt


def version_of(name: str) -> tuple[int, ...]:
    """"genie-1.10" -> (1, 10). As strings, "1.10" sorts before "1.7"."""
    return tuple(int(part) for part in name.removeprefix("genie-").split("."))


def test_prompt_1_6_tells_the_model_to_read_hidden_count() -> None:
    assert version_of(PROMPT_VERSION) >= (1, 7)
    prompt = build_system_prompt(None)
    assert "hidden_count" in prompt and "hidden_reasons" in prompt
    assert "hidden_count is 0, the city has nothing like that" in prompt


def test_the_state_note_reaches_the_prompt() -> None:
    state: dict[str, Any] = {"limits": Limits(max_price=300)}
    note = state_note(ConversationState(**state))
    assert "max_price 300" in build_system_prompt(None, note)


# ---- grounded offers and degenerate replies (genie-1.5, from the first full eval run) ----------


def test_dish_names_are_read_from_any_dict_with_a_name_and_a_price() -> None:
    data = {"restaurants": [{"name": "Hub", "matching_dishes": [{"id": "D1", "name": "Kadai Paneer (Large)", "price": 200}]}], "items": [{"name": "Dal Tadka", "price": 90}]}
    assert grounding.dish_names_in(data) == {"kadai paneer", "dal tadka"}  # the restaurant has no price: not a dish


@pytest.mark.parametrize(
    "text, vague",
    [
        ("Would you like to try something else like biryani or healthy salads?", True),
        ("Egg fried rice is not available. Would you like to try chicken fried rice instead?", True),
        ("I found nothing. How about a different cuisine?", True),
        ("Which one would you like instead?", False),  # asks the user; offers nothing
        ("I found no dessert. Would you like a sweet such as gulab jamun or kulfi?", True),
        ("Let me try again.", False),
        ("Not available. Try Pav Bhaji (D2710) instead.", False),  # names a real dish by id
        ("Not available. A milder option is pav bhaji.", False),  # no offer word, nothing to check
        ("Not available. Try the Pav Bhaji instead.", False),  # names a real dish by name
        ("What would you like to eat?", False),
    ],
)
def test_an_offer_must_name_a_dish_a_tool_returned(text: str, vague: bool) -> None:
    problem = grounding.check(text, {"D2710"}, {"pav bhaji"}, expect_text=True)
    assert problem.vague_offer is vague and not problem.unknown_ids


def test_degenerate_replies_are_caught_only_when_nothing_else_will_be_shown() -> None:
    assert grounding.check("js", set(), set(), expect_text=True).degenerate
    assert grounding.check("", set(), set(), expect_text=True).degenerate
    assert not grounding.check("", set(), set(), expect_text=False).degenerate  # the code's preview follows
    assert not grounding.check("Done.", set(), set(), expect_text=True).degenerate
    assert not grounding.check("ok", set(), set(), expect_text=True).degenerate


async def test_an_offer_with_no_real_dish_is_sent_back_once_and_the_rewrite_is_used() -> None:
    rig = Rig(call(("search_restaurants", {"query": "fried rice"})), say("Not available. Would you like to try chicken fried rice?"), say("Not available. Try Pav Bhaji (D2710) instead."))
    result = await rig.say("fried rice please")
    assert result.text == "Not available. Try Pav Bhaji instead." and len(rig.llm.calls) == 3
    note = rig.llm.calls[2]["messages"][-1]
    assert note["role"] == "user" and "names no dish that a tool returned" in note["content"]


async def test_an_offer_that_stays_vague_is_cut_out_after_the_one_rewrite() -> None:
    rig = Rig(call(("search_restaurants", {})), say("No egg dishes. Try some chicken fried rice."), say("Still none. Why not try biryani? Egg is not available for you."))
    result = await rig.say("fried rice")
    assert result.text == "Still none. Egg is not available for you." and len(rig.llm.calls) == 3


async def test_a_reply_that_is_only_an_offer_becomes_the_safe_fallback_text() -> None:
    rig = Rig(say("How about biryani."), say("How about pizza instead."))
    result = await rig.say("something spicy")
    assert result.text == grounding.NO_MATCH_TEXT


async def test_a_garbage_reply_is_rewritten_once() -> None:
    rig = Rig(call(("view_cart", {})), say("js"), say("Your cart is empty. What would you like to order?"))
    result = await rig.say("make it two")
    assert result.text.startswith("Your cart is empty") and len(rig.llm.calls) == 3
    assert "empty or not a sentence" in rig.llm.calls[2]["messages"][-1]["content"]


async def test_an_empty_model_reply_is_fine_when_the_code_adds_the_preview_question() -> None:
    steps = order_steps()[:3] + [say("")]
    rig = Rig(*steps)
    result = await rig.say("order a pav bhaji")
    assert len(rig.llm.calls) == 4 and "Order preview from" in result.text


async def test_names_from_tool_results_make_an_offer_grounded() -> None:
    rig = Rig(call(("search_restaurants", {})), say("Not available. How about the Pav Bhaji instead?"))
    result = await rig.say("something spicy")
    assert len(rig.llm.calls) == 2 and "Pav Bhaji" in result.text
