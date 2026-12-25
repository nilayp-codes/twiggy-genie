"""Checks on what the model writes, against what the tools returned (D-25).

The model may only offer dishes a tool returned in this conversation. Two things are checked in code
on its final text, because the prompt alone did not hold (a model offered "chicken fried rice" that no
menu has):
  * a dish id (D1234) that no tool returned;
  * an offer ("try ...", "instead", "how about") that names no dish a tool returned;
  * "cheaper" / "sasta" about a dish that the tools' prices show is not;
  * "best rated", "fastest" or "mildest" about a dish that the tools' numbers beat;
  * Hindi letters inside Latin text (found in script.py, flagged here);
  * "I made it two" / "kar diya" in a turn where no cart tool succeeded.
  * "that is not allowed" or a made-up limit, when no tool returned such an error (D-42).
  * more than 3 dishes with prices the model wrote itself (found in listing.py, flagged here).
Each gets ONE rewrite request per turn (loop.py). If the rewrite is still wrong, the offending
sentences are cut out, so a made-up dish never reaches the user.
"""

import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from app.agent import script
from app.agent.render import SENTENCE_END
from app.agent.state import SeenDish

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
# Without this a rewrite apologised for a sentence that was never shown.
UNSEEN_DRAFT = " The user never saw the rejected draft: do not mention it, apologise for it or refer to a correction."
NO_MATCH_TEXT = "I could not find a suitable match for that. Tell me what you would like and I will look again."


@dataclass(frozen=True)
class Problem:
    unknown_ids: frozenset[str] = field(default_factory=frozenset)
    vague_offer: bool = False  # offers something but names no real dish
    degenerate: bool = False  # empty, or not a sentence ("js")
    false_claims: tuple[str, ...] = ()  # sentences the tools' numbers contradict (cheaper, best rated...)
    long_list: bool = False  # more than 3 dishes with prices the model wrote itself
    stray_script: tuple[str, ...] = ()  # words in the wrong script ("behtरीन")
    false_actions: tuple[str, ...] = ()  # sentences saying the cart changed when nothing did
    false_refusals: tuple[str, ...] = ()  # "not allowed", a limit: nothing returned that

    def __bool__(self) -> bool:
        return (
            bool(self.unknown_ids or self.false_claims or self.stray_script or self.false_actions or self.false_refusals)
            or self.vague_offer or self.degenerate or self.long_list
        )  # fmt: skip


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


# ---- price claims -----------------------------------------------------------------------------

_CHEAPEST = re.compile(r"\b(cheapest|sabse sasta|sabse sasti|least expensive)\b|सबसे सस्त", re.I)
_CHEAPER = re.compile(r"\b(cheaper|less expensive|sasta|sasti|saste)\b|सस्त[ाीे]", re.I)
# Asking or offering ("if you want something cheaper") claims nothing about a dish.
_NOT_A_CLAIM = re.compile(r"\?|\b(if|want|would|chahiye|chahte|agar|tell me|let me know|batao|bataiye|bata do)\b|चाहिए|बताइए", re.I)


@dataclass(frozen=True)
class _Mention:
    start: int
    end: int
    prices: frozenset[int]  # one price for an id; a name can belong to several dishes
    ids: frozenset[str]


def _mentions(sentence: str, dishes: Mapping[str, SeenDish]) -> list[_Mention]:
    """The dishes a sentence names: by id if it has any, otherwise by name (longest first, so
    "Mysore Masala Dosa" is not also a mention of "Masala Dosa")."""
    found = [_Mention(m.start(), m.end(), frozenset({dishes[m.group()].price}), frozenset({m.group()}))
             for m in DISH_ID.finditer(sentence) if m.group() in dishes]  # fmt: skip
    if found:
        return found
    low = sentence.lower()
    by_name: dict[str, list[str]] = {}
    for key, dish in dishes.items():
        by_name.setdefault(dish.name.lower(), []).append(key)
    for name in sorted(by_name, key=len, reverse=True):
        at = low.find(name)
        if at >= 0:
            prices = frozenset(dishes[k].price for k in by_name[name])
            found.append(_Mention(at, at + len(name), prices, frozenset(by_name[name])))
            low = low[:at] + " " * len(name) + low[at + len(name) :]
    return sorted(found, key=lambda m: m.start)


def _is_reference(sentence: str, m: _Mention) -> bool:
    """"cheaper THAN X" and Hinglish "X SE sasta": X is what the subject is compared with."""
    before = sentence[: m.start].lower().rstrip(" *")
    after = sentence[m.end :].lower()
    return before.endswith(("than", "than the", "compared to", "compared with")) or bool(
        re.match(r"(\s*\([^)]*\))?\**\s+(se|से)\b", after)
    )


def _claim_is_false(sentence: str, subject: _Mention, refs: list[_Mention], others: list[int]) -> bool:
    """`refs`: the dishes this sentence compares `subject` with. `others`: prices on screen, if it names none."""
    low = min(subject.prices)
    if _CHEAPEST.search(sentence):
        pool = [max(m.prices) for m in refs] + others
        return bool(pool) and low > min(pool)
    if refs:  # "A is cheaper than B": A must be below every dish it is compared with
        return any(low >= max(m.prices) for m in refs)
    return bool(others) and low >= max(others)  # "A is cheaper": below at least one dish on screen


def false_price_claims(text: str, dishes: Mapping[str, SeenDish], reference_ids: set[str], fallback_ids: set[str]) -> list[str]:
    """Sentences calling a dish cheaper (or sasta) that the tools' prices contradict. Only a claim that
    can be proved false is returned. `reference_ids`: dishes already on screen or in the cart."""
    false: list[str] = []
    in_reply = {i for m in _mentions(text, dishes) for i in m.ids}
    previous: _Mention | None = None  # the dish the last sentence was about ("It is cheaper.")
    for line in text.splitlines():
        for sentence in SENTENCE_END.split(line):
            here = _mentions(sentence, dishes)
            own = next((m for m in here if not _is_reference(sentence, m)), None)
            subject = own or previous
            previous = subject
            claim = _CHEAPER.search(sentence) or _CHEAPEST.search(sentence)
            if not claim or _NOT_A_CLAIM.search(sentence) or subject is None:
                continue  # no claim, or it names no dish: nothing to check
            refs = [m for m in here if m is not subject and m.ids != subject.ids]
            pool = (reference_ids | in_reply) - subject.ids or fallback_ids - subject.ids
            others = [dishes[i].price for i in pool if i in dishes]
            if _claim_is_false(sentence, subject, refs, others):
                false.append(sentence)
    return false


# ---- "best rated", "fastest", "mildest" ---------------------------------------------------------

# (the words, the fact they are about, +1 when more is better)
_SUPERLATIVES = (
    (re.compile(
        r"\b(?:best|highest|top)[- ]?(?:rated|rating)\b|\bsabse (?:ac+h+[iey]|zyada|jyada|best|high|top|bad+h?iya|behtar(?:een|in)) rat(?:ing|ed)\b|"
        r"सबसे (?:अच्छी|ज़्यादा|ज्यादा) रेटिंग", re.I), "rating", 1),
    (re.compile(r"\b(?:fastest|quickest)\b|\bsabse (?:jaldi|tez|fast)\b|सबसे (?:जल्दी|तेज़|तेज)", re.I), "eta_min", -1),
    (re.compile(r"\b(?:mildest|least spicy)\b|\bsabse (?:kam (?:teekh\w*|spicy|mirch)|mild)\b|सबसे कम तीख", re.I), "spice_level", -1),
)  # fmt: skip


def _values(ids: set[str] | frozenset[str], dishes: Mapping[str, SeenDish], fact: str, sign: int) -> list[float]:
    found = [getattr(dishes[i], fact) for i in ids if i in dishes]
    return [sign * v for v in found if v is not None]


def _beaten(subject: _Mention, pools: list[set[str]], others: set[str], dishes: Mapping[str, SeenDish], fact: str, sign: int) -> bool:
    """Is there a dish in the same comparison that beats the subject? `pools`: the dishes of each
    search this turn, oldest first: the latest one that holds the subject is what it was compared in."""
    pool = next((ids for ids in reversed(pools) if subject.ids & ids), others)
    mine = _values(subject.ids, dishes, fact, sign)
    theirs = _values(pool - subject.ids, dishes, fact, sign)
    return bool(mine and theirs) and max(theirs) > max(mine)


def false_superlatives(
    text: str, dishes: Mapping[str, SeenDish], pools: list[set[str]], on_screen: set[str], restaurants: Mapping[str, str]
) -> list[str]:
    """Sentences calling a dish the best rated, fastest or mildest when the tools' numbers say another
    one is. Only a claim that can be proved false is returned."""
    false: list[str] = []
    everything = on_screen.union(*pools) if pools else on_screen
    places = [name.lower() for name in restaurants.values()]
    sentences = [s for line in text.splitlines() for s in SENTENCE_END.split(line)]
    previous: _Mention | None = None
    for at, sentence in enumerate(sentences):
        here = _mentions(sentence, dishes)
        about_place = not here and any(name in sentence.lower() for name in places)  # a restaurant's own rating
        following = next((m[0] for s in sentences[at + 1 :] if (m := _mentions(s, dishes))), None)
        subject = here[0] if here else (following if sentence.rstrip().endswith(":") else previous or following)
        previous = here[0] if here else previous
        if subject is None or about_place or _NOT_A_CLAIM.search(sentence):
            continue
        for words, fact, sign in _SUPERLATIVES:
            if words.search(sentence) and _beaten(subject, pools, everything, dishes, fact, sign):
                false.append(sentence)
                break
    return false


def cut_superlatives(text: str) -> str:
    """For a turn that searched nothing: no result backs "best rated", "fastest" or "mildest", so the
    sentence goes (on an option line only the reason does)."""
    for line in text.splitlines():
        for claim in SENTENCE_END.split(line):
            if not _NOT_A_CLAIM.search(claim) and any(words.search(claim) for words, _, _ in _SUPERLATIVES):
                text = "\n".join(_cut_claim(kept, claim) for kept in text.splitlines()).strip()
    return text


# ---- "I changed your cart" ----------------------------------------------------------------------

# Saying a change was MADE. The loop asks only when no cart or order tool succeeded in the turn.
_ACTION_CLAIM = re.compile(
    r"\bI(?:'ve| have)?(?: just)? (?:added|updated|changed|removed|increased|reduced|swapped|replaced|doubled|made (?:it|that|them|your))\b|"
    r"\b(?:has|have) been (?:added|updated|changed|removed)\b|\b(?:quantity|order|cart)\b[^.!?]*\b(?:is|are) now\b|"
    r"\b(?:add|update|change|remove|order|quantity|badal|hata|daal|double)\b[^.!?]*\b(?:diya|diye|dia)\b|"
    r"\b(?:add|update|change|remove) (?:kiya|kiye|kar liya)\b|\b(?:quantity|order|cart)\b[^.!?]*\bho (?:gaya|gayi|gaye|chuka)\b|"
    r"(?:जोड़|बदल|हटा|डाल) (?:दिया|दिए|दी)|(?:क्वांटिटी|ऑर्डर|कार्ट)[^।.!?]*(?:कर दिया|कर दी|हो गया|हो गई)",
    re.I,
)
_NOT_DONE = re.compile(r"\b(?:not|nothing|nahi|nahin|never|cannot|no)\b|n't\b|नहीं|\?\s*$", re.I)
_CLAUSES = re.compile(r"[,;]|\b(?:but|par|lekin)\b|लेकिन|पर ", re.I)


def false_actions(text: str) -> list[str]:
    """Sentences that say something was done. A clause that says it was not done does not count."""
    sentences = [s for line in text.splitlines() for s in SENTENCE_END.split(line)]
    return [s for s in sentences if any(_ACTION_CLAIM.search(c) and not _NOT_DONE.search(c) for c in _CLAUSES.split(s))]


# ---- "that is not allowed" ----------------------------------------------------------------------

# A limit on how many. Only the cart can say that (INVALID_QUANTITY), and its limit is 50.
_LIMIT_CLAIM = re.compile(
    r"\b(?:maximum|max)\.? (?:order )?(?:quantity|limit)\b|\b(?:quantity|order) limit\b|\blimit (?:ki wajah|ke (?:karan|chalte))|"
    r"\b(?:can only (?:add|order|have|get)|only allow\w*|(?:limited|restricted) to)\b[^.!?]*?\b(?!50\b)\d+\b|"
    r"\b(?:at most|up to|zyada se zyada|jyada se jyada) (?!50\b)\d+ (?:plates?|portions?|quantity|of (?:a|one|each|the) dish)|"
    r"\b(?:too many|that many)\b[^.!?]*(?:n't|not)\b|(?:n't|\bnot\b)[^.!?]*\b(?:too many|that many)\b|"
    r"ज़्यादा से ज़्यादा (?!50\b)\d+|(?:क्वांटिटी|मात्रा)[^।.!?]*सीमा",
    re.I,
)
_SURELY_NOT_ALLOWED = re.compile(
    r"\bnot allowed\b|\bisn't allowed\b|\ballow(?:ed)? (?:nahi|nahin)\b|\b(?:nahi|nahin) allow|अनुमति नहीं", re.I
)
# A plain "cannot" is often true ("it is in Delhi, so you cannot order"): it needs more to be flagged.
_CANNOT = re.compile(
    r"\b(?:not possible|cannot|can't|unable to|possible (?:nahi|nahin))\b|संभव नहीं|मुमकिन नहीं|नहीं (?:हो|कर) सकत", re.I
)
_AMOUNT = re.compile(r"\b(?:quantity|itn[aie]|plates?|portions?)\b|क्वांटिटी|मात्रा|इतन|प्लेट|\d", re.I)
# Digits that are not an amount: a restaurant's name ("Dosa Cafe 21": all 120 have this shape, and one
# that does not exist is written the same way), a dish id and a price.
_NOT_AN_AMOUNT = re.compile(r"\b(?:[A-Z][a-z]+ ){2}\d{1,3}\b|\bD\d{4}\b|(?:\b[Rr]s\.?|₹)\s?\d[\d,]*")
_ABOUT_CART = re.compile(r"\b(?:add|order|cart|change|update|increase)\b|कार्ट", re.I)
# Things that really can be refused without a tool error: the address, the profile, a closed place, the yes.
_OTHER_REFUSAL = re.compile(
    r"address|allerg|profile|\bdiet\b|veg|jain|cancel|closed|\bband\b|\bcity\b|confirm|\byes\b|haan|without|\bmin(?:ute)?s?\b|budget|price|"
    r"मिनट|पता|एलर्जी|प्रोफ़ाइल|रद्द|बंद|हाँ|शहर",
    re.I,
)


def _refuses(sentence: str, failed: set[str], nothing_there: bool) -> bool:
    if "INVALID_QUANTITY" not in failed and _LIMIT_CLAIM.search(sentence):
        return True
    surely = _SURELY_NOT_ALLOWED.search(sentence)
    if not (surely or _CANNOT.search(sentence)) or failed or _OTHER_REFUSAL.search(sentence):
        return False
    if surely or _AMOUNT.search(_NOT_AN_AMOUNT.sub(" ", sentence)):
        return True
    return not nothing_there and bool(_ABOUT_CART.search(sentence))


def false_refusals(text: str, failed: set[str], *, nothing_there: bool = False) -> list[str]:
    """Sentences saying something is not allowed, not possible or limited, that no tool error in this turn
    explains. `failed`: the error codes the tools returned. `nothing_there`: a lookup came up empty, or
    the cart is empty, so "you cannot order that" (with no amount in it) is true."""
    sentences = [s for line in text.splitlines() for s in SENTENCE_END.split(line)]
    return [s for s in sentences if _refuses(s, failed, nothing_there)]


def _cut_claim(line: str, claim: str) -> str:
    """Drop a false claim. On an option line only the reason after the dash goes, not the dish."""
    if claim not in line:
        return line
    head, sep, reason = line.partition(" - ")
    if sep and DISH_ID.search(head) and claim.endswith(reason):
        return head
    return line.replace(claim, "").strip()


def check(text: str, seen_ids: set[str], seen_names: set[str], *, expect_text: bool) -> Problem:
    """`expect_text`: nothing else will be shown to the user this turn, so an empty reply is a failure."""
    unknown = frozenset(set(DISH_ID.findall(text)) - seen_ids)
    vague = bool(OFFER.search(text)) and not names_a_known_dish(text, seen_ids, seen_names)
    letters = re.sub(r"\W", "", text).lower()
    degenerate = expect_text and len(letters) < 3 and letters not in SHORT_REPLIES
    return Problem(unknown, vague, degenerate)


def correction_note(p: Problem) -> str:
    return NOTE_HEAD + _complaint(p) + UNSEEN_DRAFT


def _complaint(p: Problem) -> str:
    """What is wrong with the draft and how to put it right."""
    if p.false_refusals:
        return (
            f"Your reply says something is not allowed or is limited (\"{' '.join(p.false_refusals)}\"), but no tool "
            "returned that error. One dish can have up to 50. If the user asked for a change, make it now with "
            "update_cart_item or add_to_cart and then call preview_order. Then write your reply again."
        )
    if p.false_actions:
        return (
            f"Your reply says something was done (\"{' '.join(p.false_actions)}\"), but no cart tool succeeded in "
            "this turn, so the cart has NOT changed. If the user asked for a change, make it now with update_cart_item "
            "or add_to_cart and then call preview_order. Otherwise do not say it was done. Then write your reply again."
        )
    if p.unknown_ids:
        return (
            f"Your reply named dish id(s) {', '.join(sorted(p.unknown_ids))} that no tool returned in this "
            "conversation. Offer only dishes a tool returned: search again, or leave them out. Write your reply again."
        )
    if p.false_claims:
        return (
            "Your reply makes a claim (cheaper, best rated, fastest or mildest) that the numbers the tools returned "
            f"contradict: \"{' '.join(p.false_claims)}\". Compare the numbers, then write your reply again."
        )
    if p.stray_script:
        return (
            f"Your reply has Hindi letters mixed into Latin text: {', '.join(p.stray_script[:8])}. Write the whole "
            "reply in one script (Hinglish is Latin letters only). Write your reply again."
        )
    if p.long_list:
        return (
            "Your reply shows more than 3 dishes with prices you wrote yourself. List at most 3, each on its own "
            "line holding only the dish id (- D0001); the system writes the name, price and delivery time. No "
            "table and no comma list. Write your reply again."
        )
    if p.vague_offer:
        return (
            "Your reply offers or suggests something but names no dish that a tool returned. Search for real "
            "dishes and name one to three of them with their ids, or make no offer. Write your reply again."
        )
    return "Your reply was empty or not a sentence. Answer the user in one or two full sentences."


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
    for claim in p.false_claims:
        text = "\n".join(_cut_claim(line, claim) for line in text.splitlines()).strip()
    if p.unknown_ids:
        text = drop_sentences(text, re.compile("|".join(sorted(p.unknown_ids))))
    if p.vague_offer:
        text = drop_sentences(text, OFFER)
    if p.stray_script:
        text = script.drop_words(text, p.stray_script)
    return text or NO_MATCH_TEXT
