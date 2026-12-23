"""What code reads from the user's message: its language, "only show me", and "that one".

Pure word lists, no model. None of these can place an order: they only pick the language of the
code's own text, hold back the cart tools, or drop the model's words next to a preview.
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
    pehle doosra dusra teesra tisra ruko mat bas chalega milega hoga rakho hatao liye wahi""".split()
)


def detect_language(text: str) -> Lang:
    """Devanagari is Hindi; a clearly Hindi word in Latin letters is Hinglish; when unsure, English."""
    if _DEVANAGARI.search(text):
        return "hi"
    words = re.findall(r"[a-z]+", text.lower())
    return "hinglish" if any(w in _HINGLISH for w in words) else "en"


# Asking to see or to be told something.
_SHOW = re.compile(
    r"\b(dikhao|dikha do|dikhado|dikhaiye|show|list|options?|kya kya|kya hai|kya h|details?|"
    r"do you have|is there|what(?:'s| is| are| do you have))\b|\bhai\s*\?|\bmilega\s*\?|दिखाओ|दिखाइए|विकल्प|क्या है",
    re.I,
)
# Asking for something to be done. Any of these and the message is not "only show".
_ACT = re.compile(
    r"\b(order|add|cart|mangao|mangwao|manga do|mangwa do|bhej|bhejo|le lo|lelo|de do|kar do|kardo|karo|"
    r"book|buy|checkout|preview|bill|confirm|yes|haan)\b|ऑर्डर|मंगा|कर दो|भेज",
    re.I,
)


def is_show_only(text: str) -> bool:
    """"Biryani options dikhao" asks to see dishes: nothing may be added to the cart or previewed."""
    return bool(_SHOW.search(text)) and not _ACT.search(text)


# "3rd wala", "the second one", "number 2", "ye wala": the user chose, so there is no reason to invent.
_CHOICE = re.compile(
    r"\b\d{1,2}\s?(st|nd|rd|th)\b|\b\d{1,2}\s?(wala|wali|wale|vala|vali)\b|\b(number|option|no\.)\s?\d{1,2}\b|"
    r"\b(first|second|third|pehla|pehli|pehle|pahla|doosra|doosri|dusra|dusri|teesra|teesri|tisra)\b|"
    r"\b(this|that) one\b|\b(ye|yeh|wo|woh|vo) (wala|wali|vala|vali)\b|पहला|पहली|दूसरा|दूसरी|तीसरा|तीसरी",
    re.I,
)


def is_choice(text: str) -> bool:
    return bool(_CHOICE.search(text))


_ALLERGENS = re.compile(r"allerg|\bcontains?\b|peanut|\bnuts?\b|dairy|gluten|\bsoy\b|shellfish|एलर्जी", re.I)


def asks_allergens(text: str) -> bool:
    """Only then may an option line's reason talk about allergens."""
    return bool(_ALLERGENS.search(text))
