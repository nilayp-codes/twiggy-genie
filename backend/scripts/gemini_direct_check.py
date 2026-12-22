"""One real check of the direct Gemini route (D-22): a full order, then a Hinglish turn. At most 20 LLM calls.

    uv run python scripts/gemini_direct_check.py [--model gemini/gemini-3.5-flash-lite] [--max-calls 20]

Needs the server running locally and GEMINI_API_KEY in backend/.env. The key is never printed: every
string that reaches the screen goes through `redact`. Fallback is off, so a Gemini failure shows as one.
What it looks at: tool schemas accepted, reasoning_effort=minimal accepted, thought signatures kept
between turns (a missing one is a 400 on Gemini 3), the 12/min throttle, and that these calls add $0
to the OpenRouter ledger.
"""

import argparse
import asyncio
import sys
import time
from typing import Any

import litellm

from app.agent.cli import get_eval_token
from app.agent.llm import LLMClient
from app.agent.loop import Genie
from app.agent.mcp_client import McpToolClient
from app.agent.state import ConversationState
from app.config import get_settings

TURNS = [
    "order the best rated vegetarian dish under Rs 300",  # search -> cart -> preview
    "yes",  # consent: placed
    "mujhe kuch teekha khana dikhao, 250 rupaye se kam",  # Hinglish, a new search
]


class CallCap(Exception):
    """Raised before call number max_calls + 1 is sent."""


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="gemini/gemini-3.5-flash-lite")
    ap.add_argument("--max-calls", type=int, default=20)
    ap.add_argument("--base-url", default="http://127.0.0.1:8000")
    args = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
    asyncio.run(run(args))


async def run(args: argparse.Namespace) -> None:
    settings = get_settings().model_copy(update={"llm_fallback_enabled": False})
    key = settings.gemini_api_key.get_secret_value()
    if not key:
        print("GEMINI_API_KEY is empty: nothing to test.")
        return

    def redact(text: object) -> str:
        return str(text).replace(key, "<key>")

    log: list[dict[str, Any]] = []
    sent_at: list[float] = []

    async def counted(**kwargs: Any) -> Any:
        if len(log) >= args.max_calls:
            raise CallCap(f"stopped before call {len(log) + 1}")
        sent_at.append(time.monotonic())
        entry: dict[str, Any] = {"n": len(log) + 1, "reasoning_effort": kwargs.get("reasoning_effort"), "tools": len(kwargs.get("tools") or [])}
        entry["history_tool_calls_keys"] = sorted({k for m in kwargs["messages"] if m.get("tool_calls") for tc in m["tool_calls"] for k in tc})
        entry["history_provider_fields"] = any("provider_specific_fields" in str(m) for m in kwargs["messages"] if m.get("tool_calls"))
        log.append(entry)
        try:
            return await litellm.acompletion(**kwargs)
        except Exception as exc:
            entry["error"] = f"{type(exc).__name__}: {redact(exc)[:400]}"
            raise

    llm = LLMClient(settings, completion=counted)
    before = llm.ledger.total()
    token = await get_eval_token(args.base_url, "veg", ["peanut"], "Bengaluru", 500)
    state = ConversationState()
    async with McpToolClient(token, f"{args.base_url}/mcp") as tools:
        genie = Genie(llm, tools, model=args.model, max_rounds=settings.agent_max_rounds)
        for text in TURNS:
            print(f"\nyou> {text}")
            try:
                result = await genie.run_turn(state, text)
            except Exception as exc:  # report, do not hide
                print(f"TURN FAILED {type(exc).__name__}: {redact(exc)[:300]}")
                break
            state = result.state
            print(f"genie> {redact(result.text)}")
            tools_used = [t.name for t in result.tool_calls]
            print(f"  ended_by={result.ended_by} llm_calls={len(result.llm_calls)} tools={tools_used} placed={result.placed_order_id}")
            print(f"  models={sorted({c.model for c in result.llm_calls})} fell_back={any(c.fell_back for c in result.llm_calls)} cost=${sum(c.cost_usd for c in result.llm_calls):.5f}")
    gaps = [round(b - a, 2) for a, b in zip(sent_at, sent_at[1:])]
    print(f"\nprovider requests sent: {len(log)} (cap {args.max_calls}); gaps between requests (s): {gaps}")
    print(f"errors: {[e['error'] for e in log if 'error' in e] or 'none'}")
    print(f"reasoning_effort sent: {sorted({str(e['reasoning_effort']) for e in log})}; tools per request: {sorted({e['tools'] for e in log})}")
    print(f"assistant tool_call keys in history: {sorted({k for e in log for k in e['history_tool_calls_keys']})}; provider_specific_fields kept: {any(e['history_provider_fields'] for e in log)}")
    print(f"OpenRouter ledger total: before ${before:.4f}, after ${llm.ledger.total():.4f}")


if __name__ == "__main__":
    main()
