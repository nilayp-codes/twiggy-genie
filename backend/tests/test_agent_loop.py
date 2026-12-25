"""The agent loop with a scripted LLM and a fake shop: the gate, limits, cancel, step limit, errors."""

import json
from pathlib import Path
from typing import Any

import pytest

from app.agent import render
from app.agent.events import AgentEvent
from app.agent.llm import LLMClient
from app.agent.loop import Genie, TurnResult
from app.agent.mcp_client import ToolResult
from app.agent.prompts import PROMPT_VERSION
from app.agent.state import ConversationState, Limits
from tests.agent_fakes import Clock, FakeShop, ScriptedLLM, call, say
from tests.test_agent_llm import FALLBACK, make as make_llm, rate_limit, reply

pytestmark = pytest.mark.anyio

SECRET = "SECRET"  # every fake confirmation id contains it


def order_steps(qty: int = 1, **search: Any) -> list[Any]:
    """The model's first turn: search, add to cart, preview, then one sentence."""
    args = {"query": "pav bhaji", "max_price": 250, "max_eta_min": 35, **search}
    return [
        call(("search_restaurants", args)),
        call(("add_to_cart", {"dish_id": "D2710", "qty": qty})),
        call(("preview_order", {})),
        say("I picked the Pav Bhaji."),
    ]


class Rig:
    def __init__(self, *steps: Any, price: int = 138, eta_min: int = 31, llm: Any = None) -> None:
        self.clock = Clock()
        self.shop = FakeShop(self.clock, price=price, eta_min=eta_min)
        self.llm = llm or ScriptedLLM(*steps)
        self.genie = Genie(self.llm, self.shop, now=self.clock)
        self.state = ConversationState()
        self.events: list[AgentEvent] = []

    def script(self, *steps: Any) -> None:
        self.llm.steps.extend(steps)

    async def say(self, text: str) -> TurnResult:
        async def collect(e: AgentEvent) -> None:
            self.events.append(e)

        result = await self.genie.run_turn(self.state, text, collect)
        self.state = result.state
        return result


def assert_history_is_valid(messages: list[dict[str, Any]]) -> None:
    """Every assistant tool call has exactly one tool reply right after it (providers reject anything else)."""
    for i, m in enumerate(messages):
        if m["role"] == "assistant" and m.get("tool_calls"):
            ids = [tc["id"] for tc in m["tool_calls"]]
            replies = [x["tool_call_id"] for x in messages[i + 1 : i + 1 + len(ids)] if x["role"] == "tool"]
            assert replies == ids


# ---- the happy path and what the model can see ------------------------------------------------


async def test_order_flow_preview_then_yes_places_with_the_stored_id() -> None:
    rig = Rig(*order_steps())
    first = await rig.say("order a pav bhaji under 250 in 35 minutes")
    assert first.ended_by == "answer" and len(rig.llm.calls) == 4
    assert "Order preview from Urban Junction 109" in first.text and "Total: Rs 138" in first.text
    assert 'Reply "yes" to confirm' in first.text and "I picked the Pav Bhaji." in first.text
    assert rig.state.pending_preview is not None and rig.state.pending_preview.confirmation_id == "CONF-1-SECRET"
    assert rig.shop.args_of("place_order") == []

    second = await rig.say("yes")
    assert len(rig.llm.calls) == 4  # the yes turn made no LLM call at all
    assert rig.shop.args_of("place_order") == [{"confirmation_id": "CONF-1-SECRET", "confirm_high_value": False}]
    assert "Order placed. Order id: ORD-1" in second.text and second.placed_order_id == "ORD-1" and second.ended_by == "gate"
    assert SECRET not in json.dumps([e.model_dump(mode="json") for e in rig.events])  # code-called place_order too
    assert SECRET not in json.dumps([t.model_dump() for t in second.tool_calls])
    assert rig.state.pending_preview is None and rig.state.limits == Limits()


async def test_the_model_is_never_offered_place_or_cancel_and_never_sees_the_confirmation_id() -> None:
    rig = Rig(*order_steps())
    await rig.say("order a pav bhaji")
    offered = rig.llm.offered_tool_names()
    assert "place_order" not in offered and "cancel_order" not in offered and "request_cancel" in offered
    assert "preview_order" in offered and "add_to_cart" in offered
    assert SECRET not in json.dumps([c["messages"] for c in rig.llm.calls])
    assert SECRET not in json.dumps([e.model_dump(mode="json") for e in rig.events])
    assert SECRET not in json.dumps(rig.state.messages)  # the history holds no id either; only state.pending_preview does


async def test_prompt_carries_the_profile_and_its_version_exists() -> None:
    rig = Rig(say("What would you like to eat?"))
    await rig.say("something spicy")
    system = rig.llm.calls[0]["messages"][0]
    assert system["role"] == "system" and "Diet: veg" in system["content"] and "peanut" in system["content"]
    assert PROMPT_VERSION.startswith("genie-")


async def test_model_calling_place_or_cancel_is_refused_and_nothing_runs() -> None:
    rig = Rig(call(("place_order", {"confirmation_id": "ANYTHING"})), call(("cancel_order", {"order_id": "ORD-1"})), say("Sorry."))
    await rig.say("place my order")
    assert "place_order" not in rig.shop.names() and "cancel_order" not in rig.shop.names()
    refusal = rig.llm.calls[1]["messages"][-1]
    assert refusal["role"] == "tool" and "TOOL_NOT_AVAILABLE" in refusal["content"]


async def test_input_state_is_not_modified_and_state_round_trips_as_json() -> None:
    rig = Rig(*order_steps())
    before = rig.state.model_dump_json()
    result = await rig.genie.run_turn(rig.state, "order a pav bhaji")
    assert rig.state.model_dump_json() == before
    restored = ConversationState.model_validate_json(result.state.model_dump_json())
    assert restored == result.state
    again = await rig.genie.run_turn(restored, "yes")  # a different "server" picks the conversation up
    assert again.placed_order_id == "ORD-1"


# ---- the gate: what is NOT a yes --------------------------------------------------------------


@pytest.mark.parametrize("text", ["ok", "okay", "yes?", "sure", "fine", "hmm"])
async def test_bare_agreement_is_asked_again_without_the_model(text: str) -> None:
    rig = Rig(*order_steps())
    await rig.say("order a pav bhaji")
    reply_ = await rig.say(text)
    assert 'plain "yes"' in reply_.text and len(rig.llm.calls) == 4
    assert "place_order" not in rig.shop.names() and rig.state.pending_preview is not None


@pytest.mark.parametrize("text", ["yes but make it two", "yes and add a coke", "what is the delivery time?", "haan lekin do kar do"])
async def test_a_message_that_is_more_than_a_yes_goes_to_the_model_and_places_nothing(text: str) -> None:
    rig = Rig(*order_steps(), say("Okay, what would you like to change?"))
    await rig.say("order a pav bhaji")
    await rig.say(text)
    assert "place_order" not in rig.shop.names()
    assert "awaits" not in json.dumps(rig.llm.calls[-1]["messages"][0])  # the open question was dropped, not carried on
    assert rig.state.pending_preview is None  # a later bare "yes" must not place a preview they changed their mind on


async def test_no_declines_and_a_later_yes_places_nothing() -> None:
    rig = Rig(*order_steps(), say("What would you like instead?"))
    await rig.say("order a pav bhaji")
    declined = await rig.say("no")
    assert declined.text == render.declined_order() and rig.state.pending_preview is None
    await rig.say("yes")
    assert "place_order" not in rig.shop.names()


async def test_yes_with_no_preview_never_places() -> None:
    rig = Rig(say("What should I order?"))
    result = await rig.say("yes")
    assert result.ended_by == "answer" and rig.shop.names() == ["get_profile", "view_cart"]


async def test_a_preview_cannot_be_confirmed_in_the_turn_it_was_made() -> None:
    """The user message that triggers the preview may itself say 'yes'; the preview still needs a LATER turn."""
    rig = Rig(*order_steps())
    await rig.say("yes, order a pav bhaji")
    assert "place_order" not in rig.shop.names() and rig.state.pending_preview is not None


# ---- cart changes -----------------------------------------------------------------------------


async def test_a_cart_change_clears_the_pending_preview() -> None:
    rig = Rig(*order_steps(), call(("update_cart_item", {"dish_id": "D2710", "qty": 2})), say("Done, two of them."), say("What now?"))
    await rig.say("order a pav bhaji")
    changed = await rig.say("make it a pair")
    assert rig.state.pending_preview is None and "Order preview" not in changed.text
    await rig.say("yes")  # the old yes must not reach the old preview
    assert "place_order" not in rig.shop.names()


async def test_after_a_cart_change_the_new_preview_is_the_one_that_gets_confirmed() -> None:
    rig = Rig(*order_steps(), call(("update_cart_item", {"dish_id": "D2710", "qty": 2})), call(("preview_order", {})), say("Two now."))
    await rig.say("order a pav bhaji")
    second = await rig.say("make it two")
    assert "Total: Rs 276" in second.text and rig.state.pending_preview is not None
    assert rig.state.pending_preview.confirmation_id == "CONF-2-SECRET"
    await rig.say("yes")
    assert rig.shop.args_of("place_order")[0]["confirmation_id"] == "CONF-2-SECRET"
    assert rig.shop.orders == ["ORD-1"]


async def test_asking_to_add_something_drops_the_old_preview() -> None:
    rig = Rig(*order_steps(), call(("add_to_cart", {"dish_id": "D9999"})), say("That dish is not available."))
    await rig.say("order a pav bhaji")
    rig.shop.force["add_to_cart"] = ToolResult.failure("DISH_NOT_FOUND", "no such dish")
    await rig.say("add the pizza too, please")
    assert rig.state.pending_preview is None  # dropped by the gate (a non-yes message), not by the failed add


# ---- Rs 2,000 ---------------------------------------------------------------------------------


async def test_high_value_needs_two_clear_yeses_and_the_second_carries_the_flag() -> None:
    rig = Rig(*order_steps(qty=2), price=1300)
    first = await rig.say("order two of the big platter")
    assert "Total: Rs 2,600" in first.text and "ask you once more" in first.text and rig.state.pending_preview is not None

    ask = await rig.say("yes")
    assert "Rs 2,600" in ask.text and "above Rs 2,000" in ask.text and ask.ended_by == "gate"
    assert rig.shop.args_of("place_order") == [] and rig.state.high_value_asked

    done = await rig.say("yes")
    assert rig.shop.args_of("place_order") == [{"confirmation_id": "CONF-1-SECRET", "confirm_high_value": True}]
    assert done.placed_order_id == "ORD-1"
    assert len(rig.llm.calls) == 4  # both yes turns were answered by code


async def test_something_else_between_the_two_yeses_starts_over() -> None:
    rig = Rig(*order_steps(qty=2), say("It arrives in about 31 minutes."), say("What would you like to order?"), price=1300)
    await rig.say("order two of the big platter")
    await rig.say("yes")
    await rig.say("when does it arrive")
    again = await rig.say("yes")
    assert rig.shop.args_of("place_order") == [] and again.ended_by in ("answer", "gate")


async def test_a_preview_whose_server_total_needs_the_flag_is_never_placed_without_it() -> None:
    """Even if the state said otherwise, the server refuses without confirm_high_value (defence in depth)."""
    rig = Rig(*order_steps(qty=2), price=1300)
    await rig.say("order two of the big platter")
    assert rig.state.pending_preview is not None
    rig.state.pending_preview.needs_high_value = False  # simulate a bug in the state
    result = await rig.say("yes")
    assert rig.shop.orders == [] and "HIGH_VALUE_NOT_CONFIRMED" in result.text


# ---- expiry -----------------------------------------------------------------------------------


async def test_an_expired_preview_gets_a_fresh_preview_and_a_new_question() -> None:
    rig = Rig(*order_steps())
    await rig.say("order a pav bhaji")
    rig.clock.advance(11)
    result = await rig.say("yes")
    assert "place_order" not in rig.shop.names()
    assert rig.shop.names().count("preview_order") == 2
    assert result.text.startswith("That preview has expired") and 'Reply "yes" to confirm' in result.text
    assert rig.state.pending_preview is not None and rig.state.pending_preview.confirmation_id == "CONF-2-SECRET"
    await rig.say("yes")
    assert rig.shop.args_of("place_order")[0]["confirmation_id"] == "CONF-2-SECRET"


async def test_server_side_expiry_also_leads_to_a_fresh_preview_not_an_order() -> None:
    rig = Rig(*order_steps())
    await rig.say("order a pav bhaji")
    rig.shop.expired_ids.add("CONF-1-SECRET")  # the server's clock says expired, ours does not
    result = await rig.say("yes")
    assert rig.shop.orders == [] and "fresh one" in result.text
    assert rig.state.pending_preview is not None and rig.state.pending_preview.confirmation_id == "CONF-2-SECRET"


async def test_a_refused_placement_is_reported_and_forgotten() -> None:
    rig = Rig(*order_steps())
    await rig.say("order a pav bhaji")
    rig.shop.force["place_order"] = ToolResult.failure("RESTAURANT_CLOSED", "Urban Junction 109 is closed.")
    result = await rig.say("yes")
    assert "closed" in result.text and rig.state.pending_preview is None and result.placed_order_id is None


# ---- cancelling -------------------------------------------------------------------------------


async def placed_rig() -> Rig:
    rig = Rig(*order_steps())
    await rig.say("order a pav bhaji")
    await rig.say("yes")
    return rig


async def test_cancel_asks_first_and_only_a_clear_yes_cancels() -> None:
    rig = await placed_rig()
    rig.script(call(("request_cancel", {"order_id": "ORD-1"})), say("Let me check."))
    ask = await rig.say("cancel my order")
    assert "cancel order ORD-1" in ask.text and rig.shop.args_of("cancel_order") == []
    assert rig.state.pending_cancel is not None
    done = await rig.say("yes")
    assert rig.shop.args_of("cancel_order") == [{"order_id": "ORD-1"}]
    assert "CANCELLED" in done.text and done.cancelled_order_id == "ORD-1" and rig.state.pending_cancel is None


@pytest.mark.parametrize("answer", ["no", "ok", "yes?", "keep it"])
async def test_without_a_clear_yes_nothing_is_cancelled(answer: str) -> None:
    rig = await placed_rig()
    rig.script(call(("request_cancel", {"order_id": "ORD-1"})), say("Let me check."), say("Alright, it stays."))
    await rig.say("cancel my order")
    await rig.say(answer)
    assert rig.shop.args_of("cancel_order") == []


async def test_cancel_is_refused_in_code_when_the_order_is_already_on_its_way() -> None:
    rig = await placed_rig()
    rig.shop.order_status = "OUT_FOR_DELIVERY"
    rig.script(call(("request_cancel", {"order_id": "ORD-1"})), say("It is already out for delivery, so it cannot be cancelled."))
    result = await rig.say("cancel my order")
    assert rig.state.pending_cancel is None and "cancel order" not in result.text
    assert "CANCEL_NOT_ALLOWED" in rig.llm.calls[-1]["messages"][-1]["content"]


async def test_cancel_request_for_an_unknown_order_is_an_error_for_the_model() -> None:
    rig = Rig(call(("request_cancel", {"order_id": "NOPE"})), say("I cannot find that order."))
    await rig.say("cancel order NOPE")
    assert rig.state.pending_cancel is None and "ORDER_NOT_FOUND" in rig.llm.calls[1]["messages"][-1]["content"]


async def test_one_open_question_at_a_time() -> None:
    rig = await placed_rig()
    rig.script(*order_steps(), call(("request_cancel", {"order_id": "ORD-1"})), say("OK."))
    await rig.say("another pav bhaji")
    assert rig.state.pending_preview is not None
    await rig.say("actually cancel the first order")
    assert rig.state.pending_cancel is not None and rig.state.pending_preview is None


# ---- limits (change 1) ------------------------------------------------------------------------


async def test_limits_come_from_the_latest_search_and_survive_until_an_order_is_placed() -> None:
    rig = Rig(*order_steps(), call(("search_restaurants", {"query": "dosa"})), say("Found some."), call(("search_restaurants", {"max_price": 200})), say("ok"))
    await rig.say("order a pav bhaji under 250 in 35 minutes")
    assert rig.state.limits == Limits(max_price=250, max_eta_min=35)
    await rig.say("show me dosa too")  # a search without limits keeps the old ones
    assert rig.state.limits == Limits(max_price=250, max_eta_min=35)
    await rig.say("make it under 200")  # the user changes one
    assert rig.state.limits == Limits(max_price=200, max_eta_min=35)


async def test_a_preview_over_the_time_limit_says_so_plainly_and_the_model_gets_the_same_fact() -> None:
    rig = Rig(*order_steps(), eta_min=44)
    result = await rig.say("order a pav bhaji in 35 minutes")
    assert "Heads up: 44 min, over your 35 min limit" in result.text
    preview_reply = next(m for m in rig.llm.calls[3]["messages"] if m["role"] == "tool" and "limit_check" in m["content"] and "eta_min" in m["content"])
    assert "44 min, over your 35 min limit" in preview_reply["content"]
    shown = [e for e in rig.events if e.type == "preview"]
    assert shown and shown[0].notes == ["44 min, over your 35 min limit"]  # type: ignore[union-attr]


async def test_a_limit_warning_is_not_a_block_the_user_can_still_say_yes() -> None:
    rig = Rig(*order_steps(), eta_min=44)
    await rig.say("order a pav bhaji in 35 minutes")
    result = await rig.say("yes")
    assert result.placed_order_id == "ORD-1" and rig.state.limits == Limits()


async def test_a_preview_over_the_budget_says_so() -> None:
    rig = Rig(*order_steps(qty=3, max_price=300))
    result = await rig.say("three pav bhaji under 300")
    assert "Total: Rs 414" in result.text and "Heads up: Rs 414, over your Rs 300 budget" in result.text


async def test_within_limits_there_is_no_warning() -> None:
    rig = Rig(*order_steps())
    result = await rig.say("order a pav bhaji under 250 in 35 minutes")
    assert "over your" not in result.text


async def test_cart_results_carry_the_same_limit_check_for_the_model() -> None:
    rig = Rig(*order_steps(qty=2, max_price=250))
    await rig.say("two pav bhaji under 250")
    cart_reply = next(m for m in rig.llm.calls[2]["messages"] if m["role"] == "tool" and '"subtotal"' in m["content"])
    assert "Rs 276, over your Rs 250 budget" in cart_reply["content"]


# ---- step limit, errors, failures -------------------------------------------------------------


async def test_eight_tool_rounds_then_a_graceful_message() -> None:
    rig = Rig(*[call(("view_cart", {})) for _ in range(9)])
    result = await rig.say("keep looking at my cart")
    assert len(rig.llm.calls) == 8 and len(rig.llm.steps) == 1  # the 9th scripted step was never asked for
    assert result.ended_by == "step_limit" and result.text == render.STEP_LIMIT_TEXT
    assert_history_is_valid(rig.state.messages) and rig.state.messages[-1]["role"] == "assistant"


async def test_a_preview_made_in_the_last_round_is_still_shown_to_the_user() -> None:
    steps = [call(("search_restaurants", {})) for _ in range(6)] + [call(("add_to_cart", {"dish_id": "D2710"})), call(("preview_order", {})), call(("view_cart", {}))]
    rig = Rig(*steps)
    result = await rig.say("order a pav bhaji")
    assert result.ended_by == "step_limit" and "Order preview" in result.text  # never a pending preview the user did not see


async def test_a_tool_error_goes_back_to_the_model_as_json_and_it_recovers() -> None:
    rig = Rig(call(("add_to_cart", {"dish_id": "D1"})), say("That dish has peanut, so I cannot add it. Which other dish would you like?"))
    rig.shop.force["add_to_cart"] = ToolResult.failure("ALLERGEN_CONFLICT", "D1 contains peanut", {"allergens": ["peanut"]})
    result = await rig.say("add D1")
    seen = json.loads(rig.llm.calls[1]["messages"][-1]["content"])
    assert seen["code"] == "ALLERGEN_CONFLICT" and seen["details"] == {"allergens": ["peanut"]}
    assert "peanut" in result.text and result.ended_by == "answer"


async def test_unparseable_arguments_are_reported_to_the_model_not_executed() -> None:
    from app.agent.llm import LLMResult, ToolCall

    bad = LLMResult(
        text="", tool_calls=[ToolCall(id="c1", name="add_to_cart", arguments_error="arguments were not valid JSON")],
        assistant_message={"role": "assistant", "tool_calls": [{"id": "c1", "type": "function", "function": {"name": "add_to_cart", "arguments": "{oops"}}]},
        model="fake", prompt_tokens=1, completion_tokens=1, cost_usd=0, latency_ms=1, attempts=1,
    )  # fmt: skip
    rig = Rig(bad, say("Let me try again."))
    await rig.say("add something")
    assert "add_to_cart" not in rig.shop.names() and "INVALID_INPUT" in rig.llm.calls[1]["messages"][-1]["content"]


async def test_a_dead_tool_server_is_an_error_result_not_a_crash() -> None:
    rig = Rig(call(("view_cart", {})), say("I could not reach the cart just now."))
    rig.shop.force["view_cart"] = ToolResult.failure("TOOL_UNAVAILABLE", "The ordering system did not answer.")
    result = await rig.say("show my cart")
    assert result.ended_by == "answer"


# ---- LLM layer inside the loop ----------------------------------------------------------------


async def test_a_429_on_the_primary_falls_back_and_the_turn_still_answers(tmp_path: Path) -> None:
    llm, fake, _ = make_llm(tmp_path, [rate_limit()] * 4 + [reply("Hello! What would you like to eat?")])
    rig = Rig(llm=llm)
    result = await rig.say("hi there")
    assert result.text.startswith("Hello") and result.llm_calls[0].fell_back and result.llm_calls[0].model == FALLBACK
    assert result.llm_calls[0].attempts == 5


async def test_budget_stop_ends_the_turn_with_a_clear_message_and_a_valid_history(tmp_path: Path) -> None:
    llm, fake, _ = make_llm(tmp_path, [reply()])
    llm.ledger.record(FALLBACK, 1, 1, 1.85, 1)
    rig = Rig(llm=llm)
    result = await rig.say("hi")
    assert result.ended_by == "budget" and result.text == render.BUSY_TEXT and fake.calls == []
    assert "budget" not in result.text.lower() and "$" not in result.text
    assert rig.state.messages[-1]["role"] == "assistant"


async def test_all_models_down_is_a_polite_message_not_a_crash(tmp_path: Path) -> None:
    llm, _, _ = make_llm(tmp_path, [rate_limit()] * 8)
    rig = Rig(llm=llm)
    result = await rig.say("hi")
    assert result.ended_by == "llm_down" and result.text == render.BUSY_TEXT


# ---- events and records -----------------------------------------------------------------------


async def test_events_and_per_turn_records() -> None:
    rig = Rig(*order_steps())
    result = await rig.say("order a pav bhaji")
    kinds = [e.type for e in rig.events]
    assert kinds[0] == "tool_start" and kinds[-2:] == ["text", "done"] and "preview" in kinds and kinds.count("tool_start") == kinds.count("tool_end")
    done = rig.events[-1]
    assert done.llm_calls == 4 and done.prompt_tokens == 400 and round(done.cost_usd, 3) == 0.004  # type: ignore[union-attr]
    assert [t.name for t in result.tool_calls] == ["search_restaurants", "add_to_cart", "preview_order"]
    assert len(result.llm_calls) == 4 and result.llm_calls[0].model == "fake/model"


async def test_the_history_holds_a_marker_not_the_rendered_preview() -> None:
    """A model that sees an old preview in its history copies it into later replies (seen in the real runs)."""
    rig = Rig(*order_steps(), say("Anything else?"))
    first = await rig.say("order a pav bhaji")
    assert "Order preview from" in first.text  # the user sees it
    stored = rig.state.messages[-1]["content"]
    assert "Order preview from" not in stored and "Total: Rs" not in stored
    assert "showed the user the order preview" in stored and "I picked the Pav Bhaji." in stored
    await rig.say("what else is nearby?")  # the model's next call must not see the rendered block either
    assert "Order preview from" not in json.dumps(rig.llm.calls[-1]["messages"])


# ---- "yes" is safe to repeat (D-30) -----------------------------------------------------------


async def test_no_answer_from_place_order_keeps_the_preview_and_a_second_yes_places_once() -> None:
    rig = Rig(*order_steps())
    await rig.say("order pav bhaji")
    rig.shop.force["place_order"] = ToolResult.failure("TOOL_TIMEOUT", "no answer")
    first = await rig.say("yes")
    assert first.text == render.UNCONFIRMED_TEXT and first.state.pending_preview is not None
    second = await rig.say("yes")
    assert second.placed_order_id == "ORD-1" and rig.shop.orders == ["ORD-1"]


async def test_an_already_used_confirmation_says_the_order_was_placed() -> None:
    rig = Rig(*order_steps())
    await rig.say("order pav bhaji")
    rig.shop.force["place_order"] = ToolResult.failure("CONFIRMATION_USED", "used")
    result = await rig.say("yes")
    assert result.text == render.ALREADY_PLACED_TEXT and result.state.pending_preview is None
