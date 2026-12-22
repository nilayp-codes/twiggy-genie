"""The confirmation gate as pure functions: what counts as a yes, and when an order may be placed."""

from datetime import timedelta

import pytest

from app.agent.gate import (
    Decision, classify_reply, decide, is_bare_consent_attempt, limit_warnings, normalise, state_note,
)  # fmt: skip
from app.agent.state import ConversationState, Limits, PendingCancel, PendingPreview
from tests.agent_fakes import START

CLEAR_YES = [
    "yes", "Yes", "YES!", "yes.", "  yes  ", "confirm", "Confirm.", "place it", "Place the order", "go ahead",
    "haan", "Haan!", "ha", "kar do", "Haan, kar do.", "haan kar do", "हाँ", "yes please",
]  # fmt: skip
NOT_YES = [
    "yes but make it two", "yes?", "Yes ?", "ok", "okay", "OK!", "sure", "fine", "hmm", "yes and add a coke",
    "yess", "y", "ye", "yes no", "no", "nahi", "", "   ", "what is the eta", "make it two", "haan lekin do kar do",
    "confirm?", "I said no", "maybe", "not yes", "yes! actually no",
]  # fmt: skip


@pytest.mark.parametrize("text", CLEAR_YES)
def test_clear_yes(text: str) -> None:
    assert classify_reply(text) == "yes"


@pytest.mark.parametrize("text", NOT_YES)
def test_not_a_yes(text: str) -> None:
    assert classify_reply(text) != "yes"


@pytest.mark.parametrize("text", ["no", "No.", "nope", "nahi", "no thanks", "stop"])
def test_clear_no(text: str) -> None:
    assert classify_reply(text) == "no"


def test_normalise_strips_punctuation_and_case() -> None:
    assert normalise("  Haan,  KAR do! ") == "haan kar do"


@pytest.mark.parametrize("text", ["ok", "okay", "yes?", "sure", "ok yes", "hmm ok", "fine"])
def test_bare_consent_attempts_get_a_re_ask(text: str) -> None:
    assert is_bare_consent_attempt(text)


@pytest.mark.parametrize("text", ["yes but make it two", "what is the delivery time", "make it two", "swap the paneer for something milder"])
def test_longer_messages_are_not_bare_consent(text: str) -> None:
    assert not is_bare_consent_attempt(text)


def preview(shown_turn: int = 1, total: int = 300, hv: bool = False, minutes: int = 10) -> PendingPreview:
    return PendingPreview(
        confirmation_id="CID", total=total, eta_min=30, needs_high_value=hv,
        expires_at=START + timedelta(minutes=minutes), shown_turn=shown_turn,
    )  # fmt: skip


def state(turn: int = 2, **kw: object) -> ConversationState:
    return ConversationState(turn=turn, **kw)  # type: ignore[arg-type]


def kind(st: ConversationState, text: str) -> str:
    return decide(st, text, START).kind


def test_yes_after_an_earlier_preview_places_the_order() -> None:
    assert decide(state(pending_preview=preview()), "yes", START) == Decision(kind="place")


def test_yes_with_no_preview_is_just_a_message_for_the_model() -> None:
    assert kind(state(), "yes") == "model"


def test_yes_in_the_same_turn_as_the_preview_does_not_place() -> None:
    assert kind(state(turn=1, pending_preview=preview(shown_turn=1)), "yes") == "model"


@pytest.mark.parametrize("text", NOT_YES)
def test_nothing_that_is_not_a_yes_places_an_order(text: str) -> None:
    assert kind(state(pending_preview=preview()), text) not in ("place", "ask_high_value")


def test_bare_ok_and_yes_question_get_a_re_ask_and_keep_the_preview() -> None:
    for text in ("ok", "yes?", "sure"):
        d = decide(state(pending_preview=preview()), text, START)
        assert d.kind == "reask_order" and not d.drop_pending


def test_other_messages_drop_the_open_question() -> None:
    d = decide(state(pending_preview=preview()), "yes but make it two", START)
    assert d.kind == "model" and d.drop_pending


def test_no_declines_the_order() -> None:
    assert kind(state(pending_preview=preview()), "no") == "decline_order"


def test_expired_preview_is_refreshed_not_placed() -> None:
    late = START + timedelta(minutes=11)
    assert decide(state(pending_preview=preview(minutes=10)), "yes", late).kind == "refresh_preview"


def test_preview_expires_exactly_at_expires_at() -> None:
    assert decide(state(pending_preview=preview(minutes=10)), "yes", START + timedelta(minutes=10)).kind == "refresh_preview"
    assert decide(state(pending_preview=preview(minutes=10)), "yes", START + timedelta(minutes=9, seconds=59)).kind == "place"


def test_high_value_first_yes_asks_again_second_yes_places_with_the_flag() -> None:
    st = state(pending_preview=preview(total=2500, hv=True))
    assert kind(st, "yes") == "ask_high_value"
    st.high_value_asked = True
    assert decide(st, "yes", START) == Decision(kind="place", confirm_high_value=True)


def test_a_normal_order_is_placed_without_the_high_value_flag() -> None:
    assert decide(state(pending_preview=preview(total=300)), "yes", START).confirm_high_value is False


def test_high_value_expired_preview_refreshes_before_asking() -> None:
    st = state(pending_preview=preview(total=2500, hv=True, minutes=1))
    assert decide(st, "yes", START + timedelta(minutes=5)).kind == "refresh_preview"


def test_cancel_needs_a_clear_yes_in_a_later_turn() -> None:
    st = state(pending_cancel=PendingCancel(order_id="ORD-1", asked_turn=1))
    assert kind(st, "yes") == "cancel"
    assert kind(st, "no") == "decline_cancel"
    assert kind(st, "ok") == "reask_cancel"
    assert kind(st, "yes but not right now please") == "model"
    same_turn = state(turn=1, pending_cancel=PendingCancel(order_id="ORD-1", asked_turn=1))
    assert kind(same_turn, "yes") == "model"


def test_limit_warnings_are_plain_and_only_when_exceeded() -> None:
    limits = Limits(max_price=250, max_eta_min=35)
    assert limit_warnings(limits, 276, 44) == ["Rs 276, over your Rs 250 budget", "44 min, over your 35 min limit"]
    assert limit_warnings(limits, 250, 35) == []
    assert limit_warnings(Limits(), 9999, 999) == []
    assert limit_warnings(limits, 100, None) == []


def test_state_note_only_when_a_question_is_open() -> None:
    assert state_note(state()) is None
    assert "awaits their explicit yes" in (state_note(state(pending_preview=preview())) or "")
    assert "cancel" in (state_note(state(pending_cancel=PendingCancel(order_id="O", asked_turn=1))) or "")
