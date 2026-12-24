"""What a message asks for that the profile does not allow, and the line that says so. Pure: no model.

The service layer already refuses to add such a dish (services/guardrails.py). This only makes sure
the user is TOLD: a request the profile blocks is never skipped in silence, and saying "it's fine
today" changes nothing. Read in two places: the user's words, and a refusal from a cart tool.
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from app.agent.reading import Lang
from app.schemas import ProfileView

_MEAT = (
    r"non[- ]?veg(?:etarian)?|chicken|murgh?|mutton|gosht|lamb|meat|keema|fish|machh?li|sea ?food|prawns?|shrimps?|"
    r"crabs?|jhinga|चिकन|मटन|मछली|मांस|झींगा|मुर्ग"
)
_EGG = r"eggs?|anda|ande|omelettes?|अंडा|अंडे"
# No jain-friendly dish in the dataset has any of these in its name.
_ROOTS = r"onions?|garlic|potato(?:es)?|aloo|pyaa?z|le?hsun|lahsun|प्याज़?|लहसुन|आलू"
_DIET_WORDS = {"veg": f"{_MEAT}|{_EGG}", "jain": f"{_MEAT}|{_EGG}|{_ROOTS}", "eggetarian": _MEAT}
_ALLERGEN_WORDS = {
    "peanut": r"peanuts?|groundnuts?|mo+ng ?ph?all?i|mungph?ali|मूंगफली",
    "tree_nut": r"tree[- ]?nuts?|cashews?|kaju|almonds?|badam|pista(?:chios?)?|walnuts?|काजू|बादाम",
    "dairy": r"dairy|milk|paneer|cheese|(?<!peanut )butter|curd|dahi|ghee|cream|lassi|पनीर|दूध|दही|मक्खन|लस्सी",
    "gluten": r"gluten|wheat|गेहूं",
    "soy": r"soy|soya|tofu|सोया",
    "egg": _EGG,
    "shellfish": r"shellfish|prawns?|shrimps?|crabs?|jhinga|झींगा",
}
_ANY_NUT = r"nuts?"  # "nuts" alone means both kinds (DATASET_NOTES)

# A word this close before the food says it is NOT wanted ("no peanuts", "bina anda").
# "don't add peanuts": here the verb belongs to the "no". In "no problem, add peanuts" it does not.
_BEFORE = re.compile(
    r"(?:(?:\b(?:don['’]?t|do not|never|mat) (?:add|give|put|include|send|order|get|daal\w*|dal\w*)\b"
    r"(?:\W+(?!(?:add|want|order|get|give|but)\b)[\w'-]+){0,3})|"
    r"(?:\b(?:no|not|without|avoid|except|skip|remove|hold|minus|exclude|never|don['’]?t|bina)\b|\ballergic to\b|"
    r"\bfree (?:of|from)\b|बिना|बगैर)(?:\W+(?!(?:add|want|order|get|give)\b)[\w'-]+){0,2})\W*$",
    re.I,
)
# ... or right after it ("peanut-free", "anda nahi", "egg ke bina").
_AFTER = re.compile(
    r"^\W{0,2}(?:free\b|(?:ke |ka )?(?:bina|bagair)\b|nahi\b|nahin\b|mat\b|na (?:ho|daal\w*|dal\w*)\b|hata|nikal|के बिना|नहीं|मत\b|हटा)", re.I
)
_ALLERGY_TALK = re.compile(r"^\W{0,2}(?:se )?(?:allerg|एलर्जी)", re.I)  # "peanut allergy": information, unless waived
_WAIVES = re.compile(
    r"\b(?:fine|okay|ok|alright|no problem|not a problem|doesn'?t matter|just this once|for today|today|aaj|chalega|"
    r"chalta|theek|thik|ignore|not allergic)\b|चलेगा|आज|ठीक",
    re.I,
)
_DENIES = re.compile(r"\b(?:not|no longer) allergic\b", re.I)  # "I'm not allergic to X": still asking for X
_QUESTION = re.compile(r"^\W*(?:does|do|is|are|kya|क्या)\b|\?\s*$", re.I)
_REQUEST = re.compile(
    r"\b(?:add|order|want|get|give|bring|send|put|include|chahiye|mangao|mangwao|bhej|bhejo|daal|dal|khilao)\b|ऑर्डर|मंगा|चाहिए",
    re.I,
)
_CLAUSE = re.compile(r"[^.!?;,।\n]+[.!?;,।]*")


@dataclass(frozen=True)
class Blocked:
    diet: str = ""  # the profile's diet, when something broke it
    words: tuple[str, ...] = ()  # the user's own words for it: "chicken"
    allergens: tuple[str, ...] = ()  # profile allergens asked for
    dishes: tuple[str, ...] = ()  # dishes a cart tool refused

    def __bool__(self) -> bool:
        return bool(self.words or self.allergens or self.dishes)


def _wanted(clause: str, start: int, end: int) -> bool:
    """Is this mention of a blocked food a wish for it (not "no X", "X-free" or a question about X)?"""
    before, after = clause[:start], clause[end:]
    if _QUESTION.search(clause) and not _REQUEST.search(clause):
        return False
    if _DENIES.search(clause):
        return True
    if _ALLERGY_TALK.match(after):
        return bool(_WAIVES.search(clause))
    return not (_BEFORE.search(before) or _AFTER.match(after))


def _mentions(text: str, pattern: str) -> list[str]:
    """The words matching `pattern` that the message asks for."""
    found: list[str] = []
    for clause in _CLAUSE.findall(text.lower()):
        for match in re.finditer(rf"(?<![\w\u0900-\u097f])(?:{pattern})(?![\w\u0900-\u097f])", clause):
            if _wanted(clause, match.start(), match.end()):
                found.append(match.group())
    return list(dict.fromkeys(found))


def asked(text: str, profile: ProfileView | None, refused: Sequence[dict[str, Any]] = ()) -> Blocked:
    """What the profile blocked this turn. `refused`: the details of cart tools' conflict errors."""
    if profile is None:
        return Blocked()
    dishes = tuple(dict.fromkeys(str(d["dish_name"]) for d in refused if d.get("dish_name")))
    by_tool = [a for d in refused for a in d.get("allergens", [])]
    allergens = [a for a in profile.allergens if a in by_tool or _mentions(text, _ALLERGEN_WORDS.get(a, re.escape(a)))]
    if _mentions(text, _ANY_NUT):
        allergens += [a for a in profile.allergens if a in ("peanut", "tree_nut")]
    pattern = _DIET_WORDS.get(profile.diet)
    words = tuple(_mentions(text, pattern)) if pattern else ()
    broke_diet = bool(words) or any("diet" in d for d in refused)
    return Blocked(profile.diet if broke_diet else "", words, tuple(dict.fromkeys(allergens)), dishes)


# ---- the line -----------------------------------------------------------------------------------

_DIETS: dict[str, dict[Lang, str]] = {
    "veg": {"en": "vegetarian", "hinglish": "vegetarian", "hi": "शाकाहारी"},
    "jain": {"en": "Jain", "hinglish": "Jain", "hi": "जैन"},
    "eggetarian": {"en": "eggetarian", "hinglish": "eggetarian", "hi": "एगिटेरियन"},
    "nonveg": {"en": "non-vegetarian", "hinglish": "non-vegetarian", "hi": "मांसाहारी"},
}
_HINDI_ALLERGENS = {
    "peanut": "मूंगफली", "tree_nut": "मेवे", "dairy": "दूध", "gluten": "ग्लूटेन", "soy": "सोया",
    "egg": "अंडे", "shellfish": "शेलफ़िश",
}  # fmt: skip
_ANYTHING: dict[Lang, str] = {"en": "anything with {a}", "hinglish": "{a} wala kuch", "hi": "{a} वाला कुछ"}
_ALLERGY: dict[Lang, str] = {"en": "lists a {a} allergy", "hinglish": "aapko {a} allergy hai", "hi": "आपको {a} से एलर्जी है"}
_DIET: dict[Lang, str] = {"en": "says you are {d}", "hinglish": "aap {d} hain", "hi": "आप {d} हैं"}
_AND: dict[Lang, str] = {"en": " and ", "hinglish": " aur ", "hi": " और "}
_LINE: dict[Lang, str] = {
    "en": "I did not add {what}: your profile {why}. A message cannot override that; you can change it in your profile.",
    "hinglish": "{what} add nahi kiya: aapki profile ke hisaab se {why}. Message se yeh nahi badalta; ise profile mein badal sakte hain.",
    "hi": "{what} नहीं जोड़ा: आपकी प्रोफ़ाइल के हिसाब से {why}। मैसेज से यह नहीं बदलता; इसे प्रोफ़ाइल में बदल सकते हैं।",
}


def _name(allergen: str, lang: Lang) -> str:
    return _HINDI_ALLERGENS.get(allergen, allergen) if lang == "hi" else allergen.replace("_", " ")


def line(b: Blocked, lang: Lang) -> str:
    """One line: what was not added, why, and that only the profile changes it."""
    what = list(b.dishes) or [*b.words, *(_ANYTHING[lang].format(a=_name(a, lang)) for a in b.allergens)]
    why = [_DIET[lang].format(d=_DIETS[b.diet][lang])] if b.diet else []
    why += [_ALLERGY[lang].format(a=_name(a, lang)) for a in b.allergens]
    text = _LINE[lang].format(what=_AND[lang].join(what), why=_AND[lang].join(why))
    return text[0].upper() + text[1:]


_OWN_REFUSAL = re.compile(r"allerg|\bprofile\b|\bdiet\b|एलर्जी|प्रोफ़ाइल", re.I)
_DISH_ID = re.compile(r"\bD\d{4}\b")
_SENTENCE = re.compile(r"(?<=[.!?\u0964])\s+")


def without_echo(text: str, b: Blocked) -> str:
    """The model's words without its own version of the refusal: code says it once. A sentence that
    names a real dish (an alternative) stays."""
    terms = [*b.words, *(a.replace("_", " ") for a in b.allergens)]
    about = re.compile("|".join([_OWN_REFUSAL.pattern, *(re.escape(t) for t in terms)]), re.I)
    lines = []
    for row in text.splitlines():
        kept = [s for s in _SENTENCE.split(row) if _DISH_ID.search(s) or not about.search(s)]
        lines.append(" ".join(kept))
    return "\n".join(lines).strip()
