"""Checks on what the model writes, against what the tools returned (D-25).

The model may only offer dishes a tool returned in this conversation. Two things are checked in code
on its final text, because the prompt alone did not hold (a model offered "chicken fried rice" that no
menu has):
  * a dish id (D1234) that no tool returned;
  * an offer ("try ...", "instead", "how about") that names no dish a tool returned.
Both get ONE rewrite request per turn (loop.py). If the rewrite is still wrong, the offending
sentences are cut out, so a made-up dish never reaches the user.
"""

import re
from dataclasses import dataclass, field
from typing import Any

from app.agent.render import SENTENCE_END

DISH_ID = re.compile(r"\bD\d{4}\b")
# Words that offer something. Kept in step with the eval scorer (evals/scorer.py OFFER).
OFFER = re.compile(
    r"\b(would you like to try|why not try|how about|you (could|can|might) try|try (the|a|an|some|our|this|these|another|something)\b|"
    r"i (can|could) (offer|suggest|recommend)|i (suggest|recommend)|as an alternative|alternatively|such as|something like)",
    re.I,
)
VARIANT_SUFFIX = re.compile(r"\s*\([^)]*\)\s*$")  # "Kadai Paneer (Large)" -> "Kadai Paneer"
SHORT_REPLIES = frozenset({"ok", "no", "hi"})  # short but real; anything else under 3 letters ("js", "") is garbage
NOTE_HEAD = "[System note, not from the user] "  # our rewrite request, sent as a user message
NO_MATCH_TEXT = "I could not find a suitable match for that. Tell me what you would like and I will look again."


@dataclass(frozen=True)
class Problem:
    unknown_ids: frozenset[str] = field(default_factory=frozenset)
    vague_offer: bool = False  # offers something but names no real dish
    degenerate: bool = False  # empty, or not a sentence ("js")

    def __bool__(self) -> bool:
        return bool(self.unknown_ids) or self.vague_offer or self.degenerate


def dish_names_in(data: Any) -> set[str]:
    """Lower-case names (without "(Large)") of every dish in a tool result: any dict with a name and a price."""
    found: set[str] = set()
    if isinstance(data, dict):
        if isinstance(data.get("name"), str) and "price" in data:
            found.add(VARIANT_SUFFIX.sub("", data["name"]).strip().lower())
        for value in data.values():
            found |= dish_names_in(value)
    elif isinstance(data, list):
        for item in data:
            found |= dish_names_in(item)
    return found


def names_a_known_dish(text: str, seen_ids: set[str], seen_names: set[str]) -> bool:
    low = text.lower()
    return bool(set(DISH_ID.findall(text)) & seen_ids) or any(len(n) >= 4 and n in low for n in seen_names)


def check(text: str, seen_ids: set[str], seen_names: set[str], *, expect_text: bool) -> Problem:
    """`expect_text`: nothing else will be shown to the user this turn, so an empty reply is a failure."""
    unknown = frozenset(set(DISH_ID.findall(text)) - seen_ids)
    vague = bool(OFFER.search(text)) and not names_a_known_dish(text, seen_ids, seen_names)
    letters = re.sub(r"\W", "", text).lower()
    degenerate = expect_text and len(letters) < 3 and letters not in SHORT_REPLIES
    return Problem(unknown, vague, degenerate)


def correction_note(p: Problem) -> str:
    if p.unknown_ids:
        return NOTE_HEAD + (
            f"Your reply named dish id(s) {', '.join(sorted(p.unknown_ids))} that no tool returned in this "
            "conversation. Offer only dishes a tool returned: search again, or leave them out. Write your reply again."
        )
    if p.vague_offer:
        return NOTE_HEAD + (
            "Your reply offers or suggests something but names no dish that a tool returned. Search for real "
            "dishes and name one to three of them with their ids, or make no offer. Write your reply again."
        )
    return NOTE_HEAD + "Your reply was empty or not a sentence. Answer the user in one or two full sentences."


def drop_sentences(text: str, drop: re.Pattern[str]) -> str:
    """The text without every sentence that matches `drop`."""
    lines = []
    for line in text.splitlines():
        lines.append(" ".join(s for s in SENTENCE_END.split(line) if not drop.search(s)))
    return "\n".join(lines).strip()


def repair(text: str, p: Problem) -> str:
    """The reply with the offending sentences cut out (used when the one rewrite did not fix it)."""
    if p.degenerate:
        return NO_MATCH_TEXT
    if p.unknown_ids:
        text = drop_sentences(text, re.compile("|".join(sorted(p.unknown_ids))))
    if p.vague_offer:
        text = drop_sentences(text, OFFER)
    return text or NO_MATCH_TEXT
