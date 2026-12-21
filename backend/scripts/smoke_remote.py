"""Smoke test for a running server (local or deployed).

Usage: uv run python scripts/smoke_remote.py <BASE_URL>
Prints PASS/FAIL per check and exits 1 if any check fails.
"""

import asyncio
import sys
import time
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


async def check_sdk_client(base: str, token: str) -> None:
    try:
        async with httpx2.AsyncClient(
            headers={"Authorization": f"Bearer {token}"}, timeout=httpx2.Timeout(30.0, read=300.0)
        ) as h:
            async with Client(streamable_http_client(f"{base}/mcp", http_client=h)) as c:
                names = [t.name for t in (await c.list_tools()).tools]
                report("whoami" in names, "SDK client list_tools contains whoami", str(names))
                data = (await c.call_tool("whoami", {})).structured_content or {}
                ok = (data.get("diet"), data.get("allergens"), data.get("city")) == ("veg", ["peanut"], "Bengaluru")
                report(ok, "whoami -> veg, ['peanut'], Bengaluru", str(data))
    except Exception as e:  # any transport/protocol error is a failed check, not a crash
        report(False, "SDK client list_tools + whoami", repr(e))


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
            asyncio.run(check_sdk_client(base, token))
    print(f"\n{'ALL PASSED' if _failed == 0 else f'{_failed} CHECK(S) FAILED'}")
    return 1 if _failed else 0


if __name__ == "__main__":
    sys.exit(main())
