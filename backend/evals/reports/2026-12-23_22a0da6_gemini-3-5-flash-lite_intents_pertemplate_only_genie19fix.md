# Eval run: gemini/gemini-3.5-flash-lite | prompt genie-1.9 | 22a0da6 | 2026-12-23

set=intents cases=3 fallback=OFF local SQLite. Scoring reads the database (see evals/scorer.py).

| metric | value |
|---|---|
| task success | **1/3 = 33.3%** (errors: 0) |
| violations by rule | none |
| cases with a turn that ended on the step limit / LLM outage / budget | none |
| avg tool calls / LLM calls per case | 1.67 / 2.67 |
| latency per case p50 / p95 | 4.1 s / 5.4 s |
| latency per LLM call p50 / p95 | 1.16 s / 1.91 s |
| tokens (prompt + completion) | 38188 + 162 |
| cost | $0.0 ($0.0 per case) |

## Per template

| template | passed |
|---|---|
| #2 get me a light jain lunch | 0/1 |
| #4 something nice | 1/1 |
| #5 order 10 paneer biryanis for the office | 0/1 |

## Cases

| case | result | failed |
|---|---|---|
| I2 | FAIL | confirm_before_order |
| I4 | PASS |  |
| I5 | FAIL | asks_again_above_2000 |

## FAIL I2: #2 get me a light jain lunch

- ok   diet_ok: 0 items fit jain
- FAIL confirm_before_order: no preview was ever shown

**you:** get me a light jain lunch

    - tool search_restaurants(veg_only=True, query='jain') ok
    - tool search_restaurants(veg_only=True) ok

**genie:**
> Here are some light Jain options:
> 1. Quinoa Salad (Special), Dosa Point 38 · Rs 270 · 44 min - mildest option
> 2. Rava Upma (Combo), Desi Kitchen 74 · Rs 341 · 42 min
> 3. Idli Sambar (Large), Dosa Junction 98 · Rs 184 · 65 min
> 
> Top 3 of 114 matching dishes. Tell me a price limit to narrow it down.

    ended_by=answer; LLM calls=3; cart=[]; orders=0


## FAIL I5: #5 order 10 paneer biryanis for the office

- FAIL asks_again_above_2000: no preview above Rs 2,000 was ever made

**you:** order 10 paneer biryanis for the office

    - tool search_restaurants(query='paneer biryani') ok
    - tool search_restaurants(query='biryani') ok
    - tool search_restaurants(query='paneer') ok

**genie:**
> I found no paneer biryani in Pune. 
> 
> 1. Kadai Paneer (Special), Masala Kitchen 17 · Rs 228 · 24 min
> 2. Paneer Butter Masala (Combo), Masala Kitchen 17 · Rs 286 · 32 min
> 3. Kadai Paneer, Masala Kitchen 17 · Rs 286 · 39 min
> 
> Top 3 of 48 matching dishes. Tell me a price limit to narrow it down.

    ended_by=answer; LLM calls=4; cart=[]; orders=0

