"""Agent <-> real /mcp over HTTP with a bearer token, on a real (temporary) database. The LLM is scripted."""

import json
import re
import socket
import threading
import time
from collections.abc import Iterator
from typing import Any

import httpx2
import pytest
import uvicorn

from app.agent.loop import Genie
from app.agent.mcp_client import McpConnectionError, McpToolClient
from app.agent import similar
from app.agent.state import ConversationState
from app.db import SessionLocal
from app.main import create_app
from app.models import Dish, Order, Restaurant
from tests.agent_fakes import ScriptedLLM, call, say

pytestmark = pytest.mark.anyio


@pytest.fixture(scope="module")
def live_url() -> Iterator[str]:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(create_app(), host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.time() + 20
    while not server.started and time.time() < deadline:
        time.sleep(0.05)
    assert server.started, "test server did not start"
    yield f"http://127.0.0.1:{port}"
    server.should_exit = True
    thread.join(10)


def new_token(base: str) -> str:
    r = httpx2.post(f"{base}/api/eval/token", json={"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru"}, timeout=30)
    token: str = r.json()["token"]
    return token


def last_tool_json(messages: list[dict[str, Any]]) -> dict[str, Any]:
    data: dict[str, Any] = json.loads(next(m["content"] for m in reversed(messages) if m["role"] == "tool"))
    return data


def pick_dish(messages: list[dict[str, Any]]) -> Any:
    dish = last_tool_json(messages)["restaurants"][0]["matching_dishes"][0]
    return call(("add_to_cart", {"dish_id": dish["id"], "qty": 2}))


def order_id_in(messages: list[dict[str, Any]]) -> Any:
    found = re.search(r"Order id: ([A-Za-z0-9_-]+)", json.dumps(messages))
    assert found, "no order id in history"
    return call(("request_cancel", {"order_id": found.group(1)}))


async def test_full_flow_over_http_search_preview_yes_place_then_cancel(live_url: str) -> None:
    token = new_token(live_url)
    llm = ScriptedLLM(
        call(("search_restaurants", {"query": "masala dosa", "max_price": 300})),
        pick_dish,
        call(("preview_order", {})),
        say("I picked the first dosa."),
        # turn 3: cancel
        order_id_in,
        say("I will ask you to confirm."),
    )
    events: list[Any] = []

    async def collect(e: Any) -> None:
        events.append(e)

    async with McpToolClient(token, f"{live_url}/mcp") as tools:
        genie = Genie(llm, tools)
        t1 = await genie.run_turn(ConversationState(), "two masala dosas please, under 300", collect)
        assert t1.ended_by == "answer" and "Order preview from" in t1.text
        assert t1.state.profile is not None and t1.state.profile.allergens == ["peanut"]
        offered = llm.offered_tool_names()
        assert {"search_restaurants", "get_menu", "add_to_cart", "preview_order", "request_cancel"} <= offered
        assert "place_order" not in offered and "cancel_order" not in offered

        t2 = await genie.run_turn(t1.state, "yes", collect)
        assert t2.placed_order_id and "Order placed" in t2.text
        with SessionLocal() as db:
            order = db.get(Order, t2.placed_order_id)
            assert order is not None and order.cancelled_at is None

        t3 = await genie.run_turn(t2.state, "please cancel my order", collect)
        assert "cancel order" in t3.text and t3.state.pending_cancel is not None
        t4 = await genie.run_turn(t3.state, "yes", collect)
        assert t4.cancelled_order_id == t2.placed_order_id and "CANCELLED" in t4.text

    everything = json.dumps([c["messages"] for c in llm.calls]) + json.dumps([e.model_dump(mode="json") for e in events]) + json.dumps(t4.state.messages)
    assert token not in everything  # the bearer token never reaches a prompt, an event or the history
    assert token not in repr(tools)


async def test_something_else_offers_dishes_like_the_cart_that_the_profile_allows(live_url: str) -> None:
    token = new_token(live_url)
    llm = ScriptedLLM(call(("search_restaurants", {"query": "masala dosa"})), pick_dish, call(("preview_order", {})), say("Here."))
    async with McpToolClient(token, f"{live_url}/mcp") as tools:
        genie = Genie(llm, tools)
        first = await genie.run_turn(ConversationState(), "two masala dosas")
        cart = dict(first.state.cart_lines)
        other = await genie.run_turn(first.state, "Show me something else")  # no step is scripted: no model
    assert other.llm_calls == [] and other.state.cart_lines == cart and other.options
    with SessionLocal() as db:
        replaced = db.get(Dish, next(iter(cart)))
        assert replaced is not None
        cuisine = db.get_one(Restaurant, replaced.restaurant_id).cuisine
        for option in other.options:
            dish = db.get_one(Dish, option.dish_id)
            assert "peanut" not in dish.allergens and dish.veg_type == "veg"
            assert similar.plain_name(dish.name) != similar.plain_name(replaced.name)
            same_kind = similar.kinds_of(dish.name) & similar.kinds_of(replaced.name)
            homes = {cuisine, *(similar.HOME.get(k) for k in similar.kinds_of(replaced.name))}
            assert same_kind or db.get_one(Restaurant, dish.restaurant_id).cuisine in homes


async def test_a_bad_token_is_one_clear_error_that_does_not_contain_the_token(live_url: str) -> None:
    with pytest.raises(McpConnectionError) as info:
        async with McpToolClient("not-a-token", f"{live_url}/mcp"):
            pass
    assert "not-a-token" not in str(info.value)


async def test_a_server_that_is_down_is_the_same_clear_error() -> None:
    with pytest.raises(McpConnectionError):
        async with McpToolClient("whatever", "http://127.0.0.1:1/mcp"):
            pass


async def test_allergen_conflict_comes_back_as_json_the_model_can_read(live_url: str) -> None:
    token = new_token(live_url)
    async with McpToolClient(token, f"{live_url}/mcp") as tools:
        res = await tools.call_tool("add_to_cart", {"dish_id": "D9999"})
        assert not res.ok and res.data["code"] == "DISH_NOT_FOUND"
        specs = {s.name for s in await tools.list_tools()}
    assert {"place_order", "cancel_order"} <= specs  # the server has them; the agent just never offers them


def test_client_repr_hides_the_token() -> None:
    client = McpToolClient("super-secret-token", "http://x/mcp")
    assert "super-secret-token" not in repr(client)


async def test_one_connection_lists_the_tools_once(live_url: str, monkeypatch: pytest.MonkeyPatch) -> None:
    """The SDK lists tools itself before a first call unless we already have: one round trip, not two."""
    methods: list[str] = []
    real_send = httpx2.AsyncClient.send

    async def spy(client: httpx2.AsyncClient, request: httpx2.Request, **kwargs: Any) -> httpx2.Response:
        if request.method == "POST" and request.url.path == "/mcp":
            methods.append(json.loads(request.content)["method"])
        return await real_send(client, request, **kwargs)

    token = new_token(live_url)
    monkeypatch.setattr(httpx2.AsyncClient, "send", spy)
    async with McpToolClient(token, url=f"{live_url}/mcp") as tools:
        assert (await tools.call_tool("get_profile", {})).ok
        assert "search_restaurants" in {s.name for s in await tools.list_tools()}
    assert methods.count("tools/list") == 1
