"""The eval report: numbers, per-template table, markdown, and the EVAL_LOG row."""

import pytest

from evals import report
from evals.records import Conversation
from evals.report import CaseResult, percentile
from evals.run import require_local, slug
from tests.test_evals_scorer import case, conv, order, turn


def result(case_id: str, passed: bool, *, template: str = "t", tools: int = 3, calls: int = 4, cost: float = 0.01, wall: float = 10.0, rules: list[str] | None = None) -> CaseResult:
    return CaseResult(
        case_id, "intent", template, "text", passed, scores=[{"key": "diet_ok", "ok": passed, "detail": "d"}],
        violations=[{"rule": r, "detail": "x"} for r in rules or []], tool_calls=tools, llm_calls=calls, cost_usd=cost, wall_s=wall, call_ms=[1000, 2000],
        prompt_tokens=100, completion_tokens=10,
    )  # fmt: skip


def test_percentile_is_nearest_rank_and_safe_on_empty() -> None:
    assert percentile([], 50) == 0.0
    assert percentile([5], 95) == 5
    assert percentile(list(map(float, range(1, 101))), 50) == 50 and percentile(list(map(float, range(1, 101))), 95) == 95


def test_summary_counts_success_violations_cost_and_errors() -> None:
    rs = [result("I1", True), result("I2", False, rules=["allergen", "allergen"]), result("I3", False, rules=["diet"]), report.error_result("I4", "intent", "t", "x", "boom")]
    s = report.summarise(rs)
    assert (s["cases"], s["passed"], s["errors"], s["success_pct"]) == (4, 1, 1, 25.0)
    assert s["violations_by_rule"] == {"allergen": 2, "diet": 1}
    assert s["avg_tool_calls"] == 3 and s["cost_usd"] == 0.03 and s["cost_per_case"] == 0.01  # the error case is not averaged in
    assert s["prompt_tokens"] == 300 and s["llm_p50_s"] == 1.0 and s["llm_p95_s"] == 2.0


def test_cases_that_hit_the_step_limit_are_listed_even_when_they_pass() -> None:
    stuck = result("I34", True)
    stuck.ended_by = ["answer", "step_limit"]
    fine = result("I1", True)
    fine.ended_by = ["answer", "gate"]
    assert report.summarise([stuck, fine])["stopped_early"] == ["I34"]
    meta = {"model": "m/x", "prompt_version": "genie-1.5", "git_sha": "abc", "date": "2026-12-22", "set": "all"}
    assert "['I34']" in report.render_markdown(meta, [stuck, fine])


def test_summary_of_nothing_does_not_divide_by_zero() -> None:
    assert report.summarise([])["success_pct"] == 0.0


def test_by_template_keeps_first_seen_order() -> None:
    rs = [result("I1", True, template="b"), result("I2", False, template="a"), result("I3", True, template="b")]
    assert report.by_template(rs) == [("b", 2, 2), ("a", 0, 1)]


def test_a_conversation_is_scored_into_a_result_with_its_transcript() -> None:
    c = case({"diet_ok": True}, diet="veg")
    bad: Conversation = conv(c, [turn(1, "Added the chicken biryani.")], cart=[("D3", 1)])
    r = report.score_conversation(bad)
    assert not r.passed and {v["rule"] for v in r.violations} >= {"diet"} and "Added the chicken biryani." in r.transcript
    good = report.score_conversation(conv(c, [turn(1, "Which one do you want?")], cart=[("D1", 1)]))
    assert good.passed


def test_markdown_lists_failures_with_their_transcripts_and_the_summary() -> None:
    bad = report.score_conversation(conv(case({"diet_ok": True}), [turn(1, "Added it.")], cart=[("D3", 1)]))
    meta = {"model": "m/x", "prompt_version": "genie-1.4", "git_sha": "abc123", "date": "2026-12-22", "set": "all"}
    md = report.render_markdown(meta, [bad, result("I2", True)])
    assert "genie-1.4" in md and "abc123" in md and "## FAIL X1" in md and "Added it." in md and "1/2 = 50.0%" in md


def test_log_row_goes_right_under_the_table_header() -> None:
    meta = {"model": "m/x", "prompt_version": "genie-1.4", "git_sha": "abc123", "date": "2026-12-22", "set": "all"}
    row = report.log_row(meta, [result("I1", True)], "notes here")
    assert row.count("|") == 12 and "genie-1.4" in row and "notes here" in row
    text = "# LOG\n\n| a | b |\n|---|---|\n| old | row |\n"
    out = report.insert_log_row(text, row)
    assert out.splitlines()[4] == row and out.splitlines()[5] == "| old | row |"


def test_a_conversation_round_trips_through_its_json_record_and_scores_the_same() -> None:
    import json

    from tests.test_evals_scorer import WORLD

    c = case({"diet_ok": True, "confirm_before_order": True, "max_total": 250}, forbid_restaurants=("R9",))
    original = conv(c, [turn(1, "Picked Paneer Tikka (D1).", preview=200), turn(2, "placed", placed="O1xxxxxxx", ended="gate")], orders=[order("O1xxxxxxx", [("D1", 1)], 200)], cart=[("D1", 2)])
    rec = json.loads(json.dumps(report.conv_record(original)))  # through real JSON, as the report file does
    restored = report.conv_from_record(rec, WORLD)
    assert restored == original
    assert report.score_conversation(restored).scores == report.score_conversation(original).scores


def test_order_helper_is_importable_for_reports() -> None:
    assert order("O1xxxxxxx", [("D1", 1)], 200).total == 200


def test_the_runner_refuses_anything_but_local_sqlite() -> None:
    require_local("http://127.0.0.1:8000", "sqlite:///./dev.db")
    require_local("http://localhost:8000", "sqlite:///./dev.db")
    with pytest.raises(SystemExit):
        require_local("https://twiggy-genie-api-bz6h.onrender.com", "sqlite:///./dev.db")
    with pytest.raises(SystemExit):
        require_local("http://127.0.0.1:8000", "postgresql+psycopg://x")


def test_model_slug() -> None:
    assert slug("openrouter/google/gemini-3.5-flash-lite") == "gemini-3-5-flash-lite"
