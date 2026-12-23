"""What code reads from the user's message: its language, "only show me", and "that one".

Pure word lists, no model. None of these can place an order: they only pick the language of the
code's own text, hold back the cart tools, or drop the model's words next to a preview.
A message with no language of its own keeps the conversation's (state.lang).
"""

import re
from typing import Literal

Lang = Literal["en", "hinglish", "hi"]

_DEVANAGARI = re.compile(r"[\u0900-\u097f]")
# Hindi words in Latin letters that are not also English words ("do", "to", "me", "hi", "the" are left out).
_HINGLISH = frozenset(
    """haan haanji nahi nahin mujhe mujhko humko chahiye chahie khaana khana khaane khane dikhao dikha
    dikhaiye dikhado kya hai hain kar karo kardo wala wali wale vala vali aur theek thik accha acha bhai
    mera meri mere kuch koi sasta sasti saste mangao mangwao bhejo bhej saare sare sab ka ke ki mein abhi
    kitna kitne kitni kaunsa konsa batao bataiye paas zyada jyada kam lekin magar isko usko yeh woh pehla
    pehle doosra dusra teesra tisra ruko mat bas chalega milega hoga rakho hatao liye wahi badal badlo
    dena dedo lunga lungi loonga lenge nikalo chahta chahti""".split()
)
# A message in Latin letters switches the conversation to English only when it reads as a sentence.
# A short edit ("make it two", "less spicy", "remove it") or a dish name says nothing about which
# language the user wants, so it keeps the one they were using. Dish names are at most 4 words.
_SENTENCE_WORDS = frozenset(
    """i im you we what which where when why how is are am do does did can could would will should
    want need have has something anything there""".split()
)
_SENTENCE_MIN_WORDS = 3  # with one of the words above
_ALWAYS_SENTENCE_WORDS = 6  # long enough to be a sentence whatever the words
_LANGUAGE_NAMES: dict[str, str] = {"hinglish": "Hinglish (Hindi in Latin letters)", "hi": "Hindi in Devanagari"}


def detect_language(text: str) -> Lang | None:
    """Devanagari is Hindi; a clearly Hindi word in Latin letters is Hinglish; an English sentence is
    English. None for anything shorter ("yes", "make it two", "paneer biryani"): keep the language."""
    if _DEVANAGARI.search(text):
        return "hi"
    words = re.findall(r"[a-z]+", text.lower())
    if any(w in _HINGLISH for w in words):
        return "hinglish"
    if "english" in words or len(words) >= _ALWAYS_SENTENCE_WORDS:
        return "en"
    return "en" if len(words) >= _SENTENCE_MIN_WORDS and _SENTENCE_WORDS.intersection(words) else None


def language_note(lang: Lang) -> str | None:
    """For the system prompt. The prompt's general rule was not enough: a Hinglish request got an English intro."""
    name = _LANGUAGE_NAMES.get(lang)
    return f"The user is writing in {name}. Write your whole reply in it, including any line before a list." if name else None


# Asking to see or to be told something.
_SHOW = re.compile(
    r"\b(dikhao|dikha do|dikhado|dikhaiye|show|list|options?|kya kya|kya hai|kya h|details?|"
    r"do you have|is there|what(?:'s| is| are| do you have))\b|\bhai\s*\?|\bmilega\s*\?|दिखाओ|दिखाइए|विकल्प|क्या है",
    re.I,
)
# Taking or changing something. Any of these and the message is not "only show".
_ACT = re.compile(
    r"\b(order|add|cart|mangao|mangwao|manga do|mangwa do|bhej|bhejo|le lo|lelo|de do|dedo|dena|kar do|kardo|karo|"
    r"book|buy|checkout|preview|bill|confirm|yes|haan|take|lunga|lungi|loonga|lenge|daal do|dal do|rakh do|"
    r"swap|change|replace|remove|delete|instead|make (?:it|that|them)|"
    r"hatao|hata do|hatado|nikal do|nikaal do|badlo|badal|ki jagah|ke badle)\b|"
    r"ऑर्डर|मंगा|कर दो|भेज|हटा|बदल|ले लो|दे दो",
    re.I,
)
# "want" and "give me" ask for a thing, except when the thing is information ("I want to see the options").
_WANT = re.compile(
    r"\b(want|give me|would like|i'd like)\b"
    r"(?!(?:\s+(?:to|the|some|more|all|a|an|your))*(?:\s+\w+)?\s+(?:see|know|check|options?|list|details?|info|menu)\b)",
    re.I,
)

# "3rd wala", "the second one", "number 2", "ye wala": the user chose. "pehle options dikhao" (first
# show me) and "koi doosra dikhao" (show another) are not choices.
_CHOICE = re.compile(
    r"\b\d{1,2}\s?(st|nd|rd|th)\b|\b\d{1,2}\s?(wala|wali|wale|vala|vali)\b|\b(number|option|no\.)\s?\d{1,2}\b|"
    r"\b(the|that) (first|second|third)\b(?!\s*\d)|\b(first|second|third) (one|option|dish|wala|wali|wale|vala|vali)\b|"
    r"(?<!koi )(?<!kuch )(?<!aur )\b(pehla|pehli|pahla|doosra|doosri|dusra|dusri|teesra|teesri|tisra)\b|"
    r"\bpehle (wala|wali|wale|vala|vali|option)\b|"
    r"\b(this|that) one\b|\b(ye|yeh|wo|woh|vo) (wala|wali|vala|vali)\b|पहला|पहली|दूसरा|दूसरी|तीसरा|तीसरी",
    re.I,
)


def is_choice(text: str) -> bool:
    return bool(_CHOICE.search(text))


def is_show_only(text: str) -> bool:
    """"Biryani options dikhao" asks to see dishes: nothing may be added to the cart or previewed.
    A choice ("I'll take option 2") or a change ("swap the second option") is never only that."""
    acts = _ACT.search(text) or _WANT.search(text) or is_choice(text)
    return bool(_SHOW.search(text)) and not acts


_DETAILS = re.compile(r"\bdetails?\b|\bmore about\b|\bke baare\b|के बारे|विवरण|जानकारी", re.I)


def asks_details(text: str) -> bool:
    """Then each option line also carries rating and spice level."""
    return bool(_DETAILS.search(text))


# Asking to be served, not only to look.
_ORDER = re.compile(r"\b(order|get me|mangao|mangwao|manga do|mangwa do|bhej|bhejo|khaana hai|khana hai)\b|मंगा|भेज|खाना है", re.I)


def wants_order(text: str) -> bool:
    return bool(_ORDER.search(text))


_NOT = re.compile(r"\b(no|not|none|nothing|nahi|nahin|cannot|unavailable)\b|n't\b|नहीं", re.I)


def says_not(text: str) -> bool:
    """Does a reply already say that something is missing?"""
    return bool(_NOT.search(text))


_ALLERGENS = re.compile(r"allerg|\bcontains?\b|peanut|\bnuts?\b|dairy|gluten|\bsoy\b|shellfish|एलर्जी", re.I)


def asks_allergens(text: str) -> bool:
    """Only then may an option line's reason talk about allergens."""
    return bool(_ALLERGENS.search(text))
