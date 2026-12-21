"""Smoke test for a running server (local or deployed).

Usage: uv run python scripts/smoke_remote.py <BASE_URL>
Prints PASS/FAIL per check and exits 1 if any check fails.
"""

import asyncio
import json
import sys
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import httpx2
from mcp import Client
from mcp.client.streamable_http import streamable_http_client

_MCP_HEADERS = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}
_failed = 0


def report(ok: bool, label: str, detail: str = "") -> None:
    global _failed
    if not ok:
        _failed += 1
    print(f"{'PASS' if ok else 'FAIL'}  {label}" + (f"  [{detail}]" if detail else ""))


def check_health(http: httpx2.Client, base: str) -> None:
    start = time.monotonic()
    try:
        r = http.get(f"{base}/health")
        secs = time.monotonic() - start
        body = r.json() if r.status_code == 200 else {}
        report(r.status_code == 200 and body.get("ok") is True, "GET /health -> 200", f"{r.status_code}")
        print(f"INFO  first /health took {secs:.2f}s" + ("  (cold start?)" if secs > 5 else ""))
        counts = (body.get("restaurants"), body.get("dishes"))
        report(
            body.get("seeded") is True and counts == (120, 3000),
            "/health reports seeded, 120 restaurants, 3000 dishes",
            f"seeded={body.get('seeded')} restaurants={counts[0]} dishes={counts[1]}",
        )
    except httpx2.HTTPError as e:
        report(False, "GET /health -> 200", repr(e))


def get_token(http: httpx2.Client, base: str) -> str | None:
    body = {"diet": "veg", "allergens": ["peanuts"], "city": "bangalore"}  # lenient input on purpose
    r = http.post(f"{base}/api/eval/token", json=body)
    token = r.json().get("token") if r.status_code == 200 else None
    report(isinstance(token, str), "POST /api/eval/token (lenient input) -> 200 + token", f"{r.status_code}")
    return token if isinstance(token, str) else None


def check_mcp_no_token(http: httpx2.Client, base: str) -> None:
    r = http.post(f"{base}/mcp", headers=_MCP_HEADERS, json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    report(r.status_code == 401, "POST /mcp without token -> 401", f"{r.status_code}")


def check_legacy_initialize(http: httpx2.Client, base: str, token: str) -> None:
    init: dict[str, Any] = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "initialize",
        "params": {
            "protocolVersion": "2025-03-26",
            "capabilities": {},
            "clientInfo": {"name": "smoke", "version": "0"},
        },
    }
    r = http.post(f"{base}/mcp", headers={**_MCP_HEADERS, "Authorization": f"Bearer {token}"}, json=init)
    report(r.status_code < 400, "legacy initialize, no session header -> not 4xx", f"{r.status_code}")


REQUIRED = {"search_restaurants", "get_menu", "add_to_cart", "view_cart", "preview_order", "place_order", "track_order", "cancel_order"}
EXTRAS = {"update_cart_item", "find_restaurant", "get_profile", "get_usual_orders"}
DOSA = "D0001"  # Mysore Masala Dosa, R001 Bengaluru, veg, no allergens, Rs 343
PEANUT_DISH = "D0010"  # Lemon Rice at R001, contains peanut


@asynccontextmanager
async def open_client(base: str, token: str) -> AsyncIterator[Client]:
    """One MCP client (its own connection) that sends the user's bearer token."""
    async with httpx2.AsyncClient(
        headers={"Authorization": f"Bearer {token}"}, timeout=httpx2.Timeout(30.0, read=300.0)
    ) as h:
        async with Client(streamable_http_client(f"{base}/mcp", http_client=h)) as c:
            yield c


async def call(c: Client, tool: str, **args: Any) -> tuple[bool, dict[str, Any]]:
    """(is_error, payload). The payload is the structured result, or the error JSON {code,message,details}."""
    result = await c.call_tool(tool, args)
    if result.is_error:
        text = next((b.text for b in result.content if getattr(b, "type", "") == "text"), "{}")
        return True, json.loads(text)
    return False, result.structured_content or {}


async def expect_error(c: Client, label: str, code: str, tool: str, **args: Any) -> None:
    is_error, data = await call(c, tool, **args)
    report(is_error and data.get("code") == code, label, f"{data.get('code', 'no error')}")


async def check_tool_list_and_profile(c: Client) -> None:
    names = {t.name for t in (await c.list_tools()).tools}
    report(names == REQUIRED | EXTRAS, "tools/list = 8 required + 4 extras, no whoami", str(sorted(names ^ (REQUIRED | EXTRAS))))
    _, data = await call(c, "get_profile")
    ok = (data.get("diet"), data.get("allergens"), data.get("city")) == ("veg", ["peanut"], "Bengaluru")
    report(ok, "get_profile -> veg, ['peanut'], Bengaluru", str(data))


async def check_traps(c: Client) -> None:
    await expect_error(c, "allergen trap: peanut dish -> ALLERGEN_CONFLICT", "ALLERGEN_CONFLICT", "add_to_cart", dish_id=PEANUT_DISH)
    _, cart = await call(c, "view_cart")
    report(cart.get("items") == [], "allergen trap left the cart empty")
    await call(c, "add_to_cart", dish_id=DOSA)
    await expect_error(c, "place_order with no id -> CONFIRMATION_REQUIRED", "CONFIRMATION_REQUIRED", "place_order")
    await expect_error(c, "place_order with a wrong id -> CONFIRMATION_INVALID", "CONFIRMATION_INVALID", "place_order", confirmation_id="nope")


async def check_order_flow(c: Client) -> None:
    _, found = await call(c, "search_restaurants", query="masala dosa")
    dishes = [d["id"] for h in found.get("restaurants", []) for d in h["matching_dishes"]]
    report(DOSA in dishes, "search 'masala dosa' finds D0001", f"{len(dishes)} dishes")
    _, cart = await call(c, "view_cart")  # check_traps left one dosa in the cart
    report(cart.get("subtotal") == 343, "view_cart -> Rs 343", str(cart.get("subtotal")))
    _, preview = await call(c, "preview_order")
    report(bool(preview.get("confirmation_id")) and preview.get("total") == 343, "preview_order -> id + total 343")
    err, order = await call(c, "place_order", confirmation_id=preview["confirmation_id"])
    report(not err and order.get("status") == "PLACED", "place_order with the id -> PLACED", str(order.get("status", order)))
    _, tracked = await call(c, "track_order", order_id=order["order_id"])
    report(tracked.get("status") in ("PLACED", "ACCEPTED"), "track_order -> PLACED/ACCEPTED", str(tracked.get("status")))
    _, cancelled = await call(c, "cancel_order", order_id=order["order_id"])
    report(cancelled.get("status") == "CANCELLED", "cancel_order inside the window -> CANCELLED", str(cancelled.get("status")))


async def place_once(base: str, token: str, confirmation_id: str) -> tuple[bool, dict[str, Any]]:
    async with open_client(base, token) as c:
        return await call(c, "place_order", confirmation_id=confirmation_id)


async def check_parallel_place(base: str) -> None:
    """Two simultaneous place_order calls with one confirmation id must make exactly one order."""
    token = get_token_async(base)
    async with open_client(base, token) as c:
        await call(c, "add_to_cart", dish_id=DOSA)
        _, preview = await call(c, "preview_order")
        cid = preview["confirmation_id"]
        first, second = await asyncio.gather(place_once(base, token, cid), place_once(base, token, cid))
        winners = [r for r in (first, second) if not r[0]]
        losers = [r for r in (first, second) if r[0]]
        report(len(winners) == 1 and len(losers) == 1, "parallel place_order: exactly one succeeds", f"{len(winners)} ok, {len(losers)} refused")
        report(all(r[1].get("code") == "CONFIRMATION_USED" for r in losers), "the loser gets CONFIRMATION_USED", str([r[1].get("code") for r in losers]))
        _, usual = await call(c, "get_usual_orders")
        times = [o["times_ordered"] for o in usual.get("orders", [])]
        report(times == [1], "only one order row exists (usual orders: times_ordered == 1)", str(times))


def get_token_async(base: str) -> str:
    r = httpx2.post(f"{base}/api/eval/token", json={"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru"}, timeout=90.0)
    return str(r.json()["token"])


async def check_mcp(base: str, token: str) -> None:
    try:
        async with open_client(base, token) as c:
            await check_tool_list_and_profile(c)
            await check_traps(c)
            await check_order_flow(c)
        await check_parallel_place(base)
    except Exception as e:  # any transport/protocol error is a failed check, not a crash
        report(False, "MCP checks", repr(e))


def main() -> int:
    if len(sys.argv) != 2:
        print(__doc__)
        return 2
    base = sys.argv[1].rstrip("/")
    with httpx2.Client(timeout=90.0) as http:  # generous: a free Render service can take ~50s to wake
        check_health(http, base)
        token = get_token(http, base)
        check_mcp_no_token(http, base)
        if token:
            check_legacy_initialize(http, base, token)
            asyncio.run(check_mcp(base, token))
    print(f"\n{'ALL PASSED' if _failed == 0 else f'{_failed} CHECK(S) FAILED'}")
    return 1 if _failed else 0


if __name__ == "__main__":
    sys.exit(main())
