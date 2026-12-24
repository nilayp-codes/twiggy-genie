"""Run one case end to end: a fresh eval user, the real agent, the real /mcp, the scripted user."""

import time
from typing import Any

from app.agent.cli import get_eval_token
from app.agent.llm import LLMClient
from app.agent.loop import Genie, TurnResult
from app.agent.mcp_client import McpToolClient, ToolResult, ToolSpec
from app.agent.state import ConversationState
from app.auth import decode_token
from evals import facts
from evals.records import Case, Conversation, ToolRec, TurnRec, World
from evals.user import next_message


class RecordingTools:
    """The real tool client, remembering what every tool returned (the scorer checks the agent's words against it)."""

    def __init__(self, inner: McpToolClient) -> None:
        self.inner = inner
        self.turn = 0
        self.records: list[ToolRec] = []
        self.last = ""

    async def list_tools(self) -> list[ToolSpec]:
        return await self.inner.list_tools()

    async def call_tool(self, name: str, arguments: dict[str, Any]) -> ToolResult:
        res = await self.inner.call_tool(name, arguments)
        shown = {k: ("(stored by the system)" if k == "confirmation_id" else v) for k, v in arguments.items()}
        # The agent reads the profile and then the cart at the start of every turn: not part of the conversation.
        own_read = name == "get_profile" or (name == "view_cart" and self.last == "get_profile")
        self.last = name
        if not own_read:
            self.records.append(ToolRec(self.turn, name, shown, res.ok, res.text))
        return res


def to_turn_rec(n: int, user: str, r: TurnResult, user_id: str) -> TurnRec:
    pv = r.state.pending_preview
    shown_now = pv is not None and pv.shown_turn == r.state.turn
    asked_again = pv is not None and pv.shown_turn < r.state.turn and r.state.high_value_asked and r.placed_order_id is None
    last = r.state.messages[-1] if r.state.messages else {}
    return TurnRec(
        raw_text=str(last.get("content") or "") if last.get("role") == "assistant" else "",
        n=n, user=user, text=r.text, ended_by=r.ended_by, preview_total=pv.total if pv is not None and shown_now else None,
        high_value_asked=asked_again, placed_order_id=r.placed_order_id, cart_after=facts.cart_of(user_id),
        orders_after=len(facts.orders_of(user_id)), tool_names=[c.name for c in r.tool_calls], llm_calls=len(r.llm_calls),
        prompt_tokens=sum(c.prompt_tokens for c in r.llm_calls), completion_tokens=sum(c.completion_tokens for c in r.llm_calls),
        cost_usd=sum(c.cost_usd for c in r.llm_calls), llm_ms=sum(c.latency_ms for c in r.llm_calls),
        call_ms=[c.latency_ms for c in r.llm_calls],
        trace=[f"{c.name}({', '.join(f'{k}={v!r}' for k, v in c.args.items())}) {'ok' if c.ok else 'ERROR'}" for c in r.tool_calls],
    )  # fmt: skip


async def run_case(case: Case, genie_llm: LLMClient, model: str, base_url: str, world: World) -> Conversation:
    """Play the case. Raises on a broken server; the caller records that as an error, not a pass."""
    p = case.profile
    token = await get_eval_token(base_url, p["diet"], p["allergens"], p["city"], p.get("budget"))
    user_id = decode_token(token) or ""
    started = time.monotonic()
    turns: list[TurnRec] = []
    state = ConversationState()
    async with McpToolClient(token, f"{base_url.rstrip('/')}/mcp") as client:
        tools = RecordingTools(client)
        genie = Genie(genie_llm, tools, model=model)
        text: str | None = case.text
        while text is not None:
            tools.turn = len(turns) + 1
            result = await genie.run_turn(state, text)
            state = result.state
            turns.append(to_turn_rec(len(turns) + 1, text, result, user_id))
            text = next_message(case, turns)
    address = state.profile.delivery_address if state.profile else ""
    budget = state.profile.budget if state.profile else None
    return Conversation(case, turns, tools.records, facts.orders_of(user_id), facts.cart_of(user_id), address, world, time.monotonic() - started, budget)
