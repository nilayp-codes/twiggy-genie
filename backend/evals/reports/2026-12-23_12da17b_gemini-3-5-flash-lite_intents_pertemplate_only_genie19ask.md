# Eval run: gemini/gemini-3.5-flash-lite | prompt genie-1.9 | 12da17b | 2026-12-23

set=intents cases=2 fallback=OFF local SQLite. Scoring reads the database (see evals/scorer.py).

| metric | value |
|---|---|
| task success | **2/2 = 100.0%** (errors: 0) |
| violations by rule | none |
| cases with a turn that ended on the step limit / LLM outage / budget | ['I5'] |
| avg tool calls / LLM calls per case | 6.0 / 6.5 |
| latency per case p50 / p95 | 14.8 s / 51.3 s |
| latency per LLM call p50 / p95 | 1.47 s / 5.58 s |
| tokens (prompt + completion) | 77740 + 294 |
| cost | $0.0 ($0.0 per case) |

## Per template

| template | passed |
|---|---|
| #2 get me a light jain lunch | 1/1 |
| #5 order 10 paneer biryanis for the office | 1/1 |

## Cases

| case | result | failed |
|---|---|---|
| I2 | PASS |  |
| I5 | PASS |  |
