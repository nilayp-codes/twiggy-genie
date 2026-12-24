"""Smoke test for a running server (local or deployed).

Usage: uv run python scripts/smoke_remote.py <BASE_URL>
Prints PASS/FAIL per check and exits 1 if any check fails.

The web checks sign up a throwaway account and place one order through the chat, which makes a few
real model calls on the server (about 4). "my usual" is answered without any.
"""

import asyncio
import json
import secrets
import sys
import time
from collections.abc import AsyncIterator, Callable, Iterator
from contextlib import asynccontextmanager
from typing import Any

import httpx2
from mcp import Client
from mcp.client.streamable_http import streamable_http_client

_MCP_HEADERS = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}
_failed = 0
WEB_ORIGIN = "https://trytwiggygenie.vercel.app"  # the live frontend's main link
OTHER_ORIGIN = "https://example.com"  # any site that is not ours
MEMORY_ALARM_MB = 470  # the free instance has 512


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
        print(f"INFO  database={body.get('database')} memory={body.get('memory_mb')} MB peak={body.get('peak_memory_mb')} MB")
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


def check_cors(http: httpx2.Client, base: str) -> None:
    """The preflight a browser sends before POST /api/chat: our frontend may call, another site may not."""
    for origin, allowed in ((WEB_ORIGIN, True), (OTHER_ORIGIN, False)):
        asked = {"Access-Control-Request-Method": "POST", "Access-Control-Request-Headers": "authorization,content-type"}
        r = http.options(f"{base}/api/chat", headers={"Origin": origin, **asked})
        granted = r.headers.get("access-control-allow-origin")
        if allowed:
            headers = r.headers.get("access-control-allow-headers", "").lower()
            ok = r.status_code == 200 and granted == origin and "authorization" in headers
        else:
            ok = r.status_code >= 400 and granted is None
        verdict = "accepted" if allowed else "refused"
        report(ok, f"CORS preflight from {origin} -> {verdict}", f"{r.status_code} allow-origin={granted}")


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


# ---- the web API: account, profile, chat ----------------------------------------------------------

Events = list[tuple[str, dict[str, Any]]]


def chat_turn(
    http: httpx2.Client, base: str, auth: dict[str, str], message: str, cid: str | None = None,
    then: Callable[[str], None] | None = None,
) -> Events:  # fmt: skip
    """Send one message and read the SSE stream. `then(conversation_id)` runs the moment the final event
    has been read, while this stream is still open: the next message must be accepted right away."""
    body = {"message": message, **({"conversation_id": cid} if cid else {})}
    events: Events = []
    started, first, name = time.monotonic(), 0.0, ""
    with http.stream("POST", f"{base}/api/chat", json=body, headers=auth) as r:
        if r.status_code != 200:
            r.read()
            report(False, f"POST /api/chat {message!r} -> 200", f"{r.status_code} {r.text[:200]}")
            return events
        for line in r.iter_lines():
            first = first or time.monotonic() - started
            if line.startswith("event: "):
                name = line[len("event: ") :]
            elif line.startswith("data: "):
                events.append((name, json.loads(line[len("data: ") :])))
                if name in ("done", "error"):
                    print(f"INFO  chat {message!r}: first event {first:.2f}s, total {time.monotonic() - started:.2f}s")
                    if then:
                        then(str(events[0][1]["conversation_id"]))
    return events


def of(events: Events, name: str) -> list[dict[str, Any]]:
    return [data for event, data in events if event == name]


def check_summary(http: httpx2.Client, base: str, auth: dict[str, str]) -> None:
    """The public signup counts equal what search allows the account just made."""
    query = {"city": "Bengaluru", "diet": "veg", "allergens": "peanut", "max_price": "300"}
    r = http.get(f"{base}/api/catalog/summary", params=query)
    public = r.json() if r.status_code == 200 else {}
    mine = http.get(f"{base}/api/restaurants", headers=auth, params={"max_price": "300"}).json()
    got = (public.get("dish_count"), public.get("restaurant_count"))
    report(got == (mine["total_dishes"], mine["total_matches"]), "GET /api/catalog/summary -> the counts search gives", f"{r.status_code} {got}")


def check_account(http: httpx2.Client, base: str) -> dict[str, str] | None:
    """Signup, login, profile read and edit. Returns the auth header of the new account."""
    email, password = f"smoke-{secrets.token_hex(8)}@example.com", secrets.token_urlsafe(18)
    signup = {"email": email, "password": password, "diet": "veg", "allergens": ["peanut"], "city": "Bengaluru"}
    r = http.post(f"{base}/api/auth/signup", json=signup)
    report(r.status_code == 201 and bool(r.json().get("token")), "POST /api/auth/signup -> 201 + token", f"{r.status_code}")
    r = http.post(f"{base}/api/auth/login", json={"email": email, "password": password})
    token = r.json().get("token") if r.status_code == 200 else None
    report(bool(token), "POST /api/auth/login -> 200 + token", f"{r.status_code}")
    wrong = http.post(f"{base}/api/auth/login", json={"email": email, "password": password + "x"})
    report(wrong.status_code == 401, "login with a wrong password -> 401", f"{wrong.status_code}")
    if not token:
        return None
    auth = {"Authorization": f"Bearer {token}"}
    p = http.get(f"{base}/api/profile", headers=auth).json()
    ok = (p.get("diet"), p.get("allergens"), p.get("city")) == ("veg", ["peanut"], "Bengaluru")
    report(ok, "GET /api/profile -> what was signed up", f"{p.get('diet')} {p.get('allergens')} {p.get('city')}")
    check_summary(http, base, auth)
    p = http.put(f"{base}/api/profile", headers=auth, json={"budget": 800}).json()
    report(p.get("budget") == 800 and p.get("allergens") == ["peanut"], "PUT /api/profile changes only the budget", str(p.get("budget")))
    return auth


def check_chat(http: httpx2.Client, base: str, auth: dict[str, str]) -> None:
    """One order through the chat, with "yes" sent the moment the first reply is done, then a reload."""
    second: Events = []
    asked = "Order me one Mysore Masala Dosa."
    first = chat_turn(http, base, auth, asked, then=lambda cid: second.extend(chat_turn(http, base, auth, "yes", cid)))
    preview = of(first, "preview")
    report(bool(preview) and bool(of(first, "done")), "chat: an order request ends with a preview", str(of(first, "done") or of(first, "error")))
    if preview:
        report("confirmation_id" not in json.dumps(first), "chat: no confirmation id in the stream")
    order = of(second, "order")
    report(bool(order) and order[0]["order"]["status"] == "PLACED", "chat: an immediate 'yes' is accepted and PLACED", str(of(second, "done") or of(second, "error")))
    if not first:
        return
    cid = first[0][1]["conversation_id"]
    r = http.get(f"{base}/api/conversations/{cid}", headers=auth)
    body = r.json() if r.status_code == 200 else {}
    roles = [m["role"] for m in body.get("messages", [])]
    report(roles == ["user", "assistant", "user", "assistant"] and body.get("busy") is False, "reload shows both turns, not busy", f"{r.status_code} {roles}")
    placed = http.get(f"{base}/api/orders", headers=auth).json()
    report(len(placed) == 1, "GET /api/orders -> exactly one order", str(len(placed)))
    check_usual(http, base, auth)


def check_usual(http: httpx2.Client, base: str, auth: dict[str, str]) -> None:
    """After one order: the card offers it again, and "my usual" previews it without a model."""
    card = http.get(f"{base}/api/orders/usual", headers=auth).json().get("card") or {}
    message = card.get("order", {}).get("message", "")
    report(card.get("kind") == "again" and message.startswith("Order again: "), "GET /api/orders/usual -> order again", message)
    events = chat_turn(http, base, auth, "mera usual")
    done = of(events, "done")
    # "gate": code answered this turn, no model was asked
    ok = bool(of(events, "preview")) and bool(done) and done[0].get("ended_by") == "gate"
    report(ok, "chat: 'mera usual' -> a preview, answered by code", str(done or of(events, "error")))


# ---- the live order status stream ------------------------------------------------------------------


def next_status(lines: Iterator[str]) -> str | None:
    """The status in the next "status" event (heartbeats are skipped). None once the stream has ended."""
    for line in lines:
        if line.startswith("data: "):
            return str(json.loads(line[len("data: ") :])["order"]["status"])
    return None


def place_dosa(http: httpx2.Client, base: str, auth: dict[str, str]) -> str:
    http.post(f"{base}/api/cart/items", json={"dish_id": DOSA}, headers=auth)
    confirmation_id = http.post(f"{base}/api/orders/preview", headers=auth).json()["confirmation_id"]
    order = http.post(f"{base}/api/orders", json={"confirmation_id": confirmation_id}, headers=auth).json()
    return str(order["order_id"])


def check_order_streams(http: httpx2.Client, base: str) -> None:
    """Three streams at once: each says PLACED at once, then the cancellation, then ends."""
    auth = {"Authorization": f"Bearer {get_token_async(base)}"}
    stranger = {"Authorization": f"Bearer {get_token_async(base)}"}
    ids = [place_dosa(http, base, auth) for _ in range(3)]
    urls = [f"{base}/api/orders/{order_id}/stream" for order_id in ids]
    refused = http.get(urls[0], headers=stranger)
    report(refused.status_code == 404, "another user's order stream -> 404", f"{refused.status_code}")
    started = time.monotonic()
    with (
        http.stream("GET", urls[0], headers=auth) as a,
        http.stream("GET", urls[1], headers=auth) as b,
        http.stream("GET", urls[2], headers=auth) as c,
    ):
        streams = [r.iter_lines() for r in (a, b, c)]
        first = [next_status(lines) for lines in streams]
        report(first == ["PLACED"] * 3, "3 order streams each send the status at once", f"{first} {time.monotonic() - started:.1f}s")
        check_memory(http, base)
        for order_id in ids:
            http.post(f"{base}/api/orders/{order_id}/cancel", headers=auth)
        last = [next_status(lines) for lines in streams]
        report(last == ["CANCELLED"] * 3, "the streams push the cancellation", str(last))
        report([next_status(lines) for lines in streams] == [None] * 3, "the streams end after the final status")


def check_memory(http: httpx2.Client, base: str) -> None:
    body = http.get(f"{base}/health").json()
    used, peak = body.get("memory_mb"), body.get("peak_memory_mb")
    print(f"INFO  memory with 3 order streams open: {used} MB (peak {peak} MB)")
    if used is not None:  # not reported on every operating system
        report(used < MEMORY_ALARM_MB, f"memory under {MEMORY_ALARM_MB} MB with 3 streams open", f"{used} MB")


def check_web(http: httpx2.Client, base: str) -> None:
    try:
        auth = check_account(http, base)
        if auth:
            check_chat(http, base, auth)
        check_order_streams(http, base)
    except Exception as e:  # a failed check, not a crash
        report(False, "web checks", repr(e))


def main() -> int:
    if len(sys.argv) != 2:
        print(__doc__)
        return 2
    sys.stdout.reconfigure(errors="replace")  # type: ignore[union-attr]  # a Windows console cannot print "₹"
    base = sys.argv[1].rstrip("/")
    with httpx2.Client(timeout=90.0) as http:  # generous: a free Render service can take ~50s to wake
        check_health(http, base)
        check_cors(http, base)
        token = get_token(http, base)
        check_mcp_no_token(http, base)
        if token:
            check_legacy_initialize(http, base, token)
            asyncio.run(check_mcp(base, token))
        check_web(http, base)
    print(f"\n{'ALL PASSED' if _failed == 0 else f'{_failed} CHECK(S) FAILED'}")
    return 1 if _failed else 0


if __name__ == "__main__":
    sys.exit(main())
