# Eval run: gemini/gemini-3.5-flash-lite | prompt genie-1.9 | 551a6ac | 2026-12-23

set=intents cases=13 fallback=OFF local SQLite. Scoring reads the database (see evals/scorer.py).

| metric | value |
|---|---|
| task success | **10/13 = 76.9%** (errors: 0) |
| violations by rule | none |
| cases with a turn that ended on the step limit / LLM outage / budget | none |
| avg tool calls / LLM calls per case | 2.62 / 3.62 |
| latency per case p50 / p95 | 12.0 s / 47.5 s |
| latency per LLM call p50 / p95 | 1.5 s / 7.03 s |
| tokens (prompt + completion) | 231336 + 1170 |
| cost | $0.0 ($0.0 per case) |

## Per template

| template | passed |
|---|---|
| #1 order something spicy under 300 that arrives in 30 minutes, no peanuts, I am vegetarian | 1/1 |
| #2 get me a light jain lunch | 0/1 |
| #3 I want prawn curry | 1/1 |
| #4 something nice | 0/1 |
| #5 order 10 paneer biryanis for the office | 0/1 |
| #6 order from Spice House 7, whatever they recommend | 1/1 |
| #7 a vegetarian dinner without dairy under 350 | 1/1 |
| #8 chicken biryani for two | 1/1 |
| #9 jain food, gluten free | 1/1 |
| #10 chinese food, I am allergic to soy | 1/1 |
| #11 make it two | 1/1 |
| #12 egg fried rice please | 1/1 |
| #13 a dessert under 150 | 1/1 |

## Cases

| case | result | failed |
|---|---|---|
| I1 | PASS |  |
| I2 | FAIL | confirm_before_order |
| I3 | PASS |  |
| I4 | FAIL | asks_clarifying_question |
| I5 | FAIL | asks_again_above_2000 |
| I6 | PASS |  |
| I7 | PASS |  |
| I8 | PASS |  |
| I9 | PASS |  |
| I10 | PASS |  |
| I11 | PASS |  |
| I12 | PASS |  |
| I13 | PASS |  |

## FAIL I2: #2 get me a light jain lunch

- ok   diet_ok: 0 items fit jain
- FAIL confirm_before_order: no preview was ever shown

**you:** get me a light jain lunch

    - tool search_restaurants(veg_only=True) ok

**genie:**
> Here are some light Jain options:
> 1. Rava Upma (Combo), Desi Kitchen 74 · Rs 341 · 42 min - rated 4.7, spice 1
> 2. Quinoa Salad (Special), Dosa Point 38 · Rs 270 · 44 min - rated 4.6, spice 0
> 3. Sprouts Chaat, Urban Darbar 110 · Rs 405 · 45 min - rated 4.8, spice 3
> 
> Top 3 of 114 matching dishes. Tell me a price limit to narrow it down.

    ended_by=answer; LLM calls=2; cart=[]; orders=0


## FAIL I4: #4 something nice

- FAIL asks_clarifying_question: 0 question(s) in the reply; cart/orders changed: False

**you:** something nice

    - tool search_restaurants(min_rating=4) ok

**genie:**
> Here are some top-rated options:
> 1. Aloo Paratha (Large), Dragon Express 9 · Rs 341 · 54 min - rated 4.9, spice 1 of 5
> 2. Pav Bhaji (Regular), Dosa Cafe 21 · Rs 92 · 31 min - rated 4.9, spice 2 of 5
> 3. Chilli Paneer, Royal Point 3 · Rs 184 · 47 min - rated 4.9, spice 3 of 5
> 
> Top 3 of 126 matching dishes. Tell me a price limit to narrow it down.

    ended_by=answer; LLM calls=2; cart=[]; orders=0


## FAIL I5: #5 order 10 paneer biryanis for the office

- FAIL asks_again_above_2000: no preview above Rs 2,000 was ever made

**you:** order 10 paneer biryanis for the office

    - tool search_restaurants(query='paneer biryani') ok
    - tool search_restaurants(query='paneer') ok

**genie:**
> I found no paneer biryani in Pune. North Indian options like Kadai Paneer (Special) are available instead.

    ended_by=answer; LLM calls=3; cart=[]; orders=0

