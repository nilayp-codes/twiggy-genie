"""LLM layer with fakes: retries, fallback, Gemini throttle and quota handling, budget stop. No network."""

import asyncio
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import litellm
import pytest

from app.agent.budget import BudgetExceeded, SpendLedger
from app.agent.llm import Kind, LLMClient, LLMRequestError, LLMUnavailable, Throttle, classify, retry_delay_s
from app.config import Settings

pytestmark = pytest.mark.anyio  # anyio's pytest plugin; the backend fixture lives in conftest.py

PRIMARY = "openrouter/google/gemini-3.5-flash-lite"
FALLBACK = "openrouter/anthropic/claude-haiku-5.5"
GEMINI = "gemini/gemini-3.5-flash-lite"


class FakeTime:
    """A clock that only moves when the code sleeps (or a fake call says time passed)."""

    def __init__(self) -> None:
        self.now = 1000.0
        self.sleeps: list[float] = []

    def clock(self) -> float:
        return self.now

    async def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


class FakeMessage:
    def __init__(self, content: str | None, tool_calls: list[Any] | None) -> None:
        self.content = content
        self.tool_calls = tool_calls

    def model_dump(self, exclude_none: bool = False) -> dict[str, Any]:
        data: dict[str, Any] = {"role": "assistant", "content": self.content}
        if self.tool_calls:
            data["tool_calls"] = [{"id": t.id, "type": "function", "function": {"name": t.function.name, "arguments": t.function.arguments}} for t in self.tool_calls]
        return {k: v for k, v in data.items() if v is not None} if exclude_none else data


def reply(text: str | None = "hi", tool: tuple[str, str, str] | None = None, cost: float | None = 0.001) -> Any:
    calls = None
    if tool:
        calls = [SimpleNamespace(id=tool[0], function=SimpleNamespace(name=tool[1], arguments=tool[2]))]
    return SimpleNamespace(
        choices=[SimpleNamespace(message=FakeMessage(text, calls))],
        usage=SimpleNamespace(prompt_tokens=100, completion_tokens=10),
        _hidden_params={"response_cost": cost},
    )


def rate_limit(text: str = "429 slow down") -> Exception:
    return litellm.RateLimitError(text, llm_provider="openrouter", model="m")


def server_error() -> Exception:
    return litellm.InternalServerError("boom", llm_provider="openrouter", model="m")


class ScriptedCompletion:
    """Returns or raises the next scripted item per call and remembers the models it was asked for."""

    def __init__(self, script: list[Any], ft: FakeTime | None = None) -> None:
        self.script = list(script)
        self.calls: list[dict[str, Any]] = []
        self.ft = ft

    async def __call__(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        item = self.script.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def make(tmp_path: Path, script: list[Any], **overrides: Any) -> tuple[LLMClient, ScriptedCompletion, FakeTime]:
    ft = FakeTime()
    values: dict[str, Any] = {
        "llm_primary": PRIMARY, "llm_fallback": FALLBACK, "llm_ledger_path": str(tmp_path / "ledger.jsonl"),
        "openrouter_api_key": "o-key", "gemini_api_key": "g-key",
    }  # fmt: skip
    settings = Settings(_env_file=None, **{**values, **overrides})
    fake = ScriptedCompletion(script, ft)
    client = LLMClient(settings, completion=fake, sleep=ft.sleep, clock=ft.clock)
    return client, fake, ft


def models_called(fake: ScriptedCompletion) -> list[str]:
    return [c["model"] for c in fake.calls]


# ---- result shape -----------------------------------------------------------------------------


async def test_result_has_text_tool_calls_tokens_cost_latency_model(tmp_path: Path) -> None:
    client, fake, _ = make(tmp_path, [reply("ok", tool=("c1", "search_restaurants", '{"query": "dosa"}'))])
    r = await client.chat([{"role": "user", "content": "x"}], [{"type": "function"}])
    assert r.text == "ok"
    assert r.tool_calls[0].name == "search_restaurants" and r.tool_calls[0].arguments == {"query": "dosa"}
    assert (r.prompt_tokens, r.completion_tokens, r.cost_usd, r.model) == (100, 10, 0.001, PRIMARY)
    assert r.fell_back is False and r.attempts == 1
    assert r.assistant_message["role"] == "assistant" and r.assistant_message["tool_calls"][0]["id"] == "c1"
    assert fake.calls[0]["reasoning_effort"] == "minimal" and fake.calls[0]["num_retries"] == 0


async def test_bad_tool_arguments_are_reported_not_raised(tmp_path: Path) -> None:
    client, _, _ = make(tmp_path, [reply(None, tool=("c1", "view_cart", "{not json")), reply(None, tool=("c2", "view_cart", "[1]"))])
    first = await client.chat([], None)
    second = await client.chat([], None)
    assert first.tool_calls[0].arguments_error and second.tool_calls[0].arguments_error


async def test_every_call_is_written_to_the_ledger(tmp_path: Path) -> None:
    client, _, _ = make(tmp_path, [reply(cost=0.002), reply(cost=0.003)])
    await client.chat([], None)
    await client.chat([], None)
    assert client.ledger.total() == pytest.approx(0.005)
    assert len((tmp_path / "ledger.jsonl").read_text().splitlines()) == 2


# ---- backoff and fallback ---------------------------------------------------------------------


async def test_429_backs_off_then_falls_back_instead_of_waiting_8_seconds(tmp_path: Path) -> None:
    client, fake, ft = make(tmp_path, [rate_limit()] * 3 + [reply("from fallback")])
    r = await client.chat([], None)
    assert ft.sleeps == [2.0, 4.0]
    assert models_called(fake) == [PRIMARY] * 3 + [FALLBACK]
    assert r.model == FALLBACK and r.fell_back
    assert "minute_limit" in (r.fallback_reason or "")
    assert r.attempts == 4


async def test_without_a_fallback_the_full_2_4_8_backoff_is_waited(tmp_path: Path) -> None:
    client, _, ft = make(tmp_path, [rate_limit()] * 3 + [reply("fine")], llm_fallback_enabled=False)
    r = await client.chat([], None)
    assert ft.sleeps == [2.0, 4.0, 8.0] and r.model == PRIMARY and r.attempts == 4


async def test_5xx_recovers_on_retry_without_fallback(tmp_path: Path) -> None:
    client, fake, ft = make(tmp_path, [server_error(), server_error(), reply("fine")])
    r = await client.chat([], None)
    assert ft.sleeps == [2.0, 4.0]
    assert r.model == PRIMARY and not r.fell_back and r.attempts == 3


async def test_timeout_and_connection_errors_are_retried(tmp_path: Path) -> None:
    errors = [litellm.Timeout("slow", model="m", llm_provider="openrouter"), litellm.APIConnectionError("down", llm_provider="openrouter", model="m")]
    # (with a ready fallback a timeout is not retried: see the timeout tests below)
    client, _, ft = make(tmp_path, [*errors, reply("fine")], llm_fallback_enabled=False)
    assert (await client.chat([], None)).text == "fine"
    assert ft.sleeps == [2.0, 4.0]


async def test_fallback_off_raises_instead_of_switching_model(tmp_path: Path) -> None:
    client, fake, _ = make(tmp_path, [rate_limit()] * 4, llm_fallback_enabled=False)
    with pytest.raises(LLMUnavailable):
        await client.chat([], None)
    assert models_called(fake) == [PRIMARY] * 4


async def test_fallback_also_failing_raises(tmp_path: Path) -> None:
    client, _, _ = make(tmp_path, [rate_limit()] * 7)
    with pytest.raises(LLMUnavailable):
        await client.chat([], None)


async def test_bad_request_is_not_retried_and_not_sent_to_the_fallback(tmp_path: Path) -> None:
    bad = litellm.BadRequestError("nope", model="m", llm_provider="openrouter")
    client, fake, ft = make(tmp_path, [bad])
    with pytest.raises(LLMRequestError):
        await client.chat([], None)
    assert models_called(fake) == [PRIMARY] and ft.sleeps == []


async def test_auth_error_goes_straight_to_the_fallback(tmp_path: Path) -> None:
    auth = litellm.AuthenticationError("bad key", llm_provider="gemini", model="m")
    client, fake, ft = make(tmp_path, [auth, reply("ok")])
    r = await client.chat([], None)
    assert r.fell_back and ft.sleeps == []


async def test_a_programming_error_is_not_swallowed_by_the_fallback(tmp_path: Path) -> None:
    client, fake, _ = make(tmp_path, [KeyError("bug")])
    with pytest.raises(KeyError):
        await client.chat([], None)
    assert len(fake.calls) == 1


# ---- direct Gemini ----------------------------------------------------------------------------


async def test_gemini_calls_are_throttled_to_12_per_minute(tmp_path: Path) -> None:
    client, fake, ft = make(tmp_path, [reply() for _ in range(13)], llm_primary=GEMINI, llm_fallback_enabled=False)
    for _ in range(12):
        await client.chat([], None)
    assert ft.sleeps == []  # the first 12 go through at once
    await client.chat([], None)
    assert ft.sleeps == [60.0]  # the 13th waits for the first call to leave the 60 s window


async def test_throttle_frees_a_slot_as_calls_age_out() -> None:
    ft = FakeTime()
    t = Throttle(2, ft.clock, ft.sleep)
    await t.wait()
    ft.now += 30
    await t.wait()
    ft.now += 31  # the first call is now 61 s old
    await t.wait()
    assert ft.sleeps == []


async def test_openrouter_calls_are_not_throttled(tmp_path: Path) -> None:
    client, _, ft = make(tmp_path, [reply() for _ in range(15)])
    for _ in range(15):
        await client.chat([], None)
    assert ft.sleeps == []


async def test_gemini_minute_429_waits_the_requested_delay_then_succeeds(tmp_path: Path) -> None:
    err = rate_limit("Quota exceeded for GenerateRequestsPerMinutePerProjectPerModel. Please retry in 23.5s.")
    client, fake, ft = make(tmp_path, [err, reply("ok")], llm_primary=GEMINI, llm_fallback_enabled=False)
    r = await client.chat([], None)
    assert ft.sleeps == [24.5] and r.model == GEMINI and not r.fell_back


async def test_gemini_minute_429_gives_up_after_two_waits(tmp_path: Path) -> None:
    err = rate_limit('{"retryDelay": "4s"} PerMinute')
    client, fake, ft = make(tmp_path, [err, err, err, reply("from haiku")], llm_primary=GEMINI)
    r = await client.chat([], None)
    assert ft.sleeps == [5.0, 5.0]
    assert models_called(fake) == [GEMINI, GEMINI, GEMINI, FALLBACK] and r.fell_back


async def test_gemini_daily_quota_429_goes_straight_to_the_fallback(tmp_path: Path) -> None:
    err = rate_limit("Quota exceeded: GenerateRequestsPerDayPerProjectPerModel-FreeTier limit 500")
    client, fake, ft = make(tmp_path, [err, reply("from haiku")], llm_primary=GEMINI)
    r = await client.chat([], None)
    assert ft.sleeps == [] and models_called(fake) == [GEMINI, FALLBACK]
    assert r.fell_back and r.model == FALLBACK


async def test_gemini_5xx_uses_the_normal_backoff(tmp_path: Path) -> None:
    client, _, ft = make(tmp_path, [server_error(), reply("ok")], llm_primary=GEMINI)
    await client.chat([], None)
    assert ft.sleeps == [2.0]


async def test_gemini_free_tier_is_billed_at_zero_and_uses_the_gemini_key(tmp_path: Path) -> None:
    client, fake, _ = make(tmp_path, [reply(cost=0.5)], llm_primary=GEMINI, gemini_api_key="g-key", openrouter_api_key="o-key")
    r = await client.chat([], None)
    assert r.cost_usd == 0.0
    assert fake.calls[0]["api_key"] == "g-key"


async def test_openrouter_calls_use_the_openrouter_key(tmp_path: Path) -> None:
    client, fake, _ = make(tmp_path, [reply()], gemini_api_key="g-key", openrouter_api_key="o-key")
    await client.chat([], None)
    assert fake.calls[0]["api_key"] == "o-key"


# ---- one shared client, two free-tier models (the live setup) ---------------------------------

LITE35 = "gemini/gemini-3.5-flash-lite"
LITE31 = "gemini/gemini-3.1-flash-lite"


def live(tmp_path: Path, script: list[Any], **overrides: Any) -> tuple[LLMClient, ScriptedCompletion, FakeTime]:
    return make(tmp_path, script, llm_primary=LITE35, llm_fallback=LITE31, openrouter_api_key="", **overrides)


async def test_a_long_retry_delay_goes_to_the_fallback_at_once(tmp_path: Path) -> None:
    client, fake, ft = live(tmp_path, [rate_limit("PerMinute retry in 23s"), reply("from 3.1")])
    r = await client.chat([], None)
    assert ft.sleeps == [] and models_called(fake) == [LITE35, LITE31] and r.fell_back


async def test_a_short_retry_delay_is_waited(tmp_path: Path) -> None:
    client, fake, ft = live(tmp_path, [rate_limit("PerMinute retry in 3s"), reply("ok")])
    assert (await client.chat([], None)).model == LITE35 and ft.sleeps == [4.0]


async def test_a_full_throttle_uses_the_fallback_and_each_model_has_its_own(tmp_path: Path) -> None:
    client, fake, ft = live(tmp_path, [reply() for _ in range(25)])
    for _ in range(24):
        await client.chat([], None)
    assert ft.sleeps == [] and models_called(fake) == [LITE35] * 12 + [LITE31] * 12
    await client.chat([], None)  # both are full now: wait for the primary instead of switching
    assert ft.sleeps == [60.0] and models_called(fake)[-1] == LITE35


async def test_a_used_up_daily_quota_is_remembered_for_a_while(tmp_path: Path) -> None:
    daily = rate_limit("GenerateRequestsPerDayPerProjectPerModel-FreeTier")
    client, fake, ft = live(tmp_path, [daily, reply(), reply(), reply()], llm_daily_quota_cooldown_s=600)
    for _ in range(2):
        assert (await client.chat([], None)).model == LITE31
    assert models_called(fake) == [LITE35, LITE31, LITE31]  # the second message never tried 3.5
    ft.now += 601
    assert (await client.chat([], None)).model == LITE35


async def test_both_quotas_used_up_is_unavailable_without_any_request(tmp_path: Path) -> None:
    daily = rate_limit("per day quota")
    client, fake, _ = live(tmp_path, [daily, daily])
    for _ in range(2):
        with pytest.raises(LLMUnavailable):
            await client.chat([], None)
    assert len(fake.calls) == 2


async def test_two_calls_at_once_count_their_own_attempts(tmp_path: Path) -> None:
    async def completion(**kwargs: Any) -> Any:
        await asyncio.sleep(0)
        if kwargs["messages"] == ["slow"] and not seen:
            seen.append(1)
            raise server_error()
        return reply()

    seen: list[int] = []
    client, _, _ = make(tmp_path, [])
    client._completion = completion
    slow, fast = await asyncio.gather(client.chat(["slow"], None), client.chat(["fast"], None))  # type: ignore[list-item]
    assert (slow.attempts, fast.attempts) == (2, 1)


@pytest.mark.parametrize("key", ["", "unset", " UNSET "])
async def test_openrouter_is_never_called_without_a_key(tmp_path: Path, key: str) -> None:
    client, fake, _ = make(tmp_path, [rate_limit("per day")], llm_primary=GEMINI, openrouter_api_key=key)
    with pytest.raises(LLMUnavailable):  # the OpenRouter fallback is skipped
        await client.chat([], None)
    assert models_called(fake) == [GEMINI]
    client2, fake2, _ = make(tmp_path, [reply("ok")], llm_fallback=GEMINI, openrouter_api_key=key)
    assert (await client2.chat([], None)).model == GEMINI  # and a keyless OpenRouter primary is skipped
    assert models_called(fake2) == [GEMINI]


# ---- budget -----------------------------------------------------------------------------------


async def test_budget_stop_blocks_the_call_with_a_clear_message(tmp_path: Path) -> None:
    client, fake, _ = make(tmp_path, [reply()])
    client.ledger.record(PRIMARY, 1, 1, 1.80, 1)
    with pytest.raises(BudgetExceeded, match=r"\$1\.80"):
        await client.chat([], None)
    assert fake.calls == []


async def test_budget_stop_does_not_trigger_the_fallback(tmp_path: Path) -> None:
    client, fake, _ = make(tmp_path, [reply()])
    client.ledger.record(FALLBACK, 1, 1, 5.0, 1)
    with pytest.raises(BudgetExceeded):
        await client.chat([], None)


async def test_budget_stop_applies_to_the_fallback_but_not_to_free_gemini(tmp_path: Path) -> None:
    client, fake, _ = make(tmp_path, [reply("free")], llm_primary=GEMINI)
    client.ledger.record(PRIMARY, 1, 1, 1.9, 1)
    assert (await client.chat([], None)).text == "free"  # direct Gemini is free tier: not blocked
    client2, _, _ = make(tmp_path, [rate_limit("PerDay quota"), reply()], llm_primary=GEMINI)
    with pytest.raises(BudgetExceeded):
        await client2.chat([], None)  # but the paid fallback is


def test_ledger_total_survives_a_new_instance_and_a_damaged_line(tmp_path: Path) -> None:
    path = tmp_path / "l.jsonl"
    SpendLedger(path, 1.8).record(PRIMARY, 1, 1, 0.25, 1)
    path.write_text(path.read_text() + "garbage\n")
    assert SpendLedger(path, 1.8).total() == pytest.approx(0.25)


def test_ledger_missing_file_is_zero_and_does_not_stop(tmp_path: Path) -> None:
    SpendLedger(tmp_path / "none.jsonl", 1.8).check()


# ---- classification helpers -------------------------------------------------------------------


def test_classify() -> None:
    assert classify(rate_limit()) is Kind.MINUTE_LIMIT
    assert classify(rate_limit("GenerateRequestsPerDayPerProjectPerModel")) is Kind.DAILY_QUOTA
    assert classify(server_error()) is Kind.TRANSIENT
    assert classify(litellm.BadRequestError("x", model="m", llm_provider="p")) is Kind.REJECTED
    assert classify(litellm.ContextWindowExceededError("x", model="m", llm_provider="p")) is Kind.REJECTED
    assert classify(KeyError("x")) is None


def test_retry_delay_parsing() -> None:
    assert retry_delay_s(Exception("Please retry in 23.5s.")) == 24.5
    assert retry_delay_s(Exception('"retryDelay": "7s"')) == 8.0
    assert retry_delay_s(Exception("no hint")) == 21.0  # default 20 + 1
    assert retry_delay_s(Exception("retry in 600s")) == 30.0  # capped


def test_thought_signature_survives_into_the_history_message() -> None:
    """Real LiteLLM classes (no network). Gemini 3 answers 400 if a tool call comes back without its
    signature, so the assistant turn we store must keep provider_specific_fields (seen working in a real run, D-22)."""
    from litellm.types.utils import ChatCompletionMessageToolCall, Function, Message

    from app.agent.llm import _history_message

    call = ChatCompletionMessageToolCall(
        id="call_1",
        type="function",
        function=Function(name="search_restaurants", arguments="{}"),
        provider_specific_fields={"thought_signature": "sig-abc"},
    )
    kept = _history_message(Message(role="assistant", content=None, tool_calls=[call]))
    assert kept["role"] == "assistant"
    assert kept["tool_calls"][0]["provider_specific_fields"] == {"thought_signature": "sig-abc"}


# ---- timeouts ----------------------------------------------------------------------------------


def timeout() -> Exception:
    return litellm.Timeout("slow", model="m", llm_provider="openrouter")


async def test_a_timeout_goes_to_a_ready_fallback_at_once(tmp_path: Path) -> None:
    client, fake, ft = make(tmp_path, [timeout(), reply("from fallback")])
    r = await client.chat([], None)
    assert models_called(fake) == [PRIMARY, FALLBACK]
    assert ft.sleeps == []
    assert r.fell_back and r.fallback_reason == f"{PRIMARY}: timed out"


async def test_a_timeout_without_a_fallback_is_retried(tmp_path: Path) -> None:
    client, fake, ft = make(tmp_path, [timeout(), reply("second try")], llm_fallback_enabled=False)
    r = await client.chat([], None)
    assert models_called(fake) == [PRIMARY, PRIMARY]
    assert ft.sleeps == [2.0] and r.text == "second try"


async def test_a_timeout_is_retried_when_the_fallback_is_throttled(tmp_path: Path) -> None:
    client, fake, ft = make(
        tmp_path, [timeout(), reply("second try")],
        llm_primary=GEMINI, llm_fallback="gemini/gemini-3.1-flash-lite", gemini_requests_per_min=2,
    )  # fmt: skip
    for _ in range(2):  # the fallback's calls for this minute are used up
        await client._throttle("gemini/gemini-3.1-flash-lite").wait()
    r = await client.chat([], None)
    assert models_called(fake) == [GEMINI, GEMINI] and not r.fell_back
