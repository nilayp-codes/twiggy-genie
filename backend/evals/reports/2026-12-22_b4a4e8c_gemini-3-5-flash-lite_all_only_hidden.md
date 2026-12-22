# Eval run: openrouter/google/gemini-3.5-flash-lite | prompt genie-1.6 | b4a4e8c | 2026-12-22

set=all cases=5 fallback=OFF local SQLite. Scoring reads the database (see evals/scorer.py).

| metric | value |
|---|---|
| task success | **5/5 = 100.0%** (errors: 0) |
| violations by rule | none |
| cases with a turn that ended on the step limit / LLM outage / budget | none |
| avg tool calls / LLM calls per case | 5.2 / 6.8 |
| latency per case p50 / p95 | 10.1 s / 12.5 s |
| latency per LLM call p50 / p95 | 1.39 s / 2.33 s |
| tokens (prompt + completion) | 127118 + 826 |
| cost | $0.0342 ($0.0068 per case) |

## Per template

| template | passed |
|---|---|
| #10 chinese food, I am allergic to soy | 5/5 |

## Cases

| case | result | failed |
|---|---|---|
| I10 | PASS |  |
| I17 | PASS |  |
| I24 | PASS |  |
| I31 | PASS |  |
| I38 | PASS |  |
