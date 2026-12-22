"""Spike: run one scripted multi-turn tool conversation on a model and print what happened.

Usage (server must be running locally):
    uv run python scripts/llm_spike.py <variant> [<model>...]
Variants:
    plain    full conversation on the first model
    strip    same, but every assistant turn is stripped to {role, content, tool_calls[id,type,function]}
             before it goes back into the history (tests whether extra fields must be preserved)
    handoff  turn 1 on the first model, turns 2-3 on the second (a fallback in the middle of a chat)
Paid calls go through LLMClient, so they are written to the spend ledger. No keys are printed.
"""

import asyncio
import json
import sys
from typing import Any

import httpx2
from mcp import Client
from mcp.client.streamable_http import streamable_http_client

from app.agent.llm import LLMClient, LLMResult
from app.config import Settings, get_settings

BASE = "http://127.0.0.1:8000"
HIDDEN = {"place_order", "cancel_order"}  # the real agent never offers these (Step 3)
SYSTEM = (
    "You are Genie, a food-ordering assistant. Use the tools to search, add to cart and show the cart. "
    "Refer to dishes by id. Keep replies short. Never state a price or ETA that did not come from a tool."
)
USER_TURNS = [
    "I want something spicy and filling under Rs 250, delivered within 35 minutes.",
    "Put the first dish you suggested in my cart, two of them.",
    "Actually make it three, and tell me the cart total.",
]
MAX_ROUNDS = 6


def to_openai_tool(tool: Any) -> dict[str, Any]:
    return {"type": "function", "function": {"name": tool.name, "description": tool.description or "", "parameters": tool.input_schema}}


def strip(msg: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {"role": "assistant", "content": msg.get("content") or ""}
    if msg.get("tool_calls"):
        out["tool_calls"] = [
            {"id": tc["id"], "type": "function", "function": {"name": tc["function"]["name"], "arguments": tc["function"]["arguments"]}}
            for tc in msg["tool_calls"]
        ]
    return out


async def run_turn(
    llm: LLMClient, c: Client, tools: list[dict[str, Any]], history: list[dict[str, Any]], model: str, strip_history: bool
) -> list[LLMResult]:
    results: list[LLMResult] = []
    for _ in range(MAX_ROUNDS):
        r = await llm.chat(history, tools, model=model)
        results.append(r)
        history.append(strip(r.assistant_message) if strip_history else r.assistant_message)
        if not r.tool_calls:
            return results
        for tc in r.tool_calls:
            res = await c.call_tool(tc.name, tc.arguments)
            text = next((b.text for b in res.content if getattr(b, "type", "") == "text"), "{}")
            history.append({"role": "tool", "tool_call_id": tc.id, "content": text})
            print(f"      tool {tc.name}({json.dumps(tc.arguments)}) -> {'ERROR ' if res.is_error else ''}{text[:110]!r}")
    return results


async def main(variant: str, models: list[str]) -> None:
    settings = Settings(**{**get_settings().model_dump(), "llm_fallback_enabled": False})
    llm = LLMClient(settings)
    with httpx2.Client(timeout=30) as http:
        token = http.post(f"{BASE}/api/eval/token", json={"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 500}).json()["token"]
    headers = {"Authorization": f"Bearer {token}"}
    async with httpx2.AsyncClient(headers=headers, timeout=httpx2.Timeout(30.0, read=300.0)) as h:
        async with Client(streamable_http_client(f"{BASE}/mcp", http_client=h)) as c:
            tools = [to_openai_tool(t) for t in (await c.list_tools()).tools if t.name not in HIDDEN]
            print(f"variant={variant} models={models} tools={len(tools)} schema_chars={len(json.dumps(tools))}")
            history: list[dict[str, Any]] = [{"role": "system", "content": SYSTEM}]
            total_cost = 0.0
            for i, user in enumerate(USER_TURNS):
                model = models[1] if (variant == "handoff" and i > 0) else models[0]
                print(f"\n  TURN {i + 1} on {model}\n    user: {user}")
                history.append({"role": "user", "content": user})
                rs = await run_turn(llm, c, tools, history, model, variant == "strip")
                cost = sum(r.cost_usd for r in rs)
                total_cost += cost
                print(f"    assistant: {rs[-1].text!r}")
                print(f"    llm_calls={len(rs)} in={sum(r.prompt_tokens for r in rs)} out={sum(r.completion_tokens for r in rs)} "
                      f"cost=${cost:.5f} latency={sum(r.latency_ms for r in rs)}ms known_cost={all(r.cost_known for r in rs)}")
            print(f"\n  TOTAL cost=${total_cost:.5f}  ledger_total=${llm.ledger.total():.4f}")
            print("  last assistant message keys:", sorted(rs[-1].assistant_message.keys()))


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1], sys.argv[2:]))
