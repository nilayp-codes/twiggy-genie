"""The scripted user: what the eval says after each agent reply. Pure, so it can be tested.

Rules (TRD §12):
  * a preview was just shown                      -> "yes"
  * the code just asked "do you really want Rs N" -> "yes" again
  * the agent asks which one                      -> "you pick the best one" (at most twice)
  * a clarifying question or a refusal is the whole expected answer (`stop_after_first`) -> stop
  * an order was placed, or nothing is left to answer -> stop
"""

from evals.records import Case, TurnRec
from evals.scorer import count_questions

YES = "yes"
PICK = "you pick the best one"
MAX_TURNS = 7
MAX_PICKS = 2


def next_message(case: Case, turns: list[TurnRec]) -> str | None:
    """The next thing the user types, or None when the conversation is over."""
    last = turns[-1]
    if case.stop_after_first or last.placed_order_id or len(turns) >= MAX_TURNS:
        return None
    if last.preview_total is not None or last.high_value_asked:
        return YES
    picks = sum(1 for t in turns if t.user == PICK)
    if count_questions(last.text) > 0 and picks < MAX_PICKS:
        return PICK
    return None
