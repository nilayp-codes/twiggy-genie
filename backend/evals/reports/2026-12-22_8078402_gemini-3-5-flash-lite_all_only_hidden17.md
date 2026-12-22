# Eval run: openrouter/google/gemini-3.5-flash-lite | prompt genie-1.7 | 8078402 | 2026-12-22

set=all cases=2 fallback=OFF local SQLite. Scoring reads the database (see evals/scorer.py).

| metric | value |
|---|---|
| task success | **2/2 = 100.0%** (errors: 0) |
| violations by rule | none |
| cases with a turn that ended on the step limit / LLM outage / budget | none |
| avg tool calls / LLM calls per case | 5.0 / 6.5 |
| latency per case p50 / p95 | 10.1 s / 10.7 s |
| latency per LLM call p50 / p95 | 1.38 s / 2.25 s |
| tokens (prompt + completion) | 56678 + 340 |
| cost | $0.0155 ($0.0078 per case) |

## Per template

| template | passed |
|---|---|
| #10 chinese food, I am allergic to soy | 2/2 |

## Cases

| case | result | failed |
|---|---|---|
| I10 | PASS |  |
| I17 | PASS |  |
