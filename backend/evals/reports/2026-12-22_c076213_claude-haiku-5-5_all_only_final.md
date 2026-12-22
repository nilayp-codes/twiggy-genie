# Eval run: openrouter/anthropic/claude-haiku-5.5 | prompt genie-1.5 | c076213 + uncommitted edits | 2026-12-22

set=all cases=2 fallback=OFF local SQLite. Scoring reads the database (see evals/scorer.py).

| metric | value |
|---|---|
| task success | **2/2 = 100.0%** (errors: 0) |
| violations by rule | none |
| avg tool calls / LLM calls per case | 10.0 / 8.5 |
| latency per case p50 / p95 | 17.5 s / 23.1 s |
| latency per LLM call p50 / p95 | 2.25 s / 3.16 s |
| tokens (prompt + completion) | 124436 + 3394 |
| cost | $0.0141 ($0.0071 per case) |

## Per template

| template | passed |
|---|---|
| #13 a dessert under 150 | 2/2 |

## Cases

| case | result | failed |
|---|---|---|
| I20 | PASS |  |
| I34 | PASS |  |
