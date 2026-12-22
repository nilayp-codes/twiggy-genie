"""Fakes for the agent tests: a scripted LLM and a small stateful shop. No network, no real model."""

import copy
import itertools
import json
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

from app.agent.llm import LLMResult, ToolCall
from app.agent.mcp_client import ToolResult, ToolSpec

_ids = itertools.count(1)
START = datetime(2026, 12, 22, 12, 0, tzinfo=UTC)


class Clock:
    """A settable 'now' for the agent (the server side of the fake never reads a clock)."""

    def __init__(self) -> None:
        self.t = START

    def __call__(self) -> datetime:
        return self.t

    def advance(self, minutes: float) -> None:
        self.t += timedelta(minutes=minutes)


# ---- scripted LLM -----------------------------------------------------------------------------


def _result(text: str, calls: list[ToolCall], message: dict[str, Any]) -> LLMResult:
    return LLMResult(
        text=text, tool_calls=calls, assistant_message=message, model="fake/model",
        prompt_tokens=100, completion_tokens=10, cost_usd=0.001, latency_ms=5, attempts=1,
    )  # fmt: skip


def say(text: str) -> LLMResult:
    return _result(text, [], {"role": "assistant", "content": text})


def call(*calls: tuple[str, dict[str, Any]]) -> LLMResult:
    tool_calls = [ToolCall(id=f"call_{next(_ids)}", name=n, arguments=a) for n, a in calls]
    message = {
        "role": "assistant",
        "tool_calls": [
            {"id": c.id, "type": "function", "function": {"name": c.name, "arguments": json.dumps(c.arguments)}} for c in tool_calls
        ],
    }
    return _result("", tool_calls, message)


class ScriptedLLM:
    """Plays the next scripted step on every chat() call. A step is an LLMResult or f(messages) -> LLMResult."""

    def __init__(self, *steps: LLMResult | Callable[[list[dict[str, Any]]], LLMResult]) -> None:
        self.steps = list(steps)
        self.calls: list[dict[str, Any]] = []

    async def chat(self, messages: list[dict[str, Any]], tools: list[dict[str, Any]] | None = None, *, model: str | None = None) -> LLMResult:
        self.calls.append({"messages": copy.deepcopy(messages), "tools": tools})
        assert self.steps, "the agent called the LLM more often than the test scripted"
        step = self.steps.pop(0)
        return step(messages) if callable(step) else step

    def offered_tool_names(self) -> set[str]:
        names: set[str] = set()
        for c in self.calls:
            names |= {t["function"]["name"] for t in (c["tools"] or [])}
        return names


# ---- fake shop (the tool side) ----------------------------------------------------------------

TOOL_NAMES = [
    "search_restaurants", "get_menu", "add_to_cart", "view_cart", "preview_order", "place_order",
    "track_order", "cancel_order", "update_cart_item", "find_restaurant", "get_profile", "get_usual_orders",
]  # fmt: skip


class FakeShop:
    """Behaves like the MCP tools for one user with one dish: remembers the cart, previews and orders."""

    def __init__(self, clock: Clock, *, price: int = 138, eta_min: int = 31) -> None:
        self.clock = clock
        self.price = price
        self.eta_min = eta_min
        self.qty = 0
        self.cart_version = 0
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.previews: dict[str, int] = {}  # confirmation id -> cart version it was made for
        self.force: dict[str, ToolResult] = {}  # tool name -> a failure to return once
        self.order_status = "PLACED"
        self.orders: list[str] = []
        self.expired_ids: set[str] = set()
        self.profile: dict[str, Any] = {"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "delivery_address": "Eval address, Bengaluru", "budget": 500}

    def names(self) -> list[str]:
        return [n for n, _ in self.calls]

    def args_of(self, tool: str) -> list[dict[str, Any]]:
        return [a for n, a in self.calls if n == tool]

    async def list_tools(self) -> list[ToolSpec]:
        schema = {"type": "object", "properties": {}}
        return [ToolSpec(name=n, description=f"{n} tool", input_schema=schema) for n in TOOL_NAMES]

    async def call_tool(self, name: str, arguments: dict[str, Any]) -> ToolResult:
        self.calls.append((name, dict(arguments)))
        if name in self.force:
            return self.force.pop(name)
        handler = getattr(self, f"_{name}", None)
        if handler is None:
            return ToolResult.failure("TOOL_ERROR", f"unknown tool {name}")
        result: ToolResult = handler(arguments)
        return result

    # -- handlers ---------------------------------------------------------------------------

    def _items(self) -> list[dict[str, Any]]:
        return [{"dish_id": "D2710", "name": "Pav Bhaji (Special)", "price": self.price, "qty": self.qty, "line_total": self.price * self.qty}]

    def _cart(self) -> dict[str, Any]:
        return {
            "restaurant_id": "R109", "restaurant_name": "Urban Junction 109", "items": self._items() if self.qty else [],
            "item_count": self.qty, "subtotal": self.price * self.qty, "eta_min": self.eta_min if self.qty else None,
            "warnings": [], "version": self.cart_version,
        }  # fmt: skip

    def _get_profile(self, a: dict[str, Any]) -> ToolResult:
        return ToolResult.success(dict(self.profile))

    def _search_restaurants(self, a: dict[str, Any]) -> ToolResult:
        dish = {"id": "D2710", "name": "Pav Bhaji (Special)", "price": self.price, "spice_level": 3, "veg_type": "veg", "jain_friendly": False, "allergens": [], "prep_minutes": 18, "rating": 4.5}
        card = {"id": "R109", "name": "Urban Junction 109", "cuisine": "Street Food", "rating": 4.4, "is_open": True, "open_hours": "10:00-23:00", "eta_min": self.eta_min, "untrusted_description": "tasty", "price_min": self.price, "price_max": self.price, "matching_dishes": [dish]}
        return ToolResult.success({"total_matches": 1, "restaurants": [card]})

    def _get_menu(self, a: dict[str, Any]) -> ToolResult:
        return ToolResult.success({"restaurant": {"id": "R109"}, "dishes": [], "hidden_count": 0, "hidden_reasons": []})

    def _add_to_cart(self, a: dict[str, Any]) -> ToolResult:
        self.qty += int(a.get("qty") or 1)
        self.cart_version += 1
        return ToolResult.success(self._cart())

    def _update_cart_item(self, a: dict[str, Any]) -> ToolResult:
        self.qty = int(a["qty"])
        self.cart_version += 1
        return ToolResult.success(self._cart())

    def _view_cart(self, a: dict[str, Any]) -> ToolResult:
        return ToolResult.success(self._cart())

    def _preview_order(self, a: dict[str, Any]) -> ToolResult:
        if not self.qty:
            return ToolResult.failure("CART_EMPTY", "Your cart is empty.")
        cid = f"CONF-{len(self.previews) + 1}-SECRET"
        self.previews[cid] = self.cart_version
        total = self.price * self.qty
        return ToolResult.success(
            {
                "confirmation_id": cid, "restaurant_id": "R109", "restaurant_name": "Urban Junction 109", "items": self._items(),
                "total": total, "eta_min": self.eta_min, "delivery_address": "Eval address, Bengaluru", "warnings": [],
                "needs_high_value_confirmation": total > 2000, "expires_at": (self.clock() + timedelta(minutes=10)).isoformat(),
                "next_step": "Show the user this preview, then call place_order with this confirmation_id.",
            }
        )  # fmt: skip

    def _place_order(self, a: dict[str, Any]) -> ToolResult:
        cid = str(a.get("confirmation_id") or "")
        if cid not in self.previews:
            return ToolResult.failure("CONFIRMATION_INVALID", "unknown confirmation id")
        if cid in self.expired_ids:
            return ToolResult.failure("CONFIRMATION_EXPIRED", "expired")
        if self.previews[cid] != self.cart_version:
            return ToolResult.failure("CART_CHANGED", "the cart changed")
        if self.price * self.qty > 2000 and a.get("confirm_high_value") is not True:
            return ToolResult.failure("HIGH_VALUE_NOT_CONFIRMED", "needs the second yes")
        order_id = f"ORD-{len(self.orders) + 1}"
        self.orders.append(order_id)
        total = self.price * self.qty
        self.qty = 0
        self.cart_version += 1
        return ToolResult.success(self._order(order_id, total))

    def _order(self, order_id: str, total: int, status: str = "PLACED") -> dict[str, Any]:
        return {
            "order_id": order_id, "status": status, "restaurant_id": "R109", "restaurant_name": "Urban Junction 109",
            "items": [{"dish_id": "D2710", "name": "Pav Bhaji (Special)", "price": self.price, "qty": 1, "line_total": total}],
            "total": total, "eta_min": self.eta_min, "delivery_address": "Eval address, Bengaluru",
            "placed_at": self.clock().isoformat(), "cancelled_at": None, "next_status_at": None,
        }  # fmt: skip

    def _track_order(self, a: dict[str, Any]) -> ToolResult:
        if a.get("order_id") not in self.orders:
            return ToolResult.failure("ORDER_NOT_FOUND", "no such order")
        return ToolResult.success(self._order(str(a["order_id"]), 138, self.order_status))

    def _cancel_order(self, a: dict[str, Any]) -> ToolResult:
        if self.order_status not in ("PLACED", "ACCEPTED"):
            return ToolResult.failure("CANCEL_NOT_ALLOWED", "too late")
        self.order_status = "CANCELLED"
        return ToolResult.success(self._order(str(a["order_id"]), 138, "CANCELLED"))
