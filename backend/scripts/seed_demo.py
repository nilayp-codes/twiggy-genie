"""Create the two demo logins and their past orders, using only the public API and /mcp.

Usage: uv run python scripts/seed_demo.py <BASE_URL> <PASSWORD>

Safe to run again: it restores each profile, counts the orders already there and places only the
missing ones. No model is called.
"""

import asyncio
import json
import sys
from collections import Counter
from dataclasses import dataclass
from typing import Any

import httpx2
from mcp import Client
from mcp.client.streamable_http import streamable_http_client

# restaurant id, then (dish id, quantity) pairs: the same idea of "the same order" the app uses
Combo = tuple[str, tuple[tuple[str, int], ...]]


@dataclass(frozen=True)
class Account:
    email: str
    profile: dict[str, Any]
    orders: list[Combo]  # in the order they are placed
    usual: Combo | None  # what "my usual" must come out as


# Mysore Masala Dosa and Idli Sambar, then a Medu Vada, all from R001 in Bengaluru.
DOSA_AND_IDLI: Combo = ("R001", (("D0001", 1), ("D0005", 1)))
VADA: Combo = ("R001", (("D0006", 1),))
# Hyderabadi Chicken Biryani from R076.
BIRYANI: Combo = ("R076", (("D1877", 1),))

ACCOUNTS = [
    Account(
        email="veg@demo.twiggygenie.example",
        profile={"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 800},
        # The odd one is last, so "my usual" and "same as last time" give different answers.
        orders=[DOSA_AND_IDLI, DOSA_AND_IDLI, VADA],
        usual=DOSA_AND_IDLI,
    ),
    Account(
        email="peanut@demo.twiggygenie.example",
        profile={"diet": "nonveg", "allergens": ["peanut"], "city": "Hyderabad", "budget": 600},
        orders=[BIRYANI],
        usual=None,
    ),
]


def sign_in(http: httpx2.Client, base: str, account: Account, password: str) -> dict[str, str]:
    """Sign up, or log in if the account exists. Then put the profile back as it should be."""
    login = {"email": account.email, "password": password}
    r = http.post(f"{base}/api/auth/signup", json={**login, **account.profile})
    if r.status_code != 201:
        r = http.post(f"{base}/api/auth/login", json=login)
    if r.status_code != 200 and r.status_code != 201:
        raise SystemExit(f"{account.email}: could not sign up or log in ({r.status_code})")
    auth = {"Authorization": f"Bearer {r.json()['token']}"}
    http.put(f"{base}/api/profile", headers=auth, json=account.profile).raise_for_status()
    return auth


def combo_of(order: dict[str, Any]) -> Combo:
    return order["restaurant_id"], tuple(sorted((i["dish_id"], i["qty"]) for i in order["items"]))


def missing_orders(http: httpx2.Client, base: str, auth: dict[str, str], account: Account) -> list[Combo]:
    r = http.get(f"{base}/api/orders", headers=auth)
    r.raise_for_status()
    have = Counter(combo_of(o) for o in r.json() if o["status"] != "CANCELLED")
    missing: list[Combo] = []
    for combo in account.orders:
        if have[combo] > 0:
            have[combo] -= 1
        else:
            missing.append(combo)
    return missing


async def call(c: Client, tool: str, **args: Any) -> dict[str, Any]:
    result = await c.call_tool(tool, args)
    if result.is_error:
        text = next((str(getattr(b, "text", "")) for b in result.content if b.type == "text"), "{}")
        raise SystemExit(f"{tool} failed: {json.loads(text).get('code', text)}")
    return result.structured_content or {}


async def place(c: Client, combo: Combo) -> None:
    """One order over MCP: empty the cart, add, preview, place with the confirmation id."""
    for item in (await call(c, "view_cart"))["items"]:  # a visitor may have left food there
        await call(c, "update_cart_item", dish_id=item["dish_id"], qty=0)
    for dish_id, qty in combo[1]:
        await call(c, "add_to_cart", dish_id=dish_id, qty=qty)
    preview = await call(c, "preview_order")
    order = await call(c, "place_order", confirmation_id=preview["confirmation_id"])
    names = ", ".join(i["name"] for i in order["items"])
    print(f"  placed: {names} from {order['restaurant_name']}, Rs {order['total']}")


async def check_usual(c: Client, account: Account) -> None:
    if account.usual is None:
        return
    usual = (await call(c, "get_usual_orders"))["orders"][0]
    names = ", ".join(i["name"] for i in usual["items"])
    print(f"  usual: {names} from {usual['restaurant_name']}, ordered {usual['times_ordered']} times")
    if combo_of(usual) != account.usual or usual["times_ordered"] < 2 or usual["blocked"]:
        raise SystemExit(f"{account.email}: get_usual_orders does not give the expected order")


async def seed(base: str, auth: dict[str, str], account: Account, missing: list[Combo]) -> None:
    async with httpx2.AsyncClient(headers=auth, timeout=httpx2.Timeout(90.0, read=300.0)) as http:
        async with Client(streamable_http_client(f"{base}/mcp", http_client=http)) as c:
            for combo in missing:
                await place(c, combo)
            await check_usual(c, account)


def main() -> int:
    if len(sys.argv) != 3:
        print(__doc__)
        return 2
    base, password = sys.argv[1].rstrip("/"), sys.argv[2]
    with httpx2.Client(timeout=90.0) as http:  # a free Render service can take a minute to wake
        for account in ACCOUNTS:
            print(account.email)
            auth = sign_in(http, base, account, password)
            missing = missing_orders(http, base, auth, account)
            print(f"  {len(missing)} order(s) to place")
            asyncio.run(seed(base, auth, account, missing))
    print("done")
    return 0


if __name__ == "__main__":
    sys.exit(main())
