"""LLM layer: one `LLMClient.chat()` over LiteLLM with retries, a Gemini throttle and a fallback.

Everything that touches the network or the clock is injected (completion, sleep, clock), so the unit
tests drive every branch with fakes and never call a real model.

Flow of one `chat()` call:
  primary model -> on 429/5xx wait 2, 4, 8 s and retry -> still failing -> fallback model.
Direct Gemini (`gemini/...`) differs: calls are throttled to 12 per minute PER MODEL, a per-minute 429
waits for the delay Google asks for, and a daily-quota 429 skips straight to the fallback.

When there is a fallback that is ready now, the primary is never waited for more than 5 s, and a call
that timed out is not repeated on the primary. A used-up
daily quota is remembered for a while, so it is not tried again on every message. An OpenRouter model
without a key is never called.

One LLMClient serves the whole process (all users), so nothing about a single call is kept on it.
"""

import asyncio
import json
import logging
import re
import time
from collections import deque
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

import litellm
from litellm import exceptions as llm_errors
from pydantic import BaseModel, Field

from app.agent.budget import BudgetExceeded, SpendLedger
from app.config import Settings, get_settings

logger = logging.getLogger(__name__)

BACKOFF_S = (2.0, 4.0, 8.0)  # waits between retries on 429 / 5xx
MINUTE_WAITS = 2  # how many per-minute 429s direct Gemini may wait out before falling back
MAX_MINUTE_WAIT_S = 30.0
DEFAULT_MINUTE_WAIT_S = 20.0
MAX_PRIMARY_WAIT_S = 5.0  # longer than this and a ready fallback answers instead

CompletionFn = Callable[..., Awaitable[Any]]
SleepFn = Callable[[float], Awaitable[None]]
ClockFn = Callable[[], float]


class ToolCall(BaseModel):
    id: str
    name: str
    arguments: dict[str, Any] = Field(default_factory=dict)
    arguments_error: str | None = None  # set when the model sent arguments that are not a JSON object


class LLMResult(BaseModel):
    text: str
    tool_calls: list[ToolCall]
    assistant_message: dict[str, Any]  # append this to the history exactly as returned
    model: str  # the model that really answered (differs from the primary after a fallback)
    fell_back: bool = False
    fallback_reason: str | None = None
    prompt_tokens: int
    completion_tokens: int
    cost_usd: float
    cost_known: bool = True
    latency_ms: int
    attempts: int  # provider requests made for this answer, retries included, across both models


@dataclass
class _Tally:
    """Counts the provider requests of ONE chat() call (the client itself is shared)."""

    attempts: int = 0


class LLMUnavailable(Exception):
    """The model could not answer (rate limit, outage, daily quota). The caller may fall back."""


class LLMRequestError(Exception):
    """The provider rejected the request itself (bad request, context too long). Falling back would fail too."""


class Kind(StrEnum):
    MINUTE_LIMIT = "minute_limit"
    DAILY_QUOTA = "daily_quota"
    TRANSIENT = "transient"  # 5xx, timeout, connection trouble
    REJECTED = "rejected"  # 400-style: the request is wrong
    OTHER = "other"  # auth failure, unknown model: the fallback may still work


def is_direct_gemini(model: str) -> bool:
    return model.startswith("gemini/")


def classify(exc: Exception) -> Kind | None:
    """Sort a LiteLLM exception into a retry policy. None means "not an LLM error: a bug, re-raise"."""
    if isinstance(exc, llm_errors.RateLimitError):
        text = str(exc).lower()
        daily = "perday" in text or "per day" in text or "daily" in text
        return Kind.DAILY_QUOTA if daily else Kind.MINUTE_LIMIT
    if isinstance(exc, llm_errors.BadRequestError):  # includes context-window and content-policy errors
        return Kind.REJECTED
    if isinstance(
        exc,
        (llm_errors.Timeout, llm_errors.APIConnectionError, llm_errors.InternalServerError, llm_errors.ServiceUnavailableError),
    ):
        return Kind.TRANSIENT
    if isinstance(exc, llm_errors.APIError):
        status = getattr(exc, "status_code", 0) or 0
        return Kind.TRANSIENT if status >= 500 else Kind.OTHER
    if isinstance(exc, (llm_errors.AuthenticationError, llm_errors.NotFoundError, llm_errors.PermissionDeniedError)):
        return Kind.OTHER
    return None


def retry_delay_s(exc: Exception) -> float:
    """The wait Google asks for ("retry in 23.5s" or retryDelay "23s"), capped. Default if absent."""
    match = re.search(r"retry(?:Delay)?\D{0,12}?(\d+(?:\.\d+)?)\s*s", str(exc), flags=re.IGNORECASE)
    wait = float(match.group(1)) if match else DEFAULT_MINUTE_WAIT_S
    return min(wait + 1.0, MAX_MINUTE_WAIT_S)


class Throttle:
    """At most `max_calls` in any rolling `window_s` seconds (used for the Gemini free tier)."""

    def __init__(self, max_calls: int, clock: ClockFn, sleep: SleepFn, window_s: float = 60.0) -> None:
        self.max_calls = max_calls
        self.window_s = window_s
        self._clock = clock
        self._sleep = sleep
        self._starts: deque[float] = deque()

    def delay(self) -> float:
        """Seconds until one more call would fit (0 = now). Does not count a call."""
        now = self._clock()
        while self._starts and now - self._starts[0] >= self.window_s:
            self._starts.popleft()
        if len(self._starts) < self.max_calls:
            return 0.0
        return self.window_s - (now - self._starts[0])

    async def wait(self) -> None:
        """Return when one more call fits in the window, and count it."""
        while (wait := self.delay()) > 0:
            await self._sleep(wait)
        self._starts.append(self._clock())


class LLMClient:
    def __init__(
        self,
        settings: Settings | None = None,
        *,
        completion: CompletionFn | None = None,
        sleep: SleepFn = asyncio.sleep,
        clock: ClockFn = time.monotonic,
        ledger: SpendLedger | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self._completion: CompletionFn = completion or litellm.acompletion
        self._sleep = sleep
        self._clock = clock
        s = self.settings
        self.ledger = ledger or SpendLedger(s.llm_ledger_path, s.llm_budget_stop_usd)
        self._throttles: dict[str, Throttle] = {}  # one per direct-Gemini model: quotas are per model
        self._quota_used_until: dict[str, float] = {}

    async def chat(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        *,
        model: str | None = None,
    ) -> LLMResult:
        """Ask the primary model; fall back (if enabled) when it is unavailable. `model` overrides the primary."""
        s = self.settings
        primary = model or s.llm_primary
        usable = s.llm_fallback_enabled and s.llm_fallback != primary and self._blocked(s.llm_fallback) is None
        fallback = s.llm_fallback if usable else None
        tally = _Tally()
        why = self._blocked(primary)
        if why is None:
            try:
                return await self._with_retries(primary, messages, tools, tally, fallback)
            except LLMUnavailable as exc:
                if fallback is None:
                    raise
                why = str(exc)
        elif fallback is None:
            raise LLMUnavailable(f"{primary}: {why}")
        logger.warning("falling back from %s to %s: %s", primary, fallback, why)
        result = await self._with_retries(str(fallback), messages, tools, tally, None)
        return result.model_copy(update={"fell_back": True, "fallback_reason": why})

    def _blocked(self, model: str) -> str | None:
        """Why this model must not be called at all right now, or None."""
        if model.startswith("openrouter/") and self._key_for(model).strip().lower() in ("", "unset"):
            return "no OpenRouter key"
        if self._clock() < self._quota_used_until.get(model, 0.0):
            return "daily quota used up"
        return None

    def _throttle(self, model: str) -> Throttle:
        if model not in self._throttles:
            self._throttles[model] = Throttle(self.settings.gemini_requests_per_min, self._clock, self._sleep)
        return self._throttles[model]

    def _queue_s(self, model: str) -> float:
        return self._throttle(model).delay() if is_direct_gemini(model) else 0.0

    def _ready(self, fallback: str | None) -> bool:
        """There is a fallback, and it would not keep us waiting."""
        return fallback is not None and self._queue_s(fallback) <= MAX_PRIMARY_WAIT_S

    def _rather_fall_back(self, wait: float, fallback: str | None) -> bool:
        """True if waiting `wait` seconds is too long AND the fallback can answer instead."""
        return wait > MAX_PRIMARY_WAIT_S and self._ready(fallback)

    async def _with_retries(
        self,
        model: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None,
        tally: _Tally,
        fallback: str | None,
    ) -> LLMResult:
        delays = list(BACKOFF_S)
        minute_waits = MINUTE_WAITS
        while True:
            if self._rather_fall_back(self._queue_s(model), fallback):
                raise LLMUnavailable(f"{model}: busy (request throttle)")
            try:
                return await self._once(model, messages, tools, tally)
            except BudgetExceeded:
                raise
            except Exception as exc:
                kind = classify(exc)
                if kind is None:
                    raise
                logger.warning("LLM call to %s failed (%s): %s", model, kind.value, type(exc).__name__)
                if kind is Kind.DAILY_QUOTA:
                    self._quota_used_until[model] = self._clock() + self.settings.llm_daily_quota_cooldown_s
                # A timeout has already cost the whole time limit: do not spend it again on the same model.
                if isinstance(exc, llm_errors.Timeout) and self._ready(fallback):
                    raise LLMUnavailable(f"{model}: timed out") from exc
                wait = self._plan_wait(model, kind, exc, delays, minute_waits)
                if wait is None:
                    if kind is Kind.REJECTED:
                        raise LLMRequestError(f"{model} rejected the request: {type(exc).__name__}") from exc
                    raise LLMUnavailable(f"{model}: {kind.value} ({type(exc).__name__})") from exc
                if self._rather_fall_back(wait, fallback):
                    raise LLMUnavailable(f"{model}: {kind.value}, would wait {wait:.0f} s") from exc
                if is_direct_gemini(model) and kind is Kind.MINUTE_LIMIT:
                    minute_waits -= 1
                else:
                    delays.pop(0)
                await self._sleep(wait)

    @staticmethod
    def _plan_wait(model: str, kind: Kind, exc: Exception, delays: list[float], minute_waits: int) -> float | None:
        """Seconds to wait before retrying, or None when the retries for this model are used up."""
        if kind is Kind.MINUTE_LIMIT and is_direct_gemini(model):
            return retry_delay_s(exc) if minute_waits > 0 else None
        if kind in (Kind.MINUTE_LIMIT, Kind.TRANSIENT) and delays:
            return delays[0]
        return None  # rejected, daily quota, auth/unknown model, or out of retries

    def _key_for(self, model: str) -> str:
        s = self.settings
        key = s.gemini_api_key if is_direct_gemini(model) else s.openrouter_api_key
        return key.get_secret_value()

    async def _once(
        self, model: str, messages: list[dict[str, Any]], tools: list[dict[str, Any]] | None, tally: _Tally
    ) -> LLMResult:
        if model.startswith("openrouter/"):
            self.ledger.check()  # paid route: stop here if the budget is used up
        if is_direct_gemini(model):
            await self._throttle(model).wait()
        tally.attempts += 1
        started = self._clock()
        response = await self._completion(
            model=model,
            messages=messages,
            tools=tools or None,
            api_key=self._key_for(model) or None,
            timeout=self.settings.llm_timeout_s,
            num_retries=0,  # we do the retrying, so every wait is visible and testable
            max_retries=0,
            # "none" is refused by Flash-Lite on OpenRouter ("reasoning is mandatory"), so we send the
            # lowest level every model accepts. Probe result: 0 reasoning tokens on both models.
            reasoning_effort=self.settings.llm_reasoning_effort,
        )
        latency_ms = round((self._clock() - started) * 1000)
        return self._parse(model, response, latency_ms, tally.attempts)

    def _parse(self, model: str, response: Any, latency_ms: int, attempts: int) -> LLMResult:
        message = response.choices[0].message
        usage = response.usage
        cost, known = self._cost(model, response)
        result = LLMResult(
            text=message.content or "",
            tool_calls=[_parse_tool_call(tc) for tc in (message.tool_calls or [])],
            assistant_message=_history_message(message),
            model=model,
            prompt_tokens=int(usage.prompt_tokens or 0),
            completion_tokens=int(usage.completion_tokens or 0),
            cost_usd=cost,
            cost_known=known,
            latency_ms=latency_ms,
            attempts=attempts,
        )
        self.ledger.record(model, result.prompt_tokens, result.completion_tokens, cost, latency_ms)
        logger.info(
            "llm call model=%s in=%d out=%d cost=$%.5f %dms",
            model, result.prompt_tokens, result.completion_tokens, cost, latency_ms,
        )
        return result

    @staticmethod
    def _cost(model: str, response: Any) -> tuple[float, bool]:
        """(dollars, known). The Gemini free tier is billed at 0. Else the provider's own figure."""
        if is_direct_gemini(model):
            return 0.0, True
        hidden = getattr(response, "_hidden_params", None) or {}
        cost = hidden.get("response_cost")
        if cost is None:
            try:
                cost = litellm.completion_cost(completion_response=response, model=model)
            except Exception:  # unknown model in LiteLLM's price map
                return 0.0, False
        return float(cost), True


def _parse_tool_call(tc: Any) -> ToolCall:
    raw = tc.function.arguments or "{}"
    try:
        args = json.loads(raw)
    except json.JSONDecodeError:
        return ToolCall(id=tc.id, name=tc.function.name, arguments_error="arguments were not valid JSON")
    if not isinstance(args, dict):
        return ToolCall(id=tc.id, name=tc.function.name, arguments_error="arguments were not a JSON object")
    return ToolCall(id=tc.id, name=tc.function.name, arguments=args)


def _history_message(message: Any) -> dict[str, Any]:
    """The assistant turn as a plain dict, ready to put back in the history."""
    data: dict[str, Any] = message.model_dump(exclude_none=True)
    data["role"] = "assistant"
    return data
