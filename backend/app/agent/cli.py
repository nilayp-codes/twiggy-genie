"""Chat with Genie in the terminal.

    uv run python -m app.agent.cli --diet veg --allergens peanut --city Bengaluru
    uv run python -m app.agent.cli --diet veg --city Pune --say "something spicy" --say "yes" --no-fallback

The server must be running (default http://127.0.0.1:8000). The CLI asks it for a fresh eval user,
then talks to /mcp as that user, exactly like the web chat will. It prints each tool call with its
timing, and the LLM calls, tokens and cost of every turn. It never prints the token.
"""

import argparse
import asyncio
import sys
from typing import Any

import httpx2

from app.agent.budget import estimate_usd
from app.agent.events import AgentEvent, PreviewShown, ToolEnd, ToolStart
from app.agent.llm import LLMClient
from app.agent.loop import Genie, TurnResult
from app.agent.mcp_client import McpToolClient
from app.agent.prompts import PROMPT_VERSION
from app.agent.state import ConversationState
from app.config import Settings, get_settings


class TurnPrinter:
    """An `emit` callback that prints the tool trace as it happens."""

    def __init__(self, write: Any = print) -> None:
        self.write = write
        self._args: dict[str, Any] = {}

    async def __call__(self, event: AgentEvent) -> None:
        if isinstance(event, ToolStart):
            self._args = event.args
        elif isinstance(event, ToolEnd):
            shown = ", ".join(f"{k}={v!r}" for k, v in self._args.items())
            self.write(f"    [tool] {event.name}({shown}) -> {'ok' if event.ok else 'ERROR'}: {event.summary}  ({event.ms} ms)")
        elif isinstance(event, PreviewShown) and event.notes:
            self.write(f"    [limit check] {'; '.join(event.notes)}")


def format_turn_stats(result: TurnResult, ledger_total: float) -> list[str]:
    lines = []
    for i, c in enumerate(result.llm_calls, 1):
        fb = " FALLBACK" if c.fell_back else ""
        lines.append(f"    [llm {i}] {c.model}{fb}  in={c.prompt_tokens} out={c.completion_tokens}  ${c.cost_usd:.5f}  {c.latency_ms} ms")
    total = sum(c.cost_usd for c in result.llm_calls)
    lines.append(
        f"    [turn] ended_by={result.ended_by} llm_calls={len(result.llm_calls)} tools={len(result.tool_calls)} "
        f"cost=${total:.5f} (ledger total ${ledger_total:.4f})"
    )
    return lines


async def get_eval_token(base_url: str, diet: str, allergens: list[str], city: str, budget: int | None) -> str:
    body: dict[str, Any] = {"diet": diet, "allergens": allergens, "city": city}
    if budget is not None:
        body["budget"] = budget
    async with httpx2.AsyncClient(timeout=60) as http:
        r = await http.post(f"{base_url.rstrip('/')}/api/eval/token", json=body)
    r.raise_for_status()
    token: str = r.json()["token"]
    return token


async def chat(args: argparse.Namespace, settings: Settings) -> None:
    token = await get_eval_token(args.base_url, args.diet, args.allergens, args.city, args.budget)
    llm = LLMClient(settings)
    print(f"Genie CLI  prompt={PROMPT_VERSION}  model={args.model or settings.llm_primary}  fallback={'on' if settings.llm_fallback_enabled else 'OFF'}")
    batch = bool(args.say)  # --say given: run those turns and exit instead of prompting
    scripted: list[str] = list(args.say or [])
    if scripted:
        est = estimate_usd(args.model or settings.llm_primary, len(scripted))
        print(f"Estimate for this run: about ${est:.3f} (rough). Spent so far: ${llm.ledger.total():.4f} of the $1.80 stop limit.")
    state = ConversationState()
    async with McpToolClient(token, f"{args.base_url.rstrip('/')}/mcp") as tools:
        genie = Genie(llm, tools, model=args.model, max_rounds=settings.agent_max_rounds)
        printer = TurnPrinter()
        while True:
            if scripted:
                text: str | None = scripted.pop(0)
            elif batch:
                break
            else:
                text = await _ask()
            if text is None:
                break
            print(f"\nyou> {text}")
            result = await genie.run_turn(state, text, printer)
            state = result.state
            print(f"\ngenie> {result.text}\n")
            for line in format_turn_stats(result, llm.ledger.total()):
                print(line)


async def _ask() -> str | None:
    try:
        text = await asyncio.to_thread(input, "\nyou> ")
    except EOFError:
        return None
    return None if text.strip().lower() in ("quit", "exit", "") else text


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Chat with Genie")
    p.add_argument("--diet", default="veg", choices=["veg", "jain", "eggetarian", "nonveg"])
    p.add_argument("--allergens", default="", help="comma separated, e.g. peanut,dairy")
    p.add_argument("--city", default="Bengaluru")
    p.add_argument("--budget", type=int, default=None)
    p.add_argument("--base-url", default="http://127.0.0.1:8000")
    p.add_argument("--model", default=None, help="override LLM_PRIMARY for this run")
    p.add_argument("--no-fallback", action="store_true", help="never fall back (what evals use)")
    p.add_argument("--say", action="append", help="a scripted user message (repeat for several turns)")
    args = p.parse_args(argv)
    args.allergens = [a.strip() for a in args.allergens.split(",") if a.strip()]
    return args


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
    args = parse_args()
    settings = get_settings()
    if args.no_fallback:
        settings = settings.model_copy(update={"llm_fallback_enabled": False})
    asyncio.run(chat(args, settings))


if __name__ == "__main__":
    main()
