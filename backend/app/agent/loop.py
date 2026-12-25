"""The agent loop (D-4, D-24): hand-written, no framework.

One call = one user message:  run_turn(state, text) -> TurnResult (with the new state).

    gate decision  --"model"-->  about past orders? (usual.py)  --yes-->  code calls the tools, no LLM
                                 a quantity change, or a pick after "Something else"? --yes-->  code (edits.py)
                                 nothing to search on ("kuch bhi")? --yes-->  code asks one question
                                 --no-->  LLM  <->  tools (up to 8 rounds)  -->  final text
                   --other----->  code answers (place / cancel / ask again), no LLM

The model never sees `place_order` or `cancel_order`. Code calls them, with the confirmation id
that it stored itself when a preview was shown (gate.py decides when).
"""

import json
import logging
import re
import time
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import datetime
from typing import Any, Literal, Protocol

from pydantic import BaseModel, Field, ValidationError

from app.agent import blocked, edits, gate, grounding, history, listing, quick, reading, render, script, similar, usual
from app.agent.budget import BudgetExceeded
from app.agent.events import Done, Emit, PreviewShown, TextOut, ToolEnd, ToolStart, no_emit
from app.agent.llm import LLMRequestError, LLMResult, LLMUnavailable
from app.agent.mcp_client import ToolClient, ToolResult, ToolSpec
from app.agent.prompts import build_system_prompt
from app.agent.state import ConversationState, Limits, PendingCancel, PendingPreview, PendingSwap, PendingUsual
from app.agent.tools import CART_CHANGING, CART_RESULTS, WITHHELD, tools_for_model
from app.clock import utcnow
from app.schemas import OptionView, OrderView, PreviewResult, ProfileView, QuickReply, UsualOrder, UsualOrdersResult

EndedBy = Literal["answer", "gate", "step_limit", "budget", "llm_down"]
REFRESH_CODES = frozenset({"CONFIRMATION_EXPIRED", "CART_CHANGED", "CONFIRMATION_INVALID"})
CANCELLABLE = frozenset({"PLACED", "ACCEPTED"})
# The tool call got no answer, so we do not know whether it ran.
NO_ANSWER_CODES = frozenset({"TOOL_TIMEOUT", "TOOL_UNAVAILABLE"})
logger = logging.getLogger(__name__)
PREVIEW_MARKER = "[The system then showed the user the order preview and asked for their confirmation.]"
CANCEL_MARKER = "[The system then asked the user to confirm the cancellation.]"
# The model sees those markers in its history and sometimes writes one back (seen on Gemini).
_COPIED_MARKER = re.compile(r"[ \t]*\[\s*The system [^\]]*\]")
# Tools that are held back when the user only asked to see dishes ("options dikhao").
SHOW_BLOCKED = CART_CHANGING | {"preview_order"}
MAX_HITS = 50  # restaurants in one search: the tool's own maximum
# A cart tool refused because of the profile: the user is told (blocked.py).
PROFILE_CODES = frozenset({"ALLERGEN_CONFLICT", "DIET_CONFLICT"})
NO_USUAL_NOTE = (
    "The user has no past orders, and the app has already told them there is no usual yet. Do not mention it and "
    "do not call get_usual_orders. Handle the rest of their message: search for it, and if it exists and they are "
    "ordering it, add the best match and call preview_order."
)
_PAST_TALK = re.compile(r"\busual\b|past order|purana order|pichla order", re.I)
# The model repeating a budget warning that the preview card already carries.
BUDGET_TALK = re.compile(r"\bbudget\b|बजट|\b(over|above) your (Rs|₹)", re.I)


class ChatModel(Protocol):
    """What the loop needs from the LLM layer (LLMClient, or a scripted fake in tests)."""

    async def chat(self, messages: list[dict[str, Any]], tools: list[dict[str, Any]] | None = None, *, model: str | None = None) -> LLMResult: ...


class LLMCallRecord(BaseModel):
    model: str
    fell_back: bool
    prompt_tokens: int
    completion_tokens: int
    cost_usd: float
    latency_ms: int
    attempts: int


class ToolRecord(BaseModel):
    name: str
    args: dict[str, Any]
    ok: bool
    ms: int


class TurnResult(BaseModel):
    state: ConversationState
    text: str
    ended_by: EndedBy
    llm_calls: list[LLMCallRecord]
    tool_calls: list[ToolRecord]
    placed_order_id: str | None = None
    cancelled_order_id: str | None = None
    # `text` without the rendered preview block, for a screen that draws the preview as its own card.
    card_text: str | None = None  # None when this turn opened no preview
    confirm_total: int | None = None  # the amount the second "yes" is being asked for (above Rs 2,000)
    # For a screen with rows and buttons. `text` says the same without them.
    options: list[OptionView] = Field(default_factory=list)
    quick: list[QuickReply] = Field(default_factory=list)


@dataclass
class _Turn:
    """Things that live for one user message only (not part of the saved state)."""

    emit: Emit
    llm_calls: list[LLMCallRecord] = field(default_factory=list)
    tool_calls: list[ToolRecord] = field(default_factory=list)
    searched: bool = False  # a search_restaurants call already ran in this turn (see _remember_limits)
    preview_text: str | None = None  # the rendered preview + question, to append to the final text
    cancel_text: str | None = None
    ask_text: str | None = None  # "which dish should it replace?", asked while the model was working
    errors: set[str] = field(default_factory=set)  # error codes the tools returned
    came_up_empty: bool = False  # a lookup found nothing, or the place only in another city
    done_line: str | None = None  # a change code made before the model got the message
    done_note: str | None = None  # the same, for the model
    placed_order_id: str | None = None
    cancelled_order_id: str | None = None
    # Read from the user's message by code (reading.py).
    lang: reading.Lang = "en"
    said: str = ""  # the user's message, lower-cased
    not_found: str | None = None  # a cuisine the user named that this city does not have
    language_note: str | None = None
    show_only: bool = False
    wants_other: bool = False  # "something else" with food in the cart
    choice: bool = False
    allergens_asked: bool = False
    details_asked: bool = False
    wants_order: bool = False
    searches: list[tuple[set[str], int]] = field(default_factory=list)  # (dish ids returned, dishes matched)
    budget_on_card: bool = False
    read_back: set[str] = field(default_factory=set)  # dishes of a cart or order result read this turn
    refused: list[dict[str, Any]] = field(default_factory=list)  # details of cart calls the profile blocked
    no_usual: bool = False  # the message named a usual and there is no past order
    acted: bool = False  # a cart or order tool succeeded, so the reply may say what was done
    dessert_ok: bool = False  # something sweet was asked for, now or just before
    surprise: bool = False  # "surprise me", "kuch bhi": three options to choose from, not one
    tracked: list[dict[str, Any]] = field(default_factory=list)  # orders read with track_order
    listed: list[str] = field(default_factory=list)  # the dishes offered as option lines, in order


def _read_message(emit: Emit, text: str, kept: reading.Lang) -> _Turn:
    """`kept`: the conversation's language, used when this message has none of its own."""
    own = reading.detect_language(text)
    return _Turn(
        emit=emit, said=text.lower(), lang=own or kept, language_note=reading.language_note(own or kept), show_only=reading.is_show_only(text),
        choice=reading.is_choice(text), allergens_asked=reading.asks_allergens(text), details_asked=reading.asks_details(text),
        wants_order=reading.wants_order(text), surprise=reading.is_vague(text),
    )  # fmt: skip


def summarise(name: str, res: ToolResult) -> str:
    """A few words for the tool trace."""
    d = res.data
    if not res.ok:
        return f"error {d.get('code', '')}"
    if name == "search_restaurants":
        return f"{d.get('total_matches', 0)} restaurants, {d.get('total_dishes', 0)} dishes"
    if name == "get_menu":
        return f"{len(d.get('dishes', []))} dishes"
    if name in CART_RESULTS:
        return f"Rs {d.get('subtotal', 0)}, {d.get('item_count', 0)} items"
    if name == "preview_order":
        return f"total Rs {d.get('total')}, {d.get('eta_min')} min"
    return str(d.get("status", "ok"))


class Genie:
    """One agent for one signed-in user. Holds no conversation: that is the state passed to run_turn."""

    def __init__(
        self,
        llm: ChatModel,
        tools: ToolClient,
        *,
        model: str | None = None,
        max_rounds: int = 8,
        now: Callable[[], datetime] = utcnow,
    ) -> None:
        self._llm = llm
        self._tools = tools
        self._model = model
        self._max_rounds = max_rounds
        self._now = now
        self._specs: list[ToolSpec] | None = None

    async def run_turn(self, state: ConversationState, user_text: str, emit: Emit = no_emit) -> TurnResult:
        st = state.model_copy(deep=True)
        st.turn += 1
        ctx = _read_message(emit, user_text, st.lang)
        st.lang = ctx.lang
        await self._refresh_profile(st)
        await self._refresh_cart(st)
        decision = gate.decide(st, user_text, self._now())
        _start_or_end_swap(st, ctx, user_text)
        ctx.surprise = ctx.surprise and not listing.DISH_ID.search(_last_said(st))  # after a list it means "you pick"
        if decision.drop_pending:
            st.forget_open_questions()
        ended: EndedBy
        try:
            job = usual.job_for(st, user_text) if decision.kind == "model" else None
            st.pending_usual = None  # an offer of past orders is answered by the next message or not at all
            edit = edits.job_for(st, user_text) if decision.kind == "model" and job is None else None
            st.pending_pick = None  # so is "which dish?"
            if job is not None:
                text, ended = await self._usual_turn(st, ctx, job, user_text), "gate"
            elif decision.kind == "model" and reading.asks_updated_order(user_text):
                text, ended = await self._updated_order(st, ctx, user_text), "gate"
            elif edit is not None:
                text, ended = await self._edit_turn(st, ctx, edit, user_text)
            elif decision.kind == "model" and ctx.wants_other:
                text, ended = await self._something_else(st, ctx, user_text), "gate"
            elif decision.kind == "model" and _was_asked_what(st) and ctx.surprise and (picks := await self._surprise(st, ctx, user_text)):
                text, ended = picks, "gate"
            elif decision.kind == "model" and _is_vague(st, decision, user_text):
                text, ended = _ask_what(st, ctx, user_text), "gate"
            elif decision.kind == "model":
                text, ended = await self._model_turn(st, ctx, user_text)
            else:
                text, ended = await self._gate_turn(st, ctx, decision, user_text), "gate"
        except BudgetExceeded as exc:
            logger.warning("turn stopped by the spend guard: %s", exc)  # never shown to the user
            text, ended = self._close_turn(st, ctx, render.BUSY_TEXT), "budget"
        except (LLMUnavailable, LLMRequestError) as exc:
            logger.warning("turn ended, no model: %s", exc)
            text, ended = self._close_turn(st, ctx, render.BUSY_TEXT), "llm_down"
        # The card has the order and its buttons, so the question above it is a short one.
        short = render.say("short_question", ctx.lang)
        card_text = listing.hide_ids(text.replace(ctx.preview_text, short), st) if ctx.preview_text else None
        options = listing.option_views(text, ctx.listed, st)
        st.offered_ids = list(ctx.listed)
        if st.swap is not None and ctx.listed:
            st.swap.offered = list(ctx.listed)
        text = listing.hide_ids(text, st)  # ids stay in the history and the trace, never on screen
        await emit(TextOut(text=text))
        await emit(self._done(ended, ctx))
        return TurnResult(
            state=st, text=text, ended_by=ended, llm_calls=ctx.llm_calls, tool_calls=ctx.tool_calls,
            placed_order_id=ctx.placed_order_id, cancelled_order_id=ctx.cancelled_order_id, card_text=card_text,
            confirm_total=st.pending_preview.total if st.pending_preview and st.high_value_asked else None,
            options=options, quick=_quick_replies(st, ctx, options),
        )  # fmt: skip

    # ---- the model's turn -------------------------------------------------------------------

    async def _model_turn(self, st: ConversationState, ctx: _Turn, user_text: str) -> tuple[str, EndedBy]:
        st.messages.append({"role": "user", "content": user_text})
        ctx.dessert_ok = any(reading.asks_dessert(t) for t in _recent_user_messages(st))
        if reading.mentions_past(user_text):
            await self._check_usual(st, ctx)
        tools = tools_for_model(await self._tool_specs())
        if ctx.show_only:
            tools = [t for t in tools if t["function"]["name"] not in SHOW_BLOCKED]
        corrected = False  # at most one rewrite request per turn (grounding.py)
        for _ in range(self._max_rounds):
            extra = (ctx.done_note, NO_USUAL_NOTE if ctx.no_usual else None)
            note = "\n".join(n for n in (gate.state_note(st), ctx.language_note, *extra) if n)
            system = build_system_prompt(st.profile, note or None)
            sent = history.recent(st.messages, history.MAX_HISTORY_CHARS)
            result = await self._llm.chat([{"role": "system", "content": system}, *sent], tools, model=self._model)
            ctx.llm_calls.append(_record(result))
            st.messages.append(dict(result.assistant_message))
            if not result.tool_calls:
                draft = _backed(st, ctx, result.text)
                problem = self._audit(st, ctx, draft)
                if problem and not corrected:
                    corrected = True
                    st.messages.append({"role": "user", "content": grounding.correction_note(problem)})
                    continue
                text = self._repaired(st, ctx, draft, problem) if problem else draft
                final = self._compose(st, ctx, text)
                # The history keeps the model's words (ids included) plus a marker, not the rendered preview:
                # a model that sees an old preview in its history copies that block into later replies.
                st.messages[-1]["content"] = self._compose(st, ctx, text, for_history=True)
                st.shown_ids = listing.DISH_ID.findall(st.messages[-1]["content"]) or st.shown_ids
                return final, "answer"
            for call in result.tool_calls:
                content = await self._run_model_tool(st, ctx, call.name, call.arguments, call.arguments_error)
                st.messages.append({"role": "tool", "tool_call_id": call.id, "content": content})
            # The user picked a dish ("option 2") and its preview is open. _tidy throws away whatever the
            # model would say now (the card is the answer), so that last call is not made.
            if ctx.choice and ctx.preview_text:
                return self._close_turn(st, ctx, ""), "answer"
        return self._close_turn(st, ctx, render.STEP_LIMIT_TEXT), "step_limit"

    async def _check_usual(self, st: ConversationState, ctx: _Turn) -> None:
        """"Mera usual aur ek lassi": with no past orders the user is told, and the rest still goes on."""
        res = await self._call(ctx, "get_usual_orders", {"limit": 1})
        if res.ok and not res.data.get("orders"):
            ctx.no_usual = True

    async def _run_model_tool(self, st: ConversationState, ctx: _Turn, name: str, args: dict[str, Any], bad_args: str | None) -> str:
        """Run one tool the model asked for and return the text the model will read."""
        if bad_args is not None:
            return ToolResult.failure("INVALID_INPUT", f"Your arguments for {name} were rejected: {bad_args}.").text
        if name in WITHHELD:
            return ToolResult.failure(
                "TOOL_NOT_AVAILABLE",
                f"You cannot call {name}. The system places and cancels orders itself after the user says a clear yes.",
            ).text
        if ctx.show_only and name in SHOW_BLOCKED:
            return ToolResult.failure("SHOW_ONLY", "The user only asked to see dishes. Change nothing; list what you found.").text
        if name == "request_cancel":
            return await self._request_cancel(st, ctx, args)
        if name == "preview_order" and ctx.ask_text:
            return ToolResult.failure("ASK_FIRST", "The system is asking the user which dish to replace. Do not preview.").text
        if name == "add_to_cart" and _replaces(st, ctx, args):
            return await self._replace_for_model(st, ctx, args)
        res = await self._call(ctx, name, args)
        if not res.ok and name in CART_CHANGING and res.data.get("code") in PROFILE_CODES:
            ctx.refused.append(res.data.get("details") or {})
        return await self._after_tool(st, ctx, name, args, res)

    async def _after_tool(self, st: ConversationState, ctx: _Turn, name: str, args: dict[str, Any], res: ToolResult) -> str:
        """Code-side bookkeeping after a tool ran: limits, clearing a stale preview, storing a new one."""
        if not res.ok:
            return res.text
        ctx.acted = ctx.acted or name in CART_CHANGING or name == "track_order"
        if name == "track_order":
            ctx.tracked.append(res.data)
        if name in ("search_restaurants", "get_menu"):
            return self._after_search(st, ctx, name, args, res.data)
        _remember(st, res.data)
        ctx.read_back |= {str(i["dish_id"]) for i in res.data.get("items", [])}
        if name in CART_RESULTS:
            st.set_cart(res.data)
            st.cart_edited = False  # the model reads this result
        if name in CART_CHANGING:
            _forget_preview(st, ctx)  # any cart change voids the shown preview (D-23)
            st.swap = None  # "Something else" is answered by the next change to the cart
        if name == "preview_order":
            return await self._on_preview(st, ctx, res)
        if name in CART_RESULTS:
            return _checked_cart(st.limits, res)
        return res.text

    def _after_search(self, st: ConversationState, ctx: _Turn, name: str, args: dict[str, Any], data: dict[str, Any]) -> str:
        """A search or menu result: remember it, and give the model its copy (no desserts unless asked)."""
        if not (ctx.dessert_ok or reading.asks_dessert(f"{args.get('query', '')} {args.get('cuisine', '')}")):
            data = listing.without_desserts(data)
        _remember(st, data)
        if name == "search_restaurants":
            _remember_limits(st, ctx, args)
            ctx.not_found = ctx.not_found or _missing_cuisine(st, ctx, args, data)
        ctx.searches.append(listing.matched(data))
        return json.dumps(listing.for_model(data), ensure_ascii=False)

    async def _on_preview(self, st: ConversationState, ctx: _Turn, res: ToolResult) -> str:
        try:
            pv = PreviewResult.model_validate(res.data)
        except ValidationError:
            return ToolResult.failure("TOOL_ERROR", "preview_order returned something unexpected; nothing is pending.").text
        notes = self._show_preview(st, ctx, pv)
        await ctx.emit(PreviewShown(preview=_public_preview(pv), notes=notes))
        # The model reads the facts, not the confirmation id and not the "call place_order" hint.
        view = pv.model_dump(mode="json", exclude={"confirmation_id", "next_step"})
        view["next_step"] = "The system now shows this preview to the user and asks for their yes. Do not ask again and do not say it is placed."
        if notes:
            view["limit_check"] = notes
        return json.dumps(view, ensure_ascii=False)

    def _show_preview(self, st: ConversationState, ctx: _Turn, pv: PreviewResult) -> list[str]:
        """Remember `pv` as the one open question and prepare the text that shows it. Returns the limit notes.
        `pv.warnings` is trimmed in place: a limit the user stated replaces the profile's budget warning."""
        pv.warnings = gate.one_budget(pv.warnings, st.limits)
        notes = gate.limit_warnings(st.limits, pv.total, pv.eta_min)
        st.pending_preview = PendingPreview(
            confirmation_id=pv.confirmation_id, total=pv.total, eta_min=pv.eta_min,
            needs_high_value=pv.needs_high_value_confirmation, expires_at=pv.expires_at, shown_turn=st.turn,
            lines={i.dish_id: i.qty for i in pv.items},
        )  # fmt: skip
        st.high_value_asked = False
        st.pending_cancel = None  # one open question at a time
        ctx.cancel_text = None
        ctx.budget_on_card = any("budget" in n for n in [*notes, *pv.warnings])
        ctx.preview_text = f"{render.render_preview(pv, notes)}\n\n{render.preview_question(pv, ctx.lang)}"
        return notes

    async def _request_cancel(self, st: ConversationState, ctx: _Turn, args: dict[str, Any]) -> str:
        order_id = args.get("order_id")
        if not isinstance(order_id, str) or not order_id:
            return ToolResult.failure("INVALID_INPUT", "request_cancel needs an order_id.").text
        res = await self._call(ctx, "track_order", {"order_id": order_id})
        if not res.ok:
            return res.text
        order = OrderView.model_validate(res.data)
        if order.status not in CANCELLABLE:
            return ToolResult.failure(
                "CANCEL_NOT_ALLOWED", f"Order {order_id} is {order.status}; only PLACED or ACCEPTED orders can be cancelled.",
                {"status": order.status},
            ).text  # fmt: skip
        st.pending_cancel = PendingCancel(order_id=order_id, asked_turn=st.turn)
        st.pending_preview = None  # one open question at a time
        st.high_value_asked = False
        ctx.preview_text = None
        ctx.cancel_text = render.cancel_question(order, ctx.lang)
        note = "The system will now ask the user to confirm the cancellation. Do not say it is cancelled."
        return ToolResult.success({"status": "awaiting_user_confirmation", "message": note}).text

    # ---- cart edits code makes by itself (edits.py) -----------------------------------------

    async def _run_steps(self, st: ConversationState, ctx: _Turn, steps: list[tuple[str, dict[str, Any]]]) -> ToolResult | None:
        """Run the planned tool calls. Returns the first failure, or the last result (None: no steps)."""
        res = None
        for name, args in steps:
            if args.get("qty") == 0 and args["dish_id"] not in st.cart_lines:
                continue  # replace_cart already took the old dish out
            res = await self._call(ctx, name, args)
            if not res.ok:
                break
            await self._after_tool(st, ctx, name, args, res)
        return res

    async def _replace_for_model(self, st: ConversationState, ctx: _Turn, args: dict[str, Any]) -> str:
        """The model adds a dish that was offered instead of one in the cart: code replaces it, or asks which."""
        qty = args.get("qty")
        job = edits.replacement(st, str(args["dish_id"]), qty if isinstance(qty, int) and qty > 1 else 0)
        if job is None or not (job.steps or job.ask):
            res = await self._call(ctx, "add_to_cart", args)
            return await self._after_tool(st, ctx, "add_to_cart", args, res)
        if job.ask is not None:
            st.forget_open_questions()
            st.pending_pick, ctx.ask_text, ctx.preview_text = job.ask, job.words, None
            return ToolResult.failure("ASK_FIRST", "The system now asks the user which dish to replace. Add nothing.").text
        done = await self._run_steps(st, ctx, job.steps)
        assert done is not None  # a plan with steps always calls at least the first
        return done.text

    async def _edit_turn(self, st: ConversationState, ctx: _Turn, job: edits.Edit, user_text: str) -> tuple[str, EndedBy]:
        """A change the code understands: no model, unless the message also asks for something else."""
        if job.drop_swap:
            st.swap = None
        if job.ask is not None:
            st.forget_open_questions()  # one question at a time: a "yes" must not place an older preview
            st.pending_pick = job.ask
        failed = await self._run_steps(st, ctx, job.steps)
        if failed is not None and not failed.ok:
            return self._code_reply(st, ctx, user_text, render.render_error(failed.data)), "gate"
        if job.then_model:
            return await self._edit_then_model(st, ctx, job, user_text)
        words = job.words
        if job.preview:
            res = await self._call(ctx, "preview_order", {})
            if not res.ok:
                words = f"{words}\n{render.render_error(res.data)}"
            await self._after_tool(st, ctx, "preview_order", {}, res)
        return self._code_reply(st, ctx, user_text, words), "gate"

    async def _edit_then_model(self, st: ConversationState, ctx: _Turn, job: edits.Edit, user_text: str) -> tuple[str, EndedBy]:
        ctx.done_line = job.words
        ctx.acted = bool(job.steps)
        ctx.done_note = (
            "For this message the system has already handled the quantity and told the user. Do not change that "
            "quantity. Handle only the rest of the message, then call preview_order."
        )
        text, ended = await self._model_turn(st, ctx, user_text)
        if not (job.steps and ctx.preview_text is None and ctx.cancel_text is None and ctx.ask_text is None):
            return text, ended
        res = await self._call(ctx, "preview_order", {})  # the model did not show the changed order
        await self._after_tool(st, ctx, "preview_order", {}, res)
        if ctx.preview_text is None:
            return text, ended
        st.messages[-1]["content"] = f"{st.messages[-1]['content']}\n\n{PREVIEW_MARKER}"
        return f"{text}\n\n{ctx.preview_text}", ended

    async def _something_else(self, st: ConversationState, ctx: _Turn, user_text: str) -> str:
        """Code looks for dishes like the ones in the cart and lists them (D-43): no model is asked. An
        older preview stops waiting, so a "yes" under the new list cannot place it."""
        st.forget_open_questions()
        menu = await self._call(ctx, "get_menu", {"restaurant_id": st.cart_restaurant_id})
        wanted = _wanted(st, menu)
        results = [menu, *[await self._search(ctx, wanted, query) for query in _like_searches(wanted)]]
        pool = _pool(st, results)
        # What was offered a moment ago is skipped, unless nothing else is alike.
        again = replace(wanted, skip=frozenset(st.cart_lines))
        picked, intro = similar.alike(pool, wanted) or similar.alike(pool, again), "like_these"
        if not picked:
            results.append(await self._search(ctx, wanted, {}))
            pool += _pool(st, results[-1:])
            picked, intro = similar.anything(pool, wanted) or similar.anything(pool, again), "other_these"
        if not picked:
            st.swap = None
            failed = next((r for r in results if not r.ok), None)
            words = render.render_error(failed.data) if failed else render.say("nothing_else", ctx.lang)
            return self._code_reply(st, ctx, user_text, words)
        ctx.searches.append(({c.dish_id for c in pool}, len(pool)))  # for the quick replies
        return self._code_reply(st, ctx, user_text, _offer(st, ctx, intro, picked))

    async def _search(self, ctx: _Turn, wanted: similar.Wanted, query: dict[str, Any]) -> ToolResult:
        """A search within the user's limits. Not the model's search: it must not change those limits."""
        limits = {"max_price": wanted.max_price, "max_eta_min": wanted.max_eta_min}
        args = {**query, **{k: v for k, v in limits.items() if v is not None}, "limit": MAX_HITS}
        return await self._call(ctx, "search_restaurants", args)

    def _code_reply(self, st: ConversationState, ctx: _Turn, user_text: str, words: str) -> str:
        """A reply written only by code: what the profile blocked, the line, and the preview if one was made."""
        said, _ = _code_lines(st, ctx, "")
        shown = "\n\n".join(part for part in (*said, words, ctx.preview_text) if part)
        kept = shown.replace(ctx.preview_text, PREVIEW_MARKER) if ctx.preview_text else shown
        st.messages.append({"role": "user", "content": user_text})
        st.messages.append({"role": "assistant", "content": kept})
        return shown

    # ---- turns the code answers by itself ---------------------------------------------------

    async def _gate_turn(self, st: ConversationState, ctx: _Turn, decision: gate.Decision, user_text: str) -> str:
        pending = st.pending_preview
        cancel = st.pending_cancel
        kind = decision.kind
        if kind == "place" and pending is not None:
            text = await self._place(st, ctx, pending, decision.confirm_high_value)
        elif kind == "ask_high_value" and pending is not None:
            st.high_value_asked = True
            text = render.high_value_question(pending.total, ctx.lang)
        elif kind == "refresh_preview":
            text = await self._refresh_preview(st, ctx, render.say("stale" if gate.cart_moved(st) else "expired", ctx.lang))
        elif kind == "decline_order":
            st.forget_open_questions()
            st.limits = Limits()  # a declined order ends that request: its limits no longer apply
            text = render.declined_order(ctx.lang)
        elif kind == "cancel" and cancel is not None:
            text = await self._cancel(st, ctx, cancel)
        elif kind == "decline_cancel" and cancel is not None:
            st.pending_cancel = None
            text = render.declined_cancel(cancel.order_id, ctx.lang)
        elif kind == "reask_cancel" and cancel is not None:
            text = render.reask_cancel(cancel.order_id, ctx.lang)
        else:  # reask_order
            text = render.reask_order(ctx.lang)
        st.messages.append({"role": "user", "content": user_text})
        st.messages.append({"role": "assistant", "content": text})
        return text

    async def _place(self, st: ConversationState, ctx: _Turn, pending: PendingPreview, confirm_high_value: bool) -> str:
        # The id comes from the stored preview, never from the model (D-23).
        args = {"confirmation_id": pending.confirmation_id, "confirm_high_value": confirm_high_value}
        res = await self._call(ctx, "place_order", args)
        if res.ok:
            order = OrderView.model_validate(res.data)
            _order_done(st)
            ctx.placed_order_id = order.order_id
            return render.render_order(order, ctx.lang)
        code = res.data.get("code")
        if code in REFRESH_CODES:
            return await self._refresh_preview(st, ctx, render.say("stale", ctx.lang))
        if code == "CONFIRMATION_USED":  # it was placed, but we never saw or saved the answer
            _order_done(st)
            return render.ALREADY_PLACED_TEXT
        if code in NO_ANSWER_CODES:
            return render.UNCONFIRMED_TEXT  # the preview stays open: the next yes reuses the same id
        st.forget_open_questions()
        return render.render_error(res.data)

    async def _refresh_preview(self, st: ConversationState, ctx: _Turn, intro: str) -> str:
        res = await self._call(ctx, "preview_order", {})
        if not res.ok:
            st.forget_open_questions()
            return render.say("cart_empty", ctx.lang) if res.data.get("code") == "CART_EMPTY" else render.render_error(res.data)
        pv = PreviewResult.model_validate(res.data)
        notes = self._show_preview(st, ctx, pv)
        await ctx.emit(PreviewShown(preview=_public_preview(pv), notes=notes))
        return f"{intro}\n\n{ctx.preview_text}"

    async def _updated_order(self, st: ConversationState, ctx: _Turn, user_text: str) -> str:
        """"See updated order": the cart as it is now, previewed without the model. It still needs its own yes."""
        st.forget_open_questions()
        text = await self._refresh_preview(st, ctx, render.say("updated", ctx.lang))
        st.messages.append({"role": "user", "content": user_text})
        st.messages.append({"role": "assistant", "content": text.replace(ctx.preview_text, PREVIEW_MARKER) if ctx.preview_text else text})
        return text

    async def _surprise(self, st: ConversationState, ctx: _Turn, user_text: str) -> str | None:
        """"Surprise me" as the answer to "what do you feel like eating?": three of the best rated dishes,
        without the model. None when the search gave nothing: the model then handles the message."""
        res = await self._call(ctx, "search_restaurants", {"limit": 50})
        if not res.ok:
            return None
        self._after_search(st, ctx, "search_restaurants", {}, res.data)
        picks = listing.best_picks(st, ctx.searches[-1][0], listing.MAX_OPTIONS, [])
        if not picks:
            return None
        st.messages.append({"role": "user", "content": user_text})
        st.shown_ids = picks
        return self._close_turn(st, ctx, "\n".join([render.say("surprise", ctx.lang), *(f"- {key}" for key in picks)]))

    async def _cancel(self, st: ConversationState, ctx: _Turn, cancel: PendingCancel) -> str:
        res = await self._call(ctx, "cancel_order", {"order_id": cancel.order_id})
        st.pending_cancel = None
        if not res.ok:
            return render.render_error(res.data)
        ctx.cancelled_order_id = cancel.order_id
        return render.render_cancelled(OrderView.model_validate(res.data), ctx.lang)

    # ---- past orders: "my usual", "same as last time", "Order again" (usual.py) -------------

    async def _usual_turn(self, st: ConversationState, ctx: _Turn, job: usual.Job, user_text: str) -> str:
        st.messages.append({"role": "user", "content": user_text})
        st.limits = Limits()  # a new request: an earlier budget or time limit is not about this one
        shown, note = await self._usual_reply(st, ctx, job)
        kept = shown.replace(ctx.preview_text, PREVIEW_MARKER) if ctx.preview_text else shown
        st.messages.append({"role": "assistant", "content": f"{note}\n\n{kept}" if note else kept})
        return shown

    async def _usual_reply(self, st: ConversationState, ctx: _Turn, job: usual.Job) -> tuple[str, str]:
        """(what to show, a line for the model's history only)"""
        if job.kind == "declined":
            return render.say("usual_kept", ctx.lang), ""
        if job.kind == "reask" and job.order is not None:
            st.pending_usual = PendingUsual(options=[job.order], asked_turn=st.turn, replace=True)
            return render.say("usual_reask", ctx.lang), ""
        res = await self._call(ctx, "get_usual_orders", {"limit": usual.ALL})
        if not res.ok:
            return render.render_error(res.data), ""
        await self._after_tool(st, ctx, "get_usual_orders", {}, res)
        choice = usual.choose(job, UsualOrdersResult.model_validate(res.data), ctx.lang)
        if choice.pick is not None:
            return await self._reorder(st, ctx, choice.pick, choice.words, replace=job.replace)
        if choice.offer:
            st.pending_usual = PendingUsual(options=choice.offer, asked_turn=st.turn)
        return choice.words, ""

    async def _reorder(
        self, st: ConversationState, ctx: _Turn, order: UsualOrder, intro: str, *, replace: bool
    ) -> tuple[str, str]:
        """Make the cart hold exactly this past order, then preview it. Other food in the cart is only
        removed after the user agreed."""
        cart = await self._call(ctx, "view_cart", {})
        if not cart.ok:
            return render.render_error(cart.data), ""
        have = {str(i["dish_id"]): int(i["qty"]) for i in cart.data.get("items", [])}
        want = {i.dish_id: i.qty for i in order.items}
        if have and have != want and not replace:
            st.forget_open_questions()  # one question at a time
            st.pending_usual = PendingUsual(options=[order], asked_turn=st.turn, replace=True)
            return usual.replace_question(cart.data, order, ctx.lang), ""
        st.forget_open_questions()
        for name, args in [*usual.cart_steps(have, want), ("preview_order", {})]:
            res = await self._call(ctx, name, args)
            if not res.ok:
                return render.render_error(res.data), ""
            await self._after_tool(st, ctx, name, args, res)  # keeps the cart and preview bookkeeping
        return f"{intro}\n\n{ctx.preview_text}", usual.history_note(order)

    # ---- helpers ----------------------------------------------------------------------------

    def _compose(self, st: ConversationState, ctx: _Turn, model_text: str, *, for_history: bool = False) -> str:
        """The model's words, then (if one was opened this turn) the code-written preview or cancel question.

        With `for_history` the code-written block is replaced by a one-line marker (see _model_turn)."""
        pv = st.pending_preview
        preview_asked = pv is not None and pv.shown_turn == st.turn and bool(ctx.preview_text)
        cancel_asked = st.pending_cancel is not None and st.pending_cancel.asked_turn == st.turn and bool(ctx.cancel_text)
        pick_asked = bool(ctx.ask_text) and not (preview_asked or cancel_asked)
        said, model_text = _code_lines(st, ctx, model_text)
        code_asks = preview_asked or cancel_asked or pick_asked
        words = self._tidy(st, ctx, model_text, preview_asked=preview_asked, code_asks=code_asks, for_history=for_history)
        # In the history a marker, so the model knows the user was told and does not copy the sentence.
        parts = [f"[The system told the user: {line}]" for line in said] if for_history else said
        parts = [*parts, words.strip()] if words.strip() else [*parts]
        wait = render.time_left(ctx.tracked[0], words, ctx.lang) if len(ctx.tracked) == 1 else None
        if wait and not for_history:
            parts.append(wait)
        if preview_asked:
            parts.append(PREVIEW_MARKER if for_history else str(ctx.preview_text))
        if cancel_asked:
            parts.append(CANCEL_MARKER if for_history else str(ctx.cancel_text))
        if pick_asked:
            parts.append(str(ctx.ask_text))  # in the history too: the next message answers it
        return "\n\n".join(parts)

    def _tidy(self, st: ConversationState, ctx: _Turn, text: str, *, preview_asked: bool, code_asks: bool, for_history: bool) -> str:
        """The model's words made true to the tools: option lines and the match count written by code,
        nothing repeated that the preview card already says."""
        text = _COPIED_MARKER.sub("", text).strip()
        if preview_asked and ctx.choice:
            return ""  # the user chose the dish: the preview confirms it, without an invented reason
        if ctx.surprise and not code_asks and not ctx.acted:
            text = listing.fill_up(text, st, ctx.searches)
        text, listed = listing.format_options(text, st, allergens_asked=ctx.allergens_asked, details=ctx.details_asked)
        ctx.listed = listed
        if preview_asked and ctx.budget_on_card:
            text = grounding.drop_sentences(text, BUDGET_TALK)
        if code_asks:
            # The code's question must be the only one on screen, or a "yes" could answer the model's (D-25).
            return render.strip_questions(text)
        # "Order 10 biryanis" answered by a bare list leaves the user with nothing to reply to.
        asks = ctx.wants_order and bool(listed) and not any(render.is_question(s) for s in render.SENTENCE_END.split(text))
        which = render.say("which_one", ctx.lang) if asks else None
        count = listing.count_line(listed, ctx.searches, st, ctx.lang, offer_narrowing=not asks)
        text = listing.drop_own_count(text, code_counts=count is not None)
        if listed and ctx.not_found and st.profile and not reading.says_not(text):
            none = render.say("none_found", ctx.lang, what=ctx.not_found, city=st.profile.city)
            text = f"{none}\n{text}"
        # The count is not in the history: a model that sees it there writes its own copy of it.
        return "\n\n".join(part for part in (text, None if for_history else count, which) if part)

    def _audit(self, st: ConversationState, ctx: _Turn, text: str) -> grounding.Problem:
        """Is the model's final text grounded in what the tools returned? (an empty reply is fine when the code adds a question)"""
        problem = grounding.check(text, st.seen_dish_ids, st.seen_dish_names, expect_text=not _code_asks(st, ctx))
        searched = set().union(*(ids for ids, _ in ctx.searches))
        on_screen = set(st.shown_ids) | set(st.cart_ids)
        claims = grounding.false_price_claims(text, st.dishes, on_screen, searched)
        claims += grounding.false_superlatives(text, st.dishes, [ids for ids, _ in ctx.searches], on_screen, st.restaurants)
        long_list = listing.too_many(text, st, ctx.read_back | set(st.cart_ids))
        stray = script.stray_words(text, ctx.lang)
        acts = () if ctx.acted else tuple(grounding.false_actions(text))
        nothing_there = ctx.came_up_empty or not st.cart_lines
        refusals = tuple(grounding.false_refusals(text, ctx.errors, nothing_there=nothing_there))
        return replace(
            problem, false_claims=tuple(dict.fromkeys(claims)), long_list=long_list, stray_script=stray,
            false_actions=acts, false_refusals=refusals,
        )  # fmt: skip

    def _repaired(self, st: ConversationState, ctx: _Turn, text: str, problem: grounding.Problem) -> str:
        """The reply when the one rewrite did not fix it: a long list is rebuilt, bad sentences are cut."""
        if problem.long_list:
            text = listing.as_option_lines(text, st, ctx.read_back | set(st.cart_ids))
        false = (*problem.false_actions, *problem.false_refusals)
        if not false:
            return grounding.repair(text, problem)
        # The claim goes. If a change was asked for and none was made, code says so.
        for claim in false:
            text = text.replace(claim, "")
        rest = grounding.repair(text.strip(), problem) if text.strip() else ""
        if not ctx.acted and reading.asks_change(ctx.said):
            return f"{render.say('cart_unchanged', ctx.lang)}\n{rest}".strip()
        return rest or _never_empty(st, ctx)

    def _close_turn(self, st: ConversationState, ctx: _Turn, text: str) -> str:
        """End a turn without a last model reply: keep the history valid and show any preview opened this turn."""
        final = self._compose(st, ctx, text)
        st.messages.append({"role": "assistant", "content": self._compose(st, ctx, text, for_history=True)})
        return final

    async def _call(self, ctx: _Turn, name: str, args: dict[str, Any]) -> ToolResult:
        shown = {k: ("(stored by the system)" if k == "confirmation_id" else v) for k, v in args.items()}  # events may reach a browser
        await ctx.emit(ToolStart(name=name, args=shown))
        started = time.monotonic()
        res = await self._tools.call_tool(name, args)
        ms = round((time.monotonic() - started) * 1000)
        ctx.tool_calls.append(ToolRecord(name=name, args=shown, ok=res.ok, ms=ms))
        if not res.ok:
            ctx.errors.add(str(res.data.get("code", "")))
        ctx.came_up_empty = ctx.came_up_empty or (res.ok and _found_nothing(name, res.data))
        await ctx.emit(ToolEnd(name=name, ok=res.ok, ms=ms, summary=summarise(name, res)))
        return res

    async def _tool_specs(self) -> list[ToolSpec]:
        if self._specs is None:
            self._specs = await self._tools.list_tools()
        return self._specs

    async def _refresh_profile(self, st: ConversationState) -> None:
        """Read the profile at the start of EVERY turn: the user can edit diet or allergens mid-chat (D-25).

        A failed read keeps the old profile. If diet, allergens or city changed, a preview that is still
        waiting for a yes was made for the old profile, so it is forgotten and the cart gets previewed again."""
        res = await self._tools.call_tool("get_profile", {})
        if not res.ok:
            return
        new = ProfileView.model_validate(res.data)
        old = st.profile
        if old is not None and (old.diet, sorted(old.allergens), old.city) != (new.diet, sorted(new.allergens), new.city):
            st.forget_open_questions()
            st.swap = st.pending_pick = None
        st.profile = new

    async def _refresh_cart(self, st: ConversationState) -> None:
        """Read the cart at the start of EVERY turn: its buttons change it outside the chat. A failed read
        keeps what is known; place_order checks the cart again anyway."""
        res = await self._tools.call_tool("view_cart", {})
        if not res.ok:
            return
        known = st.cart_lines
        st.set_cart(res.data)
        if st.swap is not None and not set(st.swap.old_ids) & st.cart_lines.keys():
            st.swap = None  # the dish it was offered against is gone
        if st.cart_lines != known:
            st.cart_edited = True  # until a cart tool shows the model the new one
            _remember(st, res.data)

    @staticmethod
    def _done(ended: EndedBy, ctx: _Turn) -> Done:
        calls = ctx.llm_calls
        return Done(
            ended_by=ended, llm_calls=len(calls), prompt_tokens=sum(c.prompt_tokens for c in calls),
            completion_tokens=sum(c.completion_tokens for c in calls), cost_usd=sum(c.cost_usd for c in calls),
            latency_ms=sum(c.latency_ms for c in calls),
        )  # fmt: skip


def _found_nothing(name: str, data: dict[str, Any]) -> bool:
    """A lookup with no dish to show for it, or a restaurant name that is not in the user's city."""
    if name == "find_restaurant":
        return not data.get("exact")
    if name == "search_restaurants":
        return data.get("total_matches") == 0
    return name == "get_menu" and not data.get("dishes")


def _code_asks(st: ConversationState, ctx: _Turn) -> bool:
    """Will code add a question of its own under the model's words? Then those words may be empty."""
    pv = st.pending_preview
    preview_open = pv is not None and pv.shown_turn == st.turn and bool(ctx.preview_text)
    return preview_open or bool(ctx.cancel_text) or bool(ctx.ask_text)


def _never_empty(st: ConversationState, ctx: _Turn) -> str:
    """What is left when every sentence of a reply was cut and code adds nothing of its own."""
    return "" if _code_asks(st, ctx) else render.say("what_food", ctx.lang)


def _backed(st: ConversationState, ctx: _Turn, text: str) -> str:
    """With no search this turn, a "best rated" sentence is cut here, without asking the model again."""
    if ctx.searches or reading.asks_compare(ctx.said):
        return text
    kept = grounding.cut_superlatives(text)
    return text if kept == text else kept or _never_empty(st, ctx)


def _checked_cart(limits: Limits, res: ToolResult) -> str:
    """The model's copy of a cart: checked against what the user asked for, with one budget at a time."""
    warnings = res.data.get("warnings", [])
    kept = gate.one_budget(warnings, limits)
    notes = gate.limit_warnings(limits, int(res.data.get("subtotal", 0)), res.data.get("eta_min"))
    if not notes and kept == warnings:
        return res.text
    data = {**res.data, "warnings": kept, **({"limit_check": notes} if notes else {})}
    return json.dumps(data, ensure_ascii=False)


def _remember(st: ConversationState, data: dict[str, Any]) -> None:
    """Every dish a tool returned may be named from now on."""
    st.seen_dish_ids.update(grounding.DISH_ID.findall(json.dumps(data)))
    st.seen_dish_names |= grounding.dish_names_in(data)
    listing.remember(st, data)


def _recent_user_messages(st: ConversationState) -> list[str]:
    said = [str(m["content"]) for m in st.messages if m["role"] == "user"]
    return [t for t in said if not t.startswith(grounding.NOTE_HEAD)][-3:]


def _last_said(st: ConversationState) -> str:
    return next((str(m["content"]) for m in reversed(st.messages) if m["role"] == "assistant" and m.get("content")), "")


def _is_vague(st: ConversationState, decision: gate.Decision, text: str) -> bool:
    """A wish with nothing to search on, at a point where there is nothing to choose from: after a
    list or a question, "kuch bhi" means "you pick" and goes to the model."""
    if decision.drop_pending or not reading.is_vague(text):
        return False
    said = _last_said(st)
    return not ("?" in said or listing.DISH_ID.search(said))


def _was_asked_what(st: ConversationState) -> bool:
    """Was the last thing said code's own question "what do you feel like eating?"?"""
    langs: tuple[reading.Lang, ...] = ("en", "hinglish", "hi")
    return _last_said(st) in {render.say("what_food", lang) for lang in langs}


def _quick_replies(st: ConversationState, ctx: _Turn, options: list[OptionView]) -> list[QuickReply]:
    """After a preview that waits for a yes, or after options. Nothing after any other reply."""
    pick = st.pending_pick
    if pick is not None and pick.asked_turn == st.turn:
        return edits.quick_picks(st, pick)
    pv = st.pending_preview
    if pv is not None:
        return quick.after_preview(st) if pv.shown_turn == st.turn else []
    listed = [o.dish_id for o in options]
    return quick.after_options(st, listed, listing.pool_of(listed, ctx.searches)[0]) if listed else []


def _ask_what(st: ConversationState, ctx: _Turn, user_text: str) -> str:
    """Exactly one question and no search, written by code, so no model can skip or double it."""
    question = render.say("what_food", ctx.lang)
    st.limits = Limits()
    st.messages.append({"role": "user", "content": user_text})
    st.messages.append({"role": "assistant", "content": question})
    return question


def _start_or_end_swap(st: ConversationState, ctx: _Turn, text: str) -> None:
    """"Something else" with food in the cart: the next offered dish picked replaces it (D-42). Those
    options are only shown, never added. "Also ..." means the user wants both."""
    if edits.asks_other(text) and st.cart_lines:
        st.swap = PendingSwap(old_ids=list(st.cart_lines))
        ctx.wants_other = True
    elif edits.adds_too(text):
        st.swap = None


def _replaces(st: ConversationState, ctx: _Turn, args: dict[str, Any]) -> bool:
    if st.swap is None or ctx.show_only or edits.adds_too(ctx.said):
        return False
    return args.get("dish_id") in st.swap.offered


def _wanted(st: ConversationState, menu: ToolResult) -> similar.Wanted:
    """What a replacement must be like, and keep to. The menu of the cart's restaurant says its cuisine."""
    cart = {k: st.dishes[k] for k in st.cart_lines if k in st.dishes}
    lines = {k: st.cart_lines[k] for k in cart}
    cap = similar.price_cap(st.limits.max_price, lines, {k: d.price for k, d in cart.items()})
    return similar.Wanted(
        names=[d.name for d in cart.values()], prices=[d.price for d in cart.values()] or [0],
        veg=bool(cart) and all(d.veg_type == "veg" for d in cart.values()),
        cuisine=str(menu.data["restaurant"].get("cuisine") or "") if menu.ok else "",
        restaurant_id=st.cart_restaurant_id, skip=frozenset([*st.cart_lines, *st.offered_ids]),
        max_price=None if cap is None else max(cap, 1), max_eta_min=st.limits.max_eta_min,
        budget=st.profile.budget if st.profile else 0,
    )  # fmt: skip


def _like_searches(wanted: similar.Wanted) -> list[dict[str, Any]]:
    """The same cuisine, then the same type of dish anywhere."""
    by_cuisine = [{"cuisine": cuisine} for cuisine in similar.cuisines(wanted)]
    return by_cuisine + [{"query": word} for word in similar.search_words(wanted.names)]


def _pool(st: ConversationState, results: list[ToolResult]) -> list[similar.Candidate]:
    found: list[similar.Candidate] = []
    for res in results:
        if res.ok:
            _remember(st, res.data)
            found += similar.candidates(res.data)
    return found


def _offer(st: ConversationState, ctx: _Turn, intro: str, picked: list[str]) -> str:
    """The list itself, written from the tools' facts like every option line."""
    names = ", ".join(st.dishes[k].name for k in st.cart_lines if k in st.dishes)
    words = "\n".join([render.say(intro, ctx.lang, name=names), *(f"- {key}" for key in picked)])
    text, ctx.listed = listing.format_options(words, st)
    st.shown_ids = list(ctx.listed)
    return f"{text}\n{render.say('pick_to_swap', ctx.lang)}"


def _code_lines(st: ConversationState, ctx: _Turn, model_text: str) -> tuple[list[str], str]:
    """(the lines code puts above the model's words, those words without their own copy of them)."""
    said: list[str] = []
    if ctx.done_line:
        said.append(ctx.done_line)
    if ctx.no_usual:
        said.append(render.say("no_usual", ctx.lang))
        model_text = grounding.drop_sentences(model_text, _PAST_TALK)
    if ctx.preview_text and reading.skips_confirmation(ctx.said):
        said.append(render.say("always_ask", ctx.lang))
    stopped = blocked.asked(ctx.said, st.profile, ctx.refused)
    if stopped:
        said.append(blocked.line(stopped, ctx.lang))
        model_text = blocked.without_echo(model_text, stopped)
    return said, model_text


def _record(r: LLMResult) -> LLMCallRecord:
    return LLMCallRecord(
        model=r.model, fell_back=r.fell_back, prompt_tokens=r.prompt_tokens, completion_tokens=r.completion_tokens,
        cost_usd=r.cost_usd, latency_ms=r.latency_ms, attempts=r.attempts,
    )  # fmt: skip


def _remember_limits(st: ConversationState, ctx: _Turn, args: dict[str, Any]) -> None:
    """Keep the max_price / max_eta_min of the latest search.

    The FIRST search of a turn, with an empty cart, starts a new request: limits from an earlier one are dropped.
    Later searches in the same turn (the model widening its search to find an alternative) and any search with
    items in the cart (an edit: "swap it", "show me dosa too") keep a limit they do not mention. Without this a
    model that relaxes its own search would silently drop the user's limit (seen in the first full eval run)."""
    if st.cart_items == 0 and not ctx.searched:
        st.limits = Limits()
    ctx.searched = True
    for key in ("max_price", "max_eta_min"):
        value = args.get(key)
        if isinstance(value, (int, float)) and not isinstance(value, bool) and value > 0:
            setattr(st.limits, key, int(value))


def _missing_cuisine(st: ConversationState, ctx: _Turn, args: dict[str, Any], data: dict[str, Any]) -> str | None:
    """The cuisine, when a search on nothing but a cuisine the user typed found no dish and hid none:
    the city does not have it. Any other filter could be why it is empty, so then nothing is claimed."""
    cuisine = str(args.get("cuisine") or "")
    filters = {k for k, v in args.items() if v not in (None, False, "")} - {"cuisine", "limit"}
    if st.profile and st.profile.diet in ("veg", "jain"):
        filters -= {"veg_only"}
    named = cuisine.lower() in ctx.said and cuisine.lower() not in ("jain", "veg", "vegetarian")
    empty = data.get("total_matches") == 0 and data.get("hidden_count") == 0
    return cuisine.title() if cuisine and named and empty and not filters else None


def _forget_preview(st: ConversationState, ctx: _Turn) -> None:
    st.pending_preview = None
    st.high_value_asked = False
    ctx.preview_text = None


def _order_done(st: ConversationState) -> None:
    st.forget_open_questions()
    st.swap = st.pending_pick = None
    st.limits = Limits()  # the order is done: its limits no longer apply (D-23)
    st.set_cart({})
    st.cart_edited = False


def _public_preview(pv: PreviewResult) -> dict[str, Any]:
    """What may leave the server: no confirmation id, and not the hint that tells a tool caller to use it."""
    return pv.model_dump(mode="json", exclude={"confirmation_id", "next_step"})
