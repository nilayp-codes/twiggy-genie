"""Spend ledger: one JSON line per LLM call, and a hard stop before the OpenRouter budget is gone.

The ledger is a plain append-only file (gitignored), so the running total survives restarts and
separate runs (a CLI session, then an eval batch). It is a cost guard for development and evals, not
business state: if the file is missing the total simply starts again from zero.
"""

import json
import time
from pathlib import Path


class BudgetExceeded(Exception):
    """Raised before a paid call when the ledger total has reached the stop limit."""


class SpendLedger:
    def __init__(self, path: str | Path, stop_usd: float) -> None:
        self.path = Path(path)
        self.stop_usd = stop_usd

    def total(self) -> float:
        """Sum of cost_usd over every line. A damaged line is skipped, never fatal."""
        if not self.path.exists():
            return 0.0
        total = 0.0
        for line in self.path.read_text(encoding="utf-8").splitlines():
            try:
                total += float(json.loads(line).get("cost_usd", 0.0))
            except (ValueError, TypeError, AttributeError):
                continue
        return total

    def check(self) -> None:
        """Call before every paid request."""
        spent = self.total()
        if spent >= self.stop_usd:
            raise BudgetExceeded(
                f"LLM budget guard: ${spent:.2f} already spent (stop limit ${self.stop_usd:.2f}, "
                f"project budget $2.00). No more paid calls. Raise LLM_BUDGET_STOP_USD or delete "
                f"{self.path.name} only if you have checked the real balance on OpenRouter."
            )

    def record(self, model: str, prompt_tokens: int, completion_tokens: int, cost_usd: float, latency_ms: int) -> None:
        line = {
            "ts": round(time.time()),
            "model": model,
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "cost_usd": cost_usd,
            "latency_ms": latency_ms,
        }
        with self.path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(line) + "\n")


# Rough dollars per user turn, measured in the D-22 spike (about 3 LLM calls of ~4k tokens each).
_PER_TURN_USD = {"gemini-3.5-flash-lite": 0.0017, "claude-haiku-5.5": 0.0008, "gemini-helium": 0.0085}  # helium: 5x Flash-Lite input price
_DEFAULT_PER_TURN_USD = 0.002


def estimate_usd(model: str, turns: int) -> float:
    """A rough cost for `turns` user turns, to print before any batch run. Direct Gemini is free tier."""
    if model.startswith("gemini/"):
        return 0.0
    per_turn = next((v for k, v in _PER_TURN_USD.items() if k in model), _DEFAULT_PER_TURN_USD)
    return per_turn * turns
