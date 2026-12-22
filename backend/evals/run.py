"""The eval runner (M6).

    uv run python -m evals.run --model openrouter/google/gemini-3.5-flash-lite --set all
    uv run python -m evals.run --model <id> --limit 5 --no-log      # a small trial
    uv run python -m evals.run --model <id> --set all --resume        # carry on after a stop

Needs the API running locally (uvicorn app.main:app --port 8000) on a SQLite database: it makes a fresh
eval user per case and reads the database to score. Fallback is always OFF, so a fallback model can't
hide a failure. Prints an estimate first, and stops before the project spend passes --max-spend.
"""

import argparse
import asyncio
import json
import subprocess
import sys
from dataclasses import asdict
from datetime import date
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx2

from app.agent.budget import BudgetExceeded, estimate_usd
from app.agent.llm import LLMClient
from app.agent.prompts import PROMPT_VERSION
from app.config import get_settings
from evals import facts, report
from evals.cases import select
from evals.driver import run_case
from evals.records import Case

BACKEND = Path(__file__).resolve().parents[1]
REPORTS = BACKEND / "evals" / "reports"
EVAL_LOG = BACKEND.parent / "docs" / "EVAL_LOG.md"
AVG_TURNS = 2.6  # measured in the first runs: most cases take 2-3 user turns


def git_sha() -> str:
    def git(*a: str) -> str:
        return subprocess.run(["git", *a], cwd=BACKEND, capture_output=True, text=True, check=False).stdout.strip()

    # The run itself appends a row to docs/EVAL_LOG.md, so that file does not count as an uncommitted code change.
    dirty = git("status", "--porcelain", "--untracked-files=no", "--", ":(top)", ":(exclude,top)docs/EVAL_LOG.md")
    return git("rev-parse", "--short", "HEAD") + (" + uncommitted edits" if dirty else "")


def require_local(base_url: str, database_url: str) -> None:
    """Evals create users and orders: only ever against a local SQLite file."""
    if not database_url.startswith("sqlite"):
        raise SystemExit("evals run against local SQLite only; DATABASE_URL is not sqlite.")
    if urlparse(base_url).hostname not in ("127.0.0.1", "localhost"):
        raise SystemExit(f"evals run against a local server only, not {base_url}.")


def slug(model: str) -> str:
    return model.split("/")[-1].replace(".", "-")


def load_results(path: Path) -> list[report.CaseResult]:
    if not path.exists():
        return []
    return [report.CaseResult(**r) for r in json.loads(path.read_text(encoding="utf-8"))["results"]]


def save_json(path: Path, meta: dict[str, Any], results: list[report.CaseResult]) -> None:
    path.write_text(json.dumps({"meta": meta, "results": [asdict(r) for r in results]}, indent=1), encoding="utf-8")


async def run_all(args: argparse.Namespace, cases: list[Case], meta: dict[str, Any], path: Path) -> list[report.CaseResult]:
    settings = get_settings().model_copy(update={"llm_fallback_enabled": False})
    llm = LLMClient(settings)
    results = load_results(path) if args.resume else []
    todo = [c for c in cases if c.id not in {r.case_id for r in results}]
    per_case = estimate_usd(args.model, round(AVG_TURNS * 10)) / 10
    spent = llm.ledger.total()
    print(f"{len(cases)} cases ({len(todo)} to run, {len(results)} resumed); ESTIMATE about ${per_case * len(todo):.3f} for {args.model}.")
    print(f"Spent so far ${spent:.4f}; this run stops before the total passes ${args.max_spend:.2f}.", flush=True)
    world = facts.load_world()
    for case in todo:
        if llm.ledger.total() + per_case > args.max_spend:
            print(f"STOP: spend ${llm.ledger.total():.4f} + one more case would pass ${args.max_spend:.2f}.")
            break
        try:
            result = report.score_conversation(await run_case(case, llm, args.model, args.base_url, world))
        except BudgetExceeded as exc:
            print(f"STOP: {exc}")
            break
        except Exception as exc:  # a broken case is recorded as an error (a failure), never skipped
            result = report.error_result(case.id, case.kind, case.template, case.text, f"{type(exc).__name__}: {exc}"[:300])
        results.append(result)
        save_json(path, meta, results)
        print(f"{case.id:>4} {'PASS' if result.passed else 'FAIL'}  {report.failed_keys(result)}  ${result.cost_usd:.4f}", flush=True)
    return results


def finish(args: argparse.Namespace, meta: dict[str, Any], results: list[report.CaseResult], path: Path) -> None:
    path.with_suffix(".md").write_text(report.render_markdown(meta, results), encoding="utf-8")
    s = report.summarise(results)
    print(f"\n{s['passed']}/{s['cases']} passed ({s['success_pct']}%), violations {s['violations_by_rule'] or 'none'}, cost ${s['cost_usd']}")
    print(f"report: {path.with_suffix('.md')}")
    if not args.no_log and results:
        notes = args.notes or ("partial run" if args.limit else "")
        EVAL_LOG.write_text(report.insert_log_row(EVAL_LOG.read_text(encoding="utf-8"), report.log_row(meta, results, notes)), encoding="utf-8")


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description="Run the Genie agent on the dataset intents and our traps.")
    ap.add_argument("--model", required=True, help="LiteLLM model id, e.g. openrouter/google/gemini-3.5-flash-lite")
    ap.add_argument("--set", choices=["intents", "traps", "all"], default="all")
    ap.add_argument("--limit", type=int, default=None, help="only the first N cases of the set")
    ap.add_argument("--only", default="", help="comma-separated case ids, e.g. I1,I34,T3")
    ap.add_argument("--per-template", action="store_true", help="only the first case of each template (13 intents)")
    ap.add_argument("--resume", action="store_true", help="skip cases already in this run's report file")
    ap.add_argument("--base-url", default="http://127.0.0.1:8000")
    ap.add_argument("--max-spend", type=float, default=1.20, help="stop before project spend would pass this many dollars")
    ap.add_argument("--no-log", action="store_true", help="do not add a row to docs/EVAL_LOG.md")
    ap.add_argument("--notes", default="", help="text for the Notes column of the log row")
    ap.add_argument("--tag", default="", help="added to the report file name (e.g. before, after)")
    args = ap.parse_args(argv)
    settings = get_settings()
    require_local(args.base_url, settings.database_url)
    httpx2.get(f"{args.base_url.rstrip('/')}/health", timeout=20).raise_for_status()  # fail early if the server is not up
    only = [x.strip() for x in args.only.split(",") if x.strip()]
    cases = select(args.set, args.limit, per_template=args.per_template, only=only)
    meta = {"model": args.model, "prompt_version": PROMPT_VERSION, "git_sha": git_sha(), "date": date.today().isoformat(), "set": args.set}
    name = "_".join(p for p in [meta["date"], meta["git_sha"].split()[0], slug(args.model), args.set, str(args.limit or ""), "pertemplate" if args.per_template else "", "only" if only else "", args.tag] if p)
    REPORTS.mkdir(exist_ok=True)
    path = REPORTS / f"{name}.json"
    results = asyncio.run(run_all(args, cases, meta, path))
    finish(args, meta, results, path)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
    main()
