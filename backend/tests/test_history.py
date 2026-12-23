"""The history cap (D-31): whole turns are dropped, the saved history keeps everything."""

import asyncio
from typing import Any

import pytest

from app.agent import history
from app.agent.grounding import NOTE_HEAD
from app.agent.loop import Genie
from app.agent.state import ConversationState
from tests.agent_fakes import Clock, FakeShop, ScriptedLLM, call, say


def turn(n: int, size: int = 100) -> list[dict[str, Any]]:
    """A turn with one tool call and its result."""
    return [
        {"role": "user", "content": f"message {n}"},
        {"role": "assistant", "tool_calls": [{"id": f"c{n}", "type": "function", "function": {"name": "f", "arguments": "{}"}}]},
        {"role": "tool", "tool_call_id": f"c{n}", "content": "x" * size},
        {"role": "assistant", "content": f"reply {n}"},
    ]


def users(messages: list[dict[str, Any]]) -> list[str]:
    return [m["content"] for m in messages if m["role"] == "user"]


def test_everything_is_sent_while_it_fits() -> None:
    messages = turn(1) + turn(2)
    assert history.recent(messages, history.MAX_HISTORY_CHARS) == messages
    assert history.recent([], 10) == []


@pytest.mark.parametrize("max_chars", [0, 100, 300, 600, 900, 1500])
def test_only_whole_turns_are_dropped_oldest_first(max_chars: int) -> None:
    messages = turn(1) + turn(2) + turn(3)
    sent = history.recent(messages, max_chars)
    assert sent in (messages, messages[4:], messages[8:])  # always starts at a turn, always has the current one


def test_the_current_turn_goes_even_when_it_is_too_big() -> None:
    messages = turn(1) + turn(2, size=5000)
    assert history.recent(messages, 100) == messages[4:]


def test_a_rewrite_request_is_not_the_start_of_a_turn() -> None:
    current = turn(2, size=5000) + [{"role": "user", "content": NOTE_HEAD + "Write your reply again."}]
    assert history.recent(turn(1) + current, 100) == current


def test_the_model_gets_the_recent_turns_and_the_state_keeps_all(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(history, "MAX_HISTORY_CHARS", 1500)
    llm = ScriptedLLM(*[step for _ in range(4) for step in (call(("search_restaurants", {})), say("Here you go."))])
    genie = Genie(llm, FakeShop(Clock()), now=Clock())

    async def four_turns() -> ConversationState:
        state = ConversationState()
        for n in range(1, 5):
            state = (await genie.run_turn(state, f"spicy food number {n}")).state
        return state

    state = asyncio.run(four_turns())
    sent = llm.calls[-1]["messages"]
    assert sent[0]["role"] == "system" and sent[1]["content"] == "spicy food number 4"
    assert [m["role"] for m in sent[1:]] == ["user", "assistant", "tool"]  # the call kept its result
    assert users(state.messages) == [f"spicy food number {n}" for n in range(1, 5)]
