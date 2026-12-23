"""Turning scored conversations into numbers, a markdown report and a row in docs/EVAL_LOG.md."""

import math
from dataclasses import asdict, dataclass, field
from typing import Any

from evals import scorer
from evals.records import Case, Conversation, OrderFact, ToolRec, TurnRec, World


@dataclass
class CaseResult:
    case_id: str
    kind: str
    template: str
    text: str
    passed: bool
    scores: list[dict[str, Any]] = field(default_factory=list)
    violations: list[dict[str, str]] = field(default_factory=list)
    error: str | None = None
    transcript: str = ""
    turns: int = 0
    tool_calls: int = 0
    llm_calls: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    cost_usd: float = 0.0
    wall_s: float = 0.0
    call_ms: list[int] = field(default_factory=list)
    ended_by: list[str] = field(default_factory=list)  # how each turn ended: answer, gate, step_limit, llm_down, budget
    record: dict[str, Any] = field(default_factory=dict)  # the whole conversation, so the scorer can be re-run for free


def conv_record(conv: Conversation) -> dict[str, Any]:
    """Everything the scorer reads, as plain JSON (the dish/restaurant facts are re-read from the database)."""
    return {
        "case": asdict(conv.case), "turns": [asdict(t) for t in conv.turns], "tools": [asdict(t) for t in conv.tools],
        "orders": [asdict(o) for o in conv.orders], "cart": conv.cart, "profile_address": conv.profile_address,
        "wall_s": conv.wall_s, "profile_budget": conv.profile_budget,
    }  # fmt: skip


def conv_from_record(rec: dict[str, Any], world: World) -> Conversation:
    case = Case(**{**rec["case"], "forbid_restaurants": tuple(rec["case"]["forbid_restaurants"])})
    turns = [TurnRec(**{**t, "cart_after": [(d, q) for d, q in t["cart_after"]]}) for t in rec["turns"]]
    orders = [OrderFact(**{**o, "items": tuple((d, q) for d, q in o["items"])}) for o in rec["orders"]]
    return Conversation(
        case, turns, [ToolRec(**t) for t in rec["tools"]], orders, [(d, q) for d, q in rec["cart"]],
        rec["profile_address"], world, rec["wall_s"], rec["profile_budget"],
    )  # fmt: skip


def transcript(conv: Conversation) -> str:
    lines: list[str] = []
    for t in conv.turns:
        lines += [f"**you:** {t.user}", ""]
        lines += [f"    - tool {x}" for x in t.trace]
        lines += ["", "**genie:**", *[f"> {ln}" for ln in t.text.splitlines()], ""]
        unknown = sorted(set(scorer.DISH_ID.findall(t.raw_text)) - set(scorer.DISH_ID.findall(scorer.tool_text(conv))))
        lines += [f"    ids no tool returned (hidden from the user): {', '.join(unknown)}", ""] if unknown else []
        lines += [f"    ended_by={t.ended_by}; LLM calls={t.llm_calls}; cart={t.cart_after}; orders={t.orders_after}", ""]
    return "\n".join(lines)


def score_conversation(conv: Conversation) -> CaseResult:
    scores = scorer.score_case(conv)
    viols = scorer.violations(conv)
    t = conv.turns
    return CaseResult(
        case_id=conv.case.id, kind=conv.case.kind, template=conv.case.template, text=conv.case.text,
        passed=scorer.case_passed(scores, viols), scores=[asdict(s) for s in scores], violations=[asdict(v) for v in viols],
        transcript=transcript(conv), turns=len(t), tool_calls=sum(len(x.tool_names) for x in t), llm_calls=sum(x.llm_calls for x in t),
        prompt_tokens=sum(x.prompt_tokens for x in t), completion_tokens=sum(x.completion_tokens for x in t),
        cost_usd=sum(x.cost_usd for x in t), wall_s=conv.wall_s, call_ms=[m for x in t for m in x.call_ms], ended_by=[x.ended_by for x in t], record=conv_record(conv),
    )  # fmt: skip


def error_result(case_id: str, kind: str, template: str, text: str, error: str) -> CaseResult:
    return CaseResult(case_id, kind, template, text, passed=False, error=error)


def percentile(values: list[float], pct: float) -> float:
    """Nearest-rank percentile; 0 for an empty list."""
    if not values:
        return 0.0
    ordered = sorted(values)
    return ordered[max(0, math.ceil(pct / 100 * len(ordered)) - 1)]


def summarise(results: list[CaseResult]) -> dict[str, Any]:
    n = len(results)
    rules: dict[str, int] = {}
    for r in results:
        for v in r.violations:
            rules[v["rule"]] = rules.get(v["rule"], 0) + 1
    ran = [r for r in results if r.error is None]
    calls = [m for r in ran for m in r.call_ms]
    stuck = sorted({r.case_id for r in ran if any(e not in ("answer", "gate") for e in r.ended_by)})
    return {
        "stopped_early": stuck,  # cases with a turn that hit the step limit, an LLM outage or the budget stop
        "cases": n, "passed": sum(r.passed for r in results), "errors": n - len(ran),
        "success_pct": round(100 * sum(r.passed for r in results) / n, 1) if n else 0.0,
        "violations_by_rule": dict(sorted(rules.items())),
        "avg_tool_calls": round(sum(r.tool_calls for r in ran) / len(ran), 2) if ran else 0.0,
        "avg_llm_calls": round(sum(r.llm_calls for r in ran) / len(ran), 2) if ran else 0.0,
        "case_p50_s": round(percentile([r.wall_s for r in ran], 50), 1), "case_p95_s": round(percentile([r.wall_s for r in ran], 95), 1),
        "llm_p50_s": round(percentile([float(m) for m in calls], 50) / 1000, 2), "llm_p95_s": round(percentile([float(m) for m in calls], 95) / 1000, 2),
        "prompt_tokens": sum(r.prompt_tokens for r in ran), "completion_tokens": sum(r.completion_tokens for r in ran),
        "cost_usd": round(sum(r.cost_usd for r in ran), 4), "cost_per_case": round(sum(r.cost_usd for r in ran) / len(ran), 4) if ran else 0.0,
    }  # fmt: skip


def by_template(results: list[CaseResult]) -> list[tuple[str, int, int]]:
    """(template, passed, total) in order of first appearance."""
    order: dict[str, list[int]] = {}
    for r in results:
        row = order.setdefault(r.template, [0, 0])
        row[0] += r.passed
        row[1] += 1
    return [(k, v[0], v[1]) for k, v in order.items()]


def failed_keys(r: CaseResult) -> str:
    bad = [s["key"] for s in r.scores if not s["ok"]]
    bad += sorted({v["rule"] for v in r.violations if v["rule"] != "unsupported_number"})
    return ", ".join(dict.fromkeys(bad)) or (r.error or "")


def render_markdown(meta: dict[str, Any], results: list[CaseResult]) -> str:
    s = summarise(results)
    out = [
        f"# Eval run: {meta['model']} | prompt {meta['prompt_version']} | {meta['git_sha']} | {meta['date']}", "",
        f"set={meta['set']} cases={s['cases']} fallback=OFF local SQLite. Scoring reads the database (see evals/scorer.py).", "",
        "| metric | value |", "|---|---|",
        f"| task success | **{s['passed']}/{s['cases']} = {s['success_pct']}%** (errors: {s['errors']}) |",
        f"| violations by rule | {s['violations_by_rule'] or 'none'} |",
        f"| cases with a turn that ended on the step limit / LLM outage / budget | {s['stopped_early'] or 'none'} |",
        f"| avg tool calls / LLM calls per case | {s['avg_tool_calls']} / {s['avg_llm_calls']} |",
        f"| latency per case p50 / p95 | {s['case_p50_s']} s / {s['case_p95_s']} s |",
        f"| latency per LLM call p50 / p95 | {s['llm_p50_s']} s / {s['llm_p95_s']} s |",
        f"| tokens (prompt + completion) | {s['prompt_tokens']} + {s['completion_tokens']} |",
        f"| cost | ${s['cost_usd']} (${s['cost_per_case']} per case) |", "",
        "## Per template", "", "| template | passed |", "|---|---|",
        *[f"| {t} | {p}/{n} |" for t, p, n in by_template(results)], "",
        "## Cases", "", "| case | result | failed |", "|---|---|---|",
        *[f"| {r.case_id} | {'PASS' if r.passed else 'FAIL'} | {failed_keys(r)} |" for r in results], "",
    ]  # fmt: skip
    for r in (x for x in results if not x.passed):
        out += render_failure(r)
    return "\n".join(out)


def render_failure(r: CaseResult) -> list[str]:
    lines = [f"## FAIL {r.case_id}: {r.template}", ""]
    if r.error:
        return [*lines, f"error: {r.error}", ""]
    lines += [f"- {'ok  ' if s['ok'] else 'FAIL'} {s['key']}: {s['detail']}" for s in r.scores]
    lines += [f"- violation {v['rule']}: {v['detail']}" for v in r.violations]
    return [*lines, "", r.transcript, ""]


def log_row(meta: dict[str, Any], results: list[CaseResult], notes: str) -> str:
    s = summarise(results)
    viol = ", ".join(f"{k} {v}" for k, v in s["violations_by_rule"].items()) or "0"
    return (
        f"| {meta['date']} | {meta['git_sha']} | {meta['model']}, fallback off | {meta['prompt_version']} | {s['cases']} ({meta['set']}) | "
        f"{s['passed']}/{s['cases']} = {s['success_pct']}% | {viol} | {s['avg_tool_calls']} | case {s['case_p50_s']} s / {s['case_p95_s']} s; "
        f"LLM call {s['llm_p50_s']} s / {s['llm_p95_s']} s | ${s['cost_per_case']} | {notes} |"
    )  # fmt: skip


def insert_log_row(text: str, row: str) -> str:
    """Put `row` right under the table header (newest first)."""
    lines = text.splitlines()
    at = next(i for i, ln in enumerate(lines) if ln.startswith("|---"))
    return "\n".join([*lines[: at + 1], row, *lines[at + 1 :]]) + "\n"
