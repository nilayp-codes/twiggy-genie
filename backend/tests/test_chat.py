"""The chat API over real HTTP: a real server, real /mcp and database, a scripted model."""

import asyncio
import json
import socket
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

import anyio
import httpx2
import pytest
import uvicorn
from fastapi import FastAPI
from sqlalchemy import select

from app.agent import render, store, web_turn
from app.agent.budget import BudgetExceeded
from app.agent.llm import LLMResult, LLMUnavailable
from app.agent.mcp_client import McpToolClient, ToolResult
from app.agent.state import ConversationState
from app.agent.web_turn import ChatRuntime, chunks
from app.auth import decode_token
from app.clock import utcnow
from app.db import SessionLocal
from app.main import create_app
from app.models import Confirmation, Conversation, Order
from app.ratelimit import RateLimiter, Slots
from app.routes import chat as chat_routes
from tests.agent_fakes import ScriptedLLM, call, say

DOSA = "D0001"  # Mysore Masala Dosa at R001, veg, no allergens, Rs 343
Events = list[tuple[str, dict[str, Any]]]


@dataclass
class Server:
    url: str
    app: FastAPI

    def mcp_client(self, cls: type[McpToolClient] = McpToolClient) -> None:
        self.app.state.chat.tool_client = lambda token: cls(token, f"{self.url}/mcp")

    def llm(self, *steps: Any) -> ScriptedLLM:
        fake = ScriptedLLM(*steps)
        self.app.state.chat.llm = fake
        return fake


@contextmanager
def serving(app: FastAPI) -> Iterator[tuple[Server, uvicorn.Server]]:
    """A real server on a free port, stopped (and waited for) on the way out."""
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.time() + 20
    while not server.started and time.time() < deadline:
        time.sleep(0.05)
    assert server.started, "test server did not start"
    try:
        yield Server(f"http://127.0.0.1:{port}", app), server
    finally:
        server.should_exit = True
        thread.join(30)
        assert not thread.is_alive(), "test server did not stop"


@pytest.fixture(scope="module")
def _running() -> Iterator[Server]:
    with serving(create_app()) as (running, _):
        yield running


@pytest.fixture
def server(_running: Server) -> Server:
    _running.mcp_client()
    runtime = _running.app.state.chat
    runtime.heartbeat_s, runtime.turn_timeout_s = 15.0, 150.0
    _running.app.state.chat_limiter = RateLimiter(100)
    _running.app.state.chat_ip_limiter = RateLimiter(1000)  # every test calls from 127.0.0.1
    _running.app.state.chat_day_limiter = RateLimiter(1000)
    _running.app.state.chat_slots = Slots(15)
    return _running


# ---- helpers ----------------------------------------------------------------------------------


def new_token(server: Server) -> str:
    body = {"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru"}
    token: str = httpx2.post(f"{server.url}/api/eval/token", json=body, timeout=30).json()["token"]
    return token


def auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def parse(raw: str) -> Events:
    events: Events = []
    for block in raw.split("\n\n"):
        lines = dict(line.split(": ", 1) for line in block.splitlines() if not line.startswith(":"))
        if lines:
            events.append((lines["event"], json.loads(lines["data"])))
    return events


def send(server: Server, token: str, message: str, conversation_id: str | None = None) -> httpx2.Response:
    body = {"message": message, **({"conversation_id": conversation_id} if conversation_id else {})}
    return httpx2.post(f"{server.url}/api/chat", json=body, headers=auth(token), timeout=30)


def chat(server: Server, token: str, message: str, conversation_id: str | None = None) -> Events:
    r = send(server, token, message, conversation_id)
    assert r.status_code == 200, r.text
    return parse(r.text)


def of(events: Events, name: str) -> list[dict[str, Any]]:
    return [data for event, data in events if event == name]


def reply_text(events: Events) -> str:
    return "".join(t["text"] for t in of(events, "token"))


def conversation_of(events: Events) -> str:
    cid: str = of(events, "conversation")[0]["conversation_id"]
    return cid


def order_steps() -> list[Any]:
    return [call(("add_to_cart", {"dish_id": DOSA})), call(("preview_order", {})), say("I picked the dosa.")]


def previewed(server: Server, token: str) -> str:
    """A conversation that is waiting for a yes."""
    server.llm(*order_steps())
    return conversation_of(chat(server, token, "one mysore masala dosa please"))


def uid(token: str) -> str:
    user_id = decode_token(token)
    assert user_id is not None
    return user_id


def orders_of(token: str) -> list[Order]:
    with SessionLocal() as db:
        return list(db.scalars(select(Order).where(Order.user_id == uid(token))))


def confirmation_ids(token: str) -> list[str]:
    with SessionLocal() as db:
        return list(db.scalars(select(Confirmation.id).where(Confirmation.user_id == uid(token))))


def saved(server: Server, token: str, cid: str) -> dict[str, Any]:
    r = httpx2.get(f"{server.url}/api/conversations/{cid}", headers=auth(token), timeout=30)
    assert r.status_code == 200, r.text
    body: dict[str, Any] = r.json()
    return body


def wait_until_free(server: Server, token: str, cid: str) -> dict[str, Any]:
    deadline = time.time() + 15
    while (body := saved(server, token, cid))["busy"]:
        assert time.time() < deadline, "the conversation stayed busy"
        time.sleep(0.1)
    return body


class FailingLLM:
    def __init__(self, error: Exception) -> None:
        self.error = error

    async def chat(self, messages: list[dict[str, Any]], tools: Any = None, *, model: str | None = None) -> LLMResult:
        raise self.error


class SlowLLM:
    def __init__(self, seconds: float) -> None:
        self.seconds = seconds

    async def chat(self, messages: list[dict[str, Any]], tools: Any = None, *, model: str | None = None) -> LLMResult:
        await asyncio.sleep(self.seconds)
        return say("Done thinking.")


class SlowPlace(McpToolClient):
    async def call_tool(self, name: str, arguments: dict[str, Any]) -> ToolResult:
        if name == "place_order":
            await asyncio.sleep(1.0)
        return await super().call_tool(name, arguments)


# ---- what the web screen needs beyond the text ------------------------------------------------


def test_the_second_question_is_an_event_and_is_saved_for_a_reload(server: Server) -> None:
    token = new_token(server)
    server.llm(call(("add_to_cart", {"dish_id": DOSA, "qty": 7})), call(("preview_order", {})), say("Seven dosas."))
    cid = conversation_of(chat(server, token, "seven mysore masala dosas please"))

    asked = chat(server, token, "yes", cid)
    assert of(asked, "confirm") == [{"total": 2401}] and not of(asked, "preview")
    assert "Rs 2,401" in reply_text(asked) and orders_of(token) == []
    last = saved(server, token, cid)["messages"][-1]
    assert last["confirm_total"] == 2401 and last["preview"] is None

    placed = chat(server, token, "yes", cid)
    assert not of(placed, "confirm") and len(orders_of(token)) == 1
    assert saved(server, token, cid)["messages"][-1]["confirm_total"] is None


def test_a_limit_stated_in_the_chat_reaches_the_screen(server: Server) -> None:
    token = new_token(server)
    server.llm(call(("search_restaurants", {"query": "dosa", "max_price": 900})), say("Here is what I found."))
    events = chat(server, token, "dosa under 900")
    assert of(events, "done")[0]["price_limit"] == 900
    assert saved(server, token, conversation_of(events))["price_limit"] == 900


# ---- the normal flow --------------------------------------------------------------------------


def test_order_by_chat_events_reload_and_no_secrets(server: Server) -> None:
    token = new_token(server)
    server.llm(*order_steps())
    r = send(server, token, "one mysore masala dosa please")
    assert r.headers["content-type"].startswith("text/event-stream")
    assert r.headers["x-accel-buffering"] == "no" and r.headers["cache-control"] == "no-cache"
    events = parse(r.text)
    names = [n for n, _ in events]
    assert names[0] == "conversation" and names[-1] == "done"
    assert names.index("tool_start") < names.index("tool_end") < names.index("cart") < names.index("preview") < names.index("token")
    assert of(events, "cart")[0]["cart"]["subtotal"] == 343
    preview = of(events, "preview")[0]["preview"]
    assert preview["total"] == 343 and not {"confirmation_id", "next_step"} & set(preview)
    assert of(events, "done") == [{"ended_by": "answer", "lang": "en", "price_limit": None}]  # no cost, no token counts
    # The card draws the items, so the text has only the model's words and the question.
    assert reply_text(events).startswith("I picked the dosa.\n\nReady to order?")
    assert "Order preview from" not in reply_text(events) and "Rs 343" not in reply_text(events)
    assert len(of(events, "token")) > 1

    cid = conversation_of(events)
    second = chat(server, token, "yes", cid)
    order = of(second, "order")[0]["order"]
    assert order["status"] == "PLACED" and of(second, "cart")[0]["cart"]["items"] == []
    assert "Order placed" in reply_text(second) and [o.id for o in orders_of(token)] == [order["order_id"]]

    body = saved(server, token, cid)
    assert [m["role"] for m in body["messages"]] == ["user", "assistant", "user", "assistant"]
    assert body["messages"][1]["text"] == reply_text(events) and body["messages"][3]["text"] == reply_text(second)
    assert body["messages"][1]["preview"]["preview"]["total"] == 343 and body["messages"][3]["preview"] is None
    assert [t["name"] for t in body["messages"][1]["tools"]] == ["add_to_cart", "preview_order"]
    assert set(body) == {"id", "title", "busy", "updated_at", "messages", "lang", "price_limit"}  # never the agent state
    listed = httpx2.get(f"{server.url}/api/conversations", headers=auth(token), timeout=30).json()
    assert [c["id"] for c in listed] == [cid] and listed[0]["title"].startswith("one mysore")

    ids = confirmation_ids(token)
    everything = r.text + json.dumps(second) + json.dumps(body) + json.dumps(listed)
    assert ids and not any(i in everything for i in ids)


def test_the_chat_says_which_language_it_is_in_live_and_after_a_reload(server: Server) -> None:
    token = new_token(server)
    server.llm(say("Aaj kya khaana hai?"), say("Theek hai."))
    first = chat(server, token, "mujhe khaana chahiye")
    second = chat(server, token, "ok", conversation_of(first))  # "ok" has no language: it is kept
    assert of(first, "done")[0]["lang"] == of(second, "done")[0]["lang"] == "hinglish"
    assert saved(server, token, conversation_of(first))["lang"] == "hinglish"


def test_the_saved_trace_names_the_order_so_a_reload_can_show_it(server: Server) -> None:
    token = new_token(server)
    cid = previewed(server, token)
    order_id = of(chat(server, token, "yes", cid), "order")[0]["order"]["order_id"]
    last = httpx2.get(f"{server.url}/api/conversations/{cid}", headers=auth(token), timeout=30).json()["messages"][-1]
    assert [(t["name"], t["args"].get("order_id")) for t in last["tools"]] == [("place_order", order_id)]


def test_a_cancelled_order_is_sent_as_an_order_event(server: Server) -> None:
    token = new_token(server)
    cid = previewed(server, token)
    order_id = of(chat(server, token, "yes", cid), "order")[0]["order"]["order_id"]
    server.llm(call(("request_cancel", {"order_id": order_id})), say("Sure."))
    chat(server, token, "cancel it", cid)
    done = chat(server, token, "yes", cid)
    assert of(done, "order")[0]["order"]["status"] == "CANCELLED"


def test_a_preview_that_a_later_edit_voided_is_not_shown(server: Server) -> None:
    token = new_token(server)
    server.llm(
        call(("add_to_cart", {"dish_id": DOSA})),
        call(("preview_order", {})),
        call(("update_cart_item", {"dish_id": DOSA, "qty": 2})),
        say("I changed it to two."),
    )
    events = chat(server, token, "one dosa, no, two")
    assert of(events, "preview") == [] and of(events, "cart")[-1]["cart"]["item_count"] == 2
    assert saved(server, token, conversation_of(events))["messages"][-1]["preview"] is None


def test_chunks_join_back_to_the_same_text() -> None:
    text = "Order preview from X:\n  - 1 x Dosa (D0001): Rs 343\n\n  नमस्ते " + "a" * 60 + "  "
    assert "".join(chunks(text)) == text and len(chunks(text)) > 2 and chunks("") == []


# ---- who may see what, and bad requests -------------------------------------------------------


def test_user_b_cannot_see_or_continue_user_a_chat(server: Server) -> None:
    a, b = new_token(server), new_token(server)
    cid = previewed(server, a)
    assert httpx2.get(f"{server.url}/api/conversations/{cid}", headers=auth(b), timeout=30).status_code == 404
    assert httpx2.get(f"{server.url}/api/conversations", headers=auth(b), timeout=30).json() == []
    server.llm()  # must not be called
    stolen = send(server, b, "yes", cid)
    assert stolen.status_code == 404 and stolen.json()["code"] == "CONVERSATION_NOT_FOUND"
    assert httpx2.get(f"{server.url}/api/cart", headers=auth(b), timeout=30).json()["items"] == []
    assert orders_of(a) == [] and orders_of(b) == [] and saved(server, a, cid)["busy"] is False
    server.llm(say("You have nothing yet."))
    assert "nothing yet" in reply_text(chat(server, b, "yes"))  # B's own yes places nothing of A's
    assert orders_of(a) == [] and orders_of(b) == []


@pytest.mark.parametrize("message", ["", "   ", "x" * 1001])
def test_message_length_is_checked(server: Server, message: str) -> None:
    assert send(server, new_token(server), message).status_code == 422


def test_no_token_is_401_and_an_unknown_conversation_404(server: Server) -> None:
    assert httpx2.post(f"{server.url}/api/chat", json={"message": "hi"}, timeout=30).status_code == 401
    assert httpx2.get(f"{server.url}/api/conversations", timeout=30).status_code == 401
    assert send(server, new_token(server), "hi", "no-such-id").status_code == 404


def test_chat_is_rate_limited_per_user(server: Server) -> None:
    server.app.state.chat_limiter = RateLimiter(1)
    a, b = new_token(server), new_token(server)
    server.llm(say("Hello."), say("Hello."))
    chat(server, a, "hi")
    refused = send(server, a, "hi")
    assert refused.status_code == 429 and refused.json()["code"] == "RATE_LIMITED"
    chat(server, b, "hi")  # another user has their own allowance


# ---- one message at a time --------------------------------------------------------------------


def test_a_second_message_while_one_is_running_is_409(server: Server) -> None:
    token = new_token(server)
    server.llm(say("Hello."))
    cid = conversation_of(chat(server, token, "hi"))
    server.app.state.chat.llm = SlowLLM(1.5)
    first: list[Events] = []
    thread = threading.Thread(target=lambda: first.append(chat(server, token, "slow one", cid)))
    thread.start()
    time.sleep(0.5)
    assert saved(server, token, cid)["busy"] is True
    second = send(server, token, "me too", cid)
    assert second.status_code == 409 and second.json()["code"] == "CONVERSATION_BUSY"
    thread.join(10)
    assert of(first[0], "done") and saved(server, token, cid)["busy"] is False
    texts = [m["text"] for m in saved(server, token, cid)["messages"]]
    assert "me too" not in texts


def test_a_marker_left_by_a_dead_server_expires(server: Server) -> None:
    token = new_token(server)
    server.llm(say("Hello."), say("Hello again."))
    cid = conversation_of(chat(server, token, "hi"))

    def mark(age: timedelta) -> None:
        with SessionLocal() as db:
            conv = db.get(Conversation, cid)
            assert conv is not None
            conv.busy_at, conv.busy_token = utcnow() - age, "someone-else"
            db.commit()

    mark(timedelta(minutes=2))
    assert send(server, token, "again", cid).status_code == 409
    mark(store.BUSY_STALE + timedelta(seconds=5))
    assert of(chat(server, token, "again", cid), "done")


def test_heartbeats_are_sent_while_the_model_thinks(server: Server) -> None:
    server.app.state.chat.llm = SlowLLM(0.6)
    server.app.state.chat.heartbeat_s = 0.1
    r = send(server, new_token(server), "hi")
    assert r.text.count(": ping\n\n") >= 2 and parse(r.text)[-1][0] == "done"


# ---- failures ---------------------------------------------------------------------------------


@pytest.mark.parametrize("error", [LLMUnavailable("gemini: daily_quota"), BudgetExceeded("LLM budget guard: $1.80 spent")])
def test_model_outage_or_spend_stop_is_the_friendly_text(server: Server, error: Exception) -> None:
    token = new_token(server)
    cid = previewed(server, token)
    server.app.state.chat.llm = FailingLLM(error)
    r = send(server, token, "also something sweet", cid)
    events = parse(r.text)
    assert reply_text(events) == render.BUSY_TEXT and of(events, "done") == [{"ended_by": "busy", "lang": "en", "price_limit": None}]
    assert "budget" not in r.text.lower() and "$" not in r.text and "quota" not in r.text
    assert httpx2.get(f"{server.url}/api/cart", headers=auth(token), timeout=30).json()["item_count"] == 1
    assert saved(server, token, cid)["messages"][-1]["text"] == render.BUSY_TEXT


def test_an_unreachable_ordering_system_keeps_cart_chat_and_the_open_preview(server: Server) -> None:
    token = new_token(server)
    cid = previewed(server, token)
    server.app.state.chat.tool_client = lambda t: McpToolClient(t, "http://127.0.0.1:1/mcp")
    events = chat(server, token, "yes", cid)
    assert of(events, "error") == [{"code": "GENIE_BUSY", "message": render.BUSY_TEXT}]
    body = saved(server, token, cid)
    assert body["busy"] is False and body["messages"][-1]["text"] == render.BUSY_TEXT and orders_of(token) == []
    server.mcp_client()
    assert of(chat(server, token, "yes", cid), "order") and len(orders_of(token)) == 1


@pytest.mark.parametrize("message", ["actually wait, show me something else", "no"])
def test_after_a_crashed_turn_an_old_preview_cannot_be_confirmed_by_surprise(server: Server, message: str) -> None:
    token = new_token(server)
    cid = previewed(server, token)
    if message == "no":
        server.app.state.chat.tool_client = lambda t: McpToolClient(t, "http://127.0.0.1:1/mcp")
    else:
        server.app.state.chat.llm = FailingLLM(RuntimeError("bug"))
    assert of(chat(server, token, message, cid), "error")
    server.mcp_client()
    server.llm(say("What would you like?"))
    chat(server, token, "yes", cid)
    assert orders_of(token) == []


def test_a_turn_that_takes_too_long_is_stopped_and_released(server: Server) -> None:
    token = new_token(server)
    server.app.state.chat.llm = SlowLLM(5)
    server.app.state.chat.turn_timeout_s = 0.5
    events = chat(server, token, "hi")
    assert of(events, "error")[0]["code"] == "GENIE_BUSY"
    assert saved(server, token, conversation_of(events))["busy"] is False


def test_disconnect_during_yes_still_places_exactly_one_order_and_saves_it(server: Server) -> None:
    token = new_token(server)
    cid = previewed(server, token)
    server.mcp_client(SlowPlace)
    body = {"conversation_id": cid, "message": "yes"}
    with httpx2.stream("POST", f"{server.url}/api/chat", json=body, headers=auth(token), timeout=30) as r:
        assert next(r.iter_lines()).startswith("event: conversation")
    assert orders_of(token) == []  # the browser left before the order existed
    reloaded = wait_until_free(server, token, cid)
    assert len(orders_of(token)) == 1
    assert "Order placed" in reloaded["messages"][-1]["text"] and reloaded["messages"][-1]["role"] == "assistant"


def test_state_save_fails_after_the_order_and_yes_again_places_nothing_more(
    server: Server, monkeypatch: pytest.MonkeyPatch
) -> None:
    token = new_token(server)
    cid = previewed(server, token)

    def broken(*args: Any, **kwargs: Any) -> None:
        raise RuntimeError("database went away")

    monkeypatch.setattr(store, "finish_turn", broken)
    events = chat(server, token, "yes", cid)
    assert "Order placed" in reply_text(events) and of(events, "order")
    assert of(events, "error")[0]["code"] == "NOT_SAVED" and not of(events, "done")
    monkeypatch.undo()
    assert saved(server, token, cid)["busy"] is False
    again = chat(server, token, "yes", cid)
    assert reply_text(again) == render.ALREADY_PLACED_TEXT and len(orders_of(token)) == 1


@pytest.mark.parametrize("asked", [{"max_price": 300}, {}], ids=["stated limit and budget", "budget only"])
def test_a_preview_card_has_one_budget_warning(server: Server, asked: dict[str, Any]) -> None:
    body = {"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 300}  # the dosa is Rs 343
    token = httpx2.post(f"{server.url}/api/eval/token", json=body, timeout=30).json()["token"]
    server.llm(call(("search_restaurants", {"query": "dosa", **asked})), *order_steps())
    card = of(chat(server, token, "one mysore masala dosa please"), "preview")[0]
    lines = card["notes"] + card["preview"]["warnings"]
    assert len([line for line in lines if "budget" in line]) == 1, lines


def test_a_refreshed_preview_is_text_plus_card_too(server: Server) -> None:
    token = new_token(server)
    cid = previewed(server, token)
    with SessionLocal() as db:  # as if ten minutes passed: the stored preview has expired
        conv = db.get(Conversation, cid)
        assert conv is not None
        old = (utcnow() - timedelta(minutes=1)).isoformat()
        conv.state = {**conv.state, "pending_preview": {**conv.state["pending_preview"], "expires_at": old}}
        db.commit()
    events = chat(server, token, "yes", cid)
    assert of(events, "preview") and orders_of(token) == []
    assert reply_text(events).startswith("That preview has expired") and "Ready to order?" in reply_text(events)
    assert "Order preview from" not in reply_text(events)
    with SessionLocal() as db:  # the model's history is as before: no rendered block, no card text
        conv = db.get(Conversation, cid)
        assert conv is not None
        assert "[The system then showed the user the order preview" in json.dumps(conv.state["messages"])


@pytest.mark.parametrize("final", ["done", "error"])
def test_the_conversation_is_free_before_the_final_event_is_sent(
    server: Server, monkeypatch: pytest.MonkeyPatch, final: str
) -> None:
    token = new_token(server)
    server.llm(say("Hello."))
    cid = conversation_of(chat(server, token, "hi"))
    markers: list[str | None] = []
    real = chat_routes.sse

    def spy(event: str, data: dict[str, Any]) -> str:
        if event == final:  # read the row at the moment the event is handed to the stream
            with SessionLocal() as db:
                conv = db.get(Conversation, cid)
                assert conv is not None
                markers.append(conv.busy_token)
        return real(event, data)

    monkeypatch.setattr(chat_routes, "sse", spy)
    server.app.state.chat.llm = ScriptedLLM(say("Sure.")) if final == "done" else FailingLLM(RuntimeError("bug"))
    assert of(chat(server, token, "again", cid), final)
    assert markers == [None]


@pytest.mark.parametrize(("broken", "event"), [("_read_cart", "cart"), ("_read_order", "order")])
def test_a_failed_cart_or_order_read_does_not_lose_the_turn(
    server: Server, monkeypatch: pytest.MonkeyPatch, broken: str, event: str
) -> None:
    def fail(*args: str) -> None:
        raise RuntimeError("database went away")

    monkeypatch.setattr(web_turn, broken, fail)
    token = new_token(server)
    server.llm(*order_steps())
    first = chat(server, token, "one mysore masala dosa please")
    second = chat(server, token, "yes", conversation_of(first))
    assert of(first if event == "cart" else second, event) == []
    assert of(first, "done") and of(first, "preview") and of(second, "done") and len(orders_of(token)) == 1
    assert "Order placed" in reply_text(second)


def test_a_turn_that_lost_its_marker_does_not_overwrite_newer_state(server: Server) -> None:
    token = new_token(server)
    server.llm(say("Hello."))
    cid = conversation_of(chat(server, token, "hi"))
    user_id = uid(token)
    with SessionLocal() as db:
        slow = store.begin_turn(db, user_id, cid, "slow one")
        conv = db.get(Conversation, cid)
        assert conv is not None
        conv.busy_at = utcnow() - store.BUSY_STALE - timedelta(seconds=5)
        db.commit()
    with SessionLocal() as db:
        newer = store.begin_turn(db, user_id, cid, "newer one")
    with SessionLocal() as db:  # the slow turn finishes late, while the newer one is running
        store.finish_turn(db, slow, ConversationState(turn=99), store.Reply(text="late", tools=[]))
        store.release(db, slow)
    with SessionLocal() as db:
        conv = db.get(Conversation, cid)
        assert conv is not None
        assert conv.busy_token == newer.busy_token and conv.state["turn"] != 99
    with SessionLocal() as db:
        store.finish_turn(db, newer, ConversationState(turn=7), store.Reply(text="new", tools=[]))
        store.release(db, newer)
        store.finish_turn(db, slow, ConversationState(turn=99), store.Reply(text="later still", tools=[]))
    with SessionLocal() as db:
        conv = db.get(Conversation, cid)
        assert conv is not None
        assert conv.state["turn"] == 7 and conv.busy_token is None


def test_shutdown_waits_for_a_running_turn_to_save(server: Server) -> None:
    app = create_app()  # its own server, because this test stops it
    with serving(app) as (stopping, instance):
        stopping.mcp_client()
        token = new_token(stopping)
        app.state.chat.llm = SlowLLM(1.0)
        with httpx2.stream("POST", f"{stopping.url}/api/chat", json={"message": "hi"}, headers=auth(token), timeout=30) as r:
            first = next(line for line in r.iter_lines() if line.startswith("data: "))
        cid = json.loads(first[len("data: ") :])["conversation_id"]
        time.sleep(0.3)  # the turn is now waiting for the model
        instance.should_exit = True
    body = saved(server, token, cid)  # read through the other server: the stopped one is gone
    assert body["busy"] is False and body["messages"][-1]["text"] == "Done thinking."


def test_drain_gives_up_after_its_timeout() -> None:
    async def scenario() -> bool:
        runtime = ChatRuntime(llm=ScriptedLLM(), tool_client=McpToolClient)
        await runtime.drain(1.0)  # nothing running: returns at once
        runtime.start(asyncio.sleep(10))
        started = time.monotonic()
        await runtime.drain(0.1)
        still_running = not next(iter(runtime.tasks)).done()
        return still_running and time.monotonic() - started < 5

    assert asyncio.run(scenario())


def test_one_failed_save_is_retried(server: Server, monkeypatch: pytest.MonkeyPatch) -> None:
    real = store.finish_turn
    failures = [RuntimeError("blip")]

    def flaky(*args: Any, **kwargs: Any) -> None:
        if failures:
            raise failures.pop()
        real(*args, **kwargs)

    monkeypatch.setattr(store, "finish_turn", flaky)
    token = new_token(server)
    server.llm(say("Hello."))
    events = chat(server, token, "hi")
    assert of(events, "done") and len(saved(server, token, conversation_of(events))["messages"]) == 2


# ---- rows, quick replies and the cart's buttons -----------------------------------------------


def set_qty(server: Server, token: str, qty: int) -> None:
    r = httpx2.patch(f"{server.url}/api/cart/items/{DOSA}", json={"qty": qty}, headers=auth(token), timeout=30)
    assert r.status_code == 200 and r.json()["items"][0]["qty"] == qty


def test_options_and_quick_replies_are_events_and_come_back_after_a_reload(server: Server) -> None:
    token = new_token(server)
    server.llm(call(("search_restaurants", {"query": "dosa"})), say(f"Here is one:\n- {DOSA}"))
    events = chat(server, token, "dosa options dikhao")
    (option,) = of(events, "options")[0]["options"]
    assert (option["dish_id"], option["veg_type"], option["number"]) == (DOSA, "veg", 1)
    assert option["line"] in reply_text(events).splitlines()  # the text is whole without the event
    names = [name for name, _ in events]
    assert names.index("options") < names.index("token")
    last = saved(server, token, conversation_of(events))["messages"][-1]
    assert last["options"] == [option] and last["preview"] is None and last["confirm_total"] is None
    assert last["quick"] == (of(events, "quick")[0]["quick"] if of(events, "quick") else [])


def test_a_preview_keeps_its_shape_and_has_quick_replies(server: Server) -> None:
    token = new_token(server)
    server.llm(*order_steps())
    events = chat(server, token, "one mysore masala dosa please")
    assert of(events, "quick")[0]["quick"][0] == {"label": "Make it 2", "message": "Make it 2"}
    assert reply_text(events) == "I picked the dosa.\n\nReady to order?"
    last = saved(server, token, conversation_of(events))["messages"][-1]
    assert last["preview"] == of(events, "preview")[0] and set(last["preview"]) == {"preview", "notes"}
    assert last["preview"]["preview"]["items"][0]["veg_type"] == "veg"
    assert last["quick"] == of(events, "quick")[0]["quick"]


def test_the_carts_buttons_then_yes_never_places_the_old_order(server: Server) -> None:
    token = new_token(server)
    cid = previewed(server, token)
    set_qty(server, token, 2)
    server.llm()  # a model call would fail
    events = chat(server, token, "yes", cid)
    assert orders_of(token) == [] and of(events, "preview")[0]["preview"]["items"][0]["qty"] == 2
    set_qty(server, token, 4)
    updated = chat(server, token, "See updated order", cid)
    assert orders_of(token) == [] and of(updated, "preview")[0]["preview"]["items"][0]["qty"] == 4
    # the cart may have changed somewhere else (an MCP client, another tab): the page needs it too,
    # or the fresh preview looks stale against the cart it still shows
    assert of(updated, "cart")[-1]["cart"]["items"][0]["qty"] == 4
    server.llm(call(("update_cart_item", {"dish_id": DOSA, "qty": 3})), call(("preview_order", {})), say("Done."))
    chat(server, token, "make it 3", cid)
    chat(server, token, "yes", cid)
    (order,) = orders_of(token)
    assert order.items[0]["qty"] == 3


# ---- limits per address and turns at once (D-48) ----------------------------------------------


def send_from(server: Server, token: str, ip: str, message: str = "hi") -> httpx2.Response:
    headers = {**auth(token), "CF-Connecting-IP": ip}
    return httpx2.post(f"{server.url}/api/chat", json={"message": message}, headers=headers, timeout=30)


def test_one_address_is_limited_whatever_account_it_uses(server: Server) -> None:
    server.app.state.chat_ip_limiter = RateLimiter(2)
    server.llm(say("Hello."), say("Hello."), say("Hello."))
    codes = [send_from(server, new_token(server), "203.0.113.5").status_code for _ in range(3)]
    assert codes == [200, 200, 429]
    assert send_from(server, new_token(server), "203.0.113.6").status_code == 200  # someone else


def test_the_days_limit_says_so(server: Server) -> None:
    server.app.state.chat_day_limiter = RateLimiter(1, window_s=24 * 3600)
    server.llm(say("Hello."))
    token = new_token(server)
    assert send_from(server, token, "203.0.113.5").status_code == 200
    refused = send_from(server, token, "203.0.113.5")
    assert refused.status_code == 429
    assert refused.json()["message"] == "You have reached today's chat limit. Try again in about 24 hours."
    assert refused.json()["details"]["window"] == "day"


def wait_for_free_slots(server: Server) -> None:
    deadline = time.time() + 15
    while server.app.state.chat_slots.used:
        assert time.time() < deadline, "a turn never gave its place back"
        time.sleep(0.05)


def test_a_full_house_is_told_genie_is_busy(server: Server) -> None:
    server.app.state.chat_slots = Slots(1)
    server.app.state.chat.llm = SlowLLM(1.5)
    server.app.state.chat_limiter = RateLimiter(1)
    a, b = new_token(server), new_token(server)
    thread = threading.Thread(target=lambda: chat(server, a, "hi"))
    thread.start()
    deadline = time.time() + 10
    while not server.app.state.chat_slots.used:
        assert time.time() < deadline
        time.sleep(0.02)
    refused = send(server, b, "hi")
    assert refused.status_code == 503 and refused.headers["retry-after"] == "30"
    assert refused.json() == {"code": "GENIE_BUSY", "message": render.BUSY_TEXT, "details": {"retry_after_s": 30}}
    assert httpx2.get(f"{server.url}/api/conversations", headers=auth(b), timeout=30).json() == []  # nothing saved
    thread.join(30)
    wait_for_free_slots(server)
    server.llm(say("Hello."))
    assert send(server, b, "hi").status_code == 200  # being turned away used up none of b's one message


@pytest.mark.parametrize("llm", [FailingLLM(RuntimeError("boom")), FailingLLM(LLMUnavailable("down"))])
def test_a_turn_that_fails_gives_its_place_back(server: Server, llm: FailingLLM) -> None:
    server.app.state.chat.llm = llm
    chat(server, new_token(server), "hi")
    wait_for_free_slots(server)


def test_a_turn_that_never_starts_gives_its_place_back(server: Server, monkeypatch: pytest.MonkeyPatch) -> None:
    token = new_token(server)
    assert send(server, token, "hi", "no-such-id").status_code == 404
    assert server.app.state.chat_slots.used == 0

    def broken(*_: Any) -> None:
        raise RuntimeError("database away")

    monkeypatch.setattr(chat_routes, "_begin", broken)
    assert send(server, token, "hi").status_code == 500
    assert server.app.state.chat_slots.used == 0


def test_a_closed_tab_gives_the_place_back_when_the_turn_ends(server: Server) -> None:
    server.app.state.chat.llm = SlowLLM(0.5)
    token = new_token(server)
    with httpx2.Client(timeout=30) as http:
        with http.stream("POST", f"{server.url}/api/chat", json={"message": "hi"}, headers=auth(token)) as r:
            assert r.status_code == 200
    assert server.app.state.chat_slots.used == 1  # the turn runs on (D-31), so it keeps its place
    wait_for_free_slots(server)


def test_an_open_chat_stream_holds_no_database_place(server: Server, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(server.app.state, "db_slots", anyio.Semaphore(1), raising=False)
    server.app.state.chat.llm = SlowLLM(3.0)
    token = new_token(server)
    with httpx2.Client(timeout=30) as http:
        with http.stream("POST", f"{server.url}/api/chat", json={"message": "hi"}, headers=auth(token)) as r:
            assert r.status_code == 200
            # The only place is free while the reply is still being written.
            assert httpx2.get(f"{server.url}/api/cart", headers=auth(token), timeout=2).status_code == 200
    wait_for_free_slots(server)
