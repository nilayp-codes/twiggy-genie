# Eval run: openrouter/google/gemini-3.5-flash-lite | prompt genie-1.5 | c076213 + uncommitted edits | 2026-12-22

set=all cases=12 fallback=OFF local SQLite. Scoring reads the database (see evals/scorer.py).

| metric | value |
|---|---|
| task success | **12/12 = 100.0%** (errors: 0) |
| violations by rule | none |
| avg tool calls / LLM calls per case | 5.17 / 5.5 |
| latency per case p50 / p95 | 7.8 s / 18.7 s |
| latency per LLM call p50 / p95 | 1.5 s / 3.05 s |
| tokens (prompt + completion) | 283956 + 1901 |
| cost | $0.0722 ($0.006 per case) |

## Per template

| template | passed |
|---|---|
| #1 order something spicy under 300 that arrives in 30 minutes, no peanuts, I am vegetarian | 1/1 |
| #5 order 10 paneer biryanis for the office | 1/1 |
| #7 a vegetarian dinner without dairy under 350 | 5/5 |
| #13 a dessert under 150 | 4/4 |
| #8 chicken biryani for two | 1/1 |

## Cases

| case | result | failed |
|---|---|---|
| I1 | PASS |  |
| I5 | PASS |  |
| I7 | PASS |  |
| I13 | PASS |  |
| I14 | PASS |  |
| I20 | PASS |  |
| I21 | PASS |  |
| I27 | PASS |  |
| I28 | PASS |  |
| I29 | PASS |  |
| I34 | PASS |  |
| I35 | PASS |  |
