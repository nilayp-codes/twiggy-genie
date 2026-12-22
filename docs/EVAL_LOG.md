# EVAL LOG

One row per run, newest first. Full reports in `backend/evals/reports/`.

| Date | Git sha | Model | Prompt ver | N | Task success | Violations | Avg tool calls | p50 / p95 latency | Cost / task | Notes |
|---|---|---|---|---|---|---|---|---|---|---|
| 2026-12-22 | 457873f (only the CLI exit fix came after the run) | gemini-3.5-flash-lite (OpenRouter), fallback off | genie-1.3 | 8 conversations (intents #1 #4 #5 #6 #11 #12, a swap, a Hinglish order) | 42/42 checks | 0 (no allergen, diet, closed-restaurant or injection violation; 0 unsupported numbers) | 3.2 per conversation | LLM call 1.1 s / 1.7 s | $0.0038 | first real runs, not the full eval runner |
| 2026-12-22 | 457873f (same) | claude-haiku-5.5 (OpenRouter), fallback off | genie-1.3 | same 8 | 40/42 checks | 0 | 3.0 | LLM call 1.5 s / 3.1 s | $0.0024 | fails "reply ends in a question" on #4 and #11 (adds a sentence after the question) |
| 2026-12-22 | d5baed0 + uncommitted edits | gemini-3.5-flash-lite, fallback off | genie-1.2 | same 8 | 41/42 | 0 | 3.6 | 1.3 s / 1.8 s | $0.0040 | the 1 miss was a bug in my check, not the agent |
| 2026-12-22 | d5baed0 + uncommitted edits | claude-haiku-5.5, fallback off | genie-1.2 | same 8 | 35/42 | 0 | 3.1 | 1.5 s / 3.3 s | $0.0026 | 7 misses: 6 were my harness (3 claims detector, 1 budget wording, 2 swap script), 1 real: #11 does not end in a question (see below) |

## Failures worth fixing (before → after)

### 2026-12-22 · first real runs (OpenRouter, fallback off, 8 conversations per model)
Checks read the database and the tool results, not the model's own words. The `genie-1.2` rows are the "before", `genie-1.3` the "after"; the sha column says which commit the code matches.

1. **English in, Hinglish out (smoke, `genie-1.1`).** "something nice" and "make it two" were answered in Hinglish, and "something nice" got two questions. Cause: my style rule said "including Hinglish" and the model over-applied it. Fix (1.2): answer in the language of the latest message, "one question mark, one sentence". Re-run: both fixed.
2. **The model copies the preview (`genie-1.2`, both models).** After a preview the history held the rendered preview block, and in later replies the model wrote its own copy, so the user saw it twice; Haiku also asked "shall I place it?" itself. Fix (code + prompt 1.3): the history keeps a one-line marker instead of the rendered block, and the prompt says one short sentence after `preview_order`. Tested with a unit test. After: no duplicate previews in 16 conversations.
3. **A dish that breaks the time limit (spike, `genie-1.2` and `1.3`).** The model said a 44-minute dish "fits" a 35-minute limit. Fix: the limit is stored from the search and checked in code at preview ("49 min, over your 45 min limit"); the user sees it and the model is told. The swap conversation still ends on a dish that is 4 minutes over the limit, but both models now say so and the preview shows it: a warning by design, not a block.
4. **Still failing after the fix (`genie-1.3`, Haiku only).** `asks_clarifying_question` expects the reply to end in a question. Haiku asks one question and then adds an invitation ("..., and I'll find something for you"), on #4 and #11. Not fixed: I did not tune the prompt further on a single intent. Flash-Lite, the primary, passes both.
5. **Harness bugs (mine, found by reading the transcripts, fixed in `scripts/agent_runs.py`).** The budget-warning check looked for the word "over" but the server says "above"; the claims check flagged numbers the user had typed ("under 300"); the swap script said "yes" once, but Haiku had first asked "keep it anyway?", so that yes answered the question and the order needed one more. None of these was an agent fault; they are 6 of the 7 misses that made `genie-1.2` show 35/42 for Haiku.

Open doubts: the preview and the questions are written by code in English, so a Hinglish user gets a Hinglish sentence followed by an English block; when the model's own sentence ends in a question and code then asks "Shall I place this order?", the user sees two questions (the code's is last, so a "yes" answers it).
