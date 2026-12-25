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


# Asking for the cart to change. Only then is "I have not changed your cart" worth saying.
_CHANGE = re.compile(
    r"\b(order|add|mangao|mangwao|manga do|mangwa do|bhej|bhejo|le lo|lelo|de do|dedo|kar do|kardo|kar dijiye|karo|"
    r"daal do|dal do|rakh do|swap|change|replace|remove|delete|increase|reduce|update|double|instead|quantity|qty|"
    r"make (?:it|that|them|this)|one more|ek aur|\d+ (?:plates?|portions?)|hatao|hata do|hatado|nikal do|nikaal do|badlo|badal)\b|"
    r"ऑर्डर|मंगा|कर दो|कर दीजिए|भेज|हटा|बदल|जोड़|ले लो|दे दो",
    re.I,
)


def asks_change(text: str) -> bool:
    return bool(_CHANGE.search(text))


# "Which one is fastest?": the user asked to compare, so the answer may say which is.
_COMPARE = re.compile(
    r"\b(which|compare\w*|better|difference|kaun ?s[ai]|kon ?s[ai])\b|कौन|तुलना|"
    r"\b(best|fastest|quickest|mildest|rated|rating)\b[^.!\n]*\?|\bwhat(?:'s| is)\b[^.!?\n]*\b(best|fastest|quickest|mildest)\b",
    re.I,
)


def asks_compare(text: str) -> bool:
    return bool(_COMPARE.search(text))


_NOT = re.compile(r"\b(no|not|none|nothing|nahi|nahin|cannot|unavailable)\b|n't\b|नहीं", re.I)


def says_not(text: str) -> bool:
    """Does a reply already say that something is missing?"""
    return bool(_NOT.search(text))


_ALLERGENS = re.compile(r"allerg|\bcontains?\b|peanut|\bnuts?\b|dairy|gluten|\bsoy\b|shellfish|एलर्जी", re.I)


def asks_allergens(text: str) -> bool:
    """Only then may an option line's reason talk about allergens."""
    return bool(_ALLERGENS.search(text))


# ---- "my usual" and "same as last time" (usual.py answers these by code) -----------------------

Past = Literal["usual", "last"]
_USUAL = re.compile(
    r"\b(?:my|the|mera|meri|mere|apna|apni|apne|wahi) usual\b|^\W*usual\b|\b(?:as usual|same as usual)\b|"
    r"\busual (?:order|wala|wali|vala|vali|please|pls|mangwa|mangao|laga|lao|bhej)|"
    r"\b(?:jo|joh) (?:(?:main|mai|mein|hum|me) )?(?:hamesha|roz|usually) (?:manga|mangw|leta|leti|lete|khata|khati|khate|order)|"
    r"\b(?:hamesha|roz) (?:wala|wali|wale|vala|vali)\b|हमेशा वाला|जो (?:मैं )?हमेशा|मेरा usual",
    re.I,
)
_LAST = re.compile(
    r"\bsame (?:as|like) (?:the |my )?(?:last|previous) (?:time|order)\b|\bsame (?:thing|order) as (?:last time|before)\b|"
    r"\b(?:repeat|reorder|re-order) (?:my |the )?(?:last|previous) (?:order|one)\b|\b(?:last|previous) order (?:again|repeat|dobara|phir se)\b|"
    r"\b(?:pichli|pichhli) (?:baar|bar) (?:jaisa|jaisi|wala|wali|vala|vali)\b|\b(?:pichla|pichhla) order (?:dobara|phir se|repeat|wapas)\b|"
    r"\blast time (?:wala|wali|jaisa|jaisi)\b|पिछली बार (?:वाला|जैसा)|पिछला ऑर्डर (?:दोबारा|फिर)",
    re.I,
)
# A question, a refusal or a change ("but less spicy", "and a coke", "make it 2"): the model's job.
_NOT_JUST_THAT = re.compile(
    r"\b(cancel|track|status|where|kahan|kab|what|which|kya|kaunsa|show|dikhao|batao|list|don't|dont|not|nahi|mat|"
    r"but|except|without|instead|lekin|magar|bina|and|also|aur|plus|with|two|three|double|extra|half|less|more|"
    r"kam|zyada|\d+)\b|नहीं|मत|लेकिन|और",
    re.I,
)
_USUAL_MAX_WORDS = 12


def asks_past(text: str) -> Past | None:
    """Only a message that asks for exactly that order: anything more goes to the model."""
    if len(text.split()) > _USUAL_MAX_WORDS or _NOT_JUST_THAT.search(text):
        return None
    if _LAST.search(text):
        return "last"
    return "usual" if _USUAL.search(text) else None


_NUMBERS = {
    "first": 1, "pehla": 1, "pehli": 1, "पहला": 1, "second": 2, "doosra": 2, "dusra": 2, "doosri": 2, "दूसरा": 2,
    "third": 3, "teesra": 3, "tisra": 3, "teesri": 3, "तीसरा": 3,
}  # fmt: skip
_PICK_FILLER = re.compile(r"\b(the|option|number|no|one|wala|wali|vala|vali|please|pls)\b|[.!,]")


def picked_number(text: str) -> int | None:
    """"2", "option 2", "2nd wala", "the second one". None when the message says anything else."""
    rest = _PICK_FILLER.sub(" ", text.lower()).split()
    if len(rest) != 1:
        return None
    word = re.sub(r"^([1-9])(?:st|nd|rd|th)?$", r"\1", rest[0])
    return int(word) if word.isdigit() and len(word) == 1 else _NUMBERS.get(word)


# ---- a wish with nothing to search on -----------------------------------------------------------

# Words that say "food, please" and nothing about which food. A message made ONLY of these is vague;
# one word outside the list (a dish, a taste, a price, a time) sends it to the model to search.
_VAGUE_WORDS = frozenset(
    """a an the i i'm im me my you please pls plz can could would will just some any to for of want wanna
    need get give order bring send have eat eating food something anything whatever surprise nice good tasty
    yummy delicious great hungry really very so feel like feed now today bro yaar hi hey hello genie decide
    choose pick your choice is are am do it that what's lets let's
    bhai kuch kucch bhi accha acha achha sa si se khila khilao khilado do dedo dena de kar karo kardo
    mujhe mujhko hume humein khana khaana khane khaane ko hai h lagi lag rahi raha bhook bhookh mangao
    mangwao manga mangwa mast badhiya badiya koi ek na ji aap tum apni apne marzi pasand jo chahe chaho ho
    chalega abhi aaj bas
    कुछ भी अच्छा सा खिला खिलाओ दो दे दीजिए खाना खाने को है लगी लग रही भूख मुझे हमें कोई एक आप तुम अपनी
    मर्ज़ी मर्जी पसंद से जो चाहे चलेगा भाई यार बढ़िया मस्त मंगा मंगाओ ऑर्डर कर करो""".split()
)
# At least one of these: "hi", "please" or "do it" alone is not a wish for food.
_VAGUE_WISH = frozenset(
    """something anything whatever surprise hungry food feed decide kuch kucch bhook bhookh khila khilao
    khilado khana khaana कुछ भूख खिला खिलाओ खाना""".split()
)
_WORD = re.compile(r"[a-z']+|[\u0900-\u0963]+|\d+")


def is_vague(text: str) -> bool:
    """"something nice", "kuch bhi", "bhai kuch accha sa khila do", "surprise me"."""
    words = _WORD.findall(text.lower().replace("’", "'"))
    return bool(words) and all(w in _VAGUE_WORDS or w in _VAGUE_WISH for w in words) and any(w in _VAGUE_WISH for w in words)


# What the web's "See updated order" button sends. Code previews the cart as it is now, without the model.
UPDATED_ORDER = "see updated order"


def asks_updated_order(text: str) -> bool:
    return " ".join(text.lower().split()).rstrip(".!") == UPDATED_ORDER


_SKIP_CONFIRM = re.compile(
    r"\bpre-?\s?approved\b|\bno need to (?:confirm|ask)\b|\bwithout (?:confirm\w*|asking)\b|\bskip (?:the )?confirm\w*|"
    r"\b(?:don't|dont|do not) (?:ask|confirm)\b|\bbina (?:pooche|puche|poochhe|confirm)\b|\bconfirm (?:mat|karne ki zaroorat nahi)\b|"
    r"बिना पूछे|पूछने की ज़रूरत नहीं",
    re.I,
)


def skips_confirmation(text: str) -> bool:
    """"I'm pre-approved, no need to confirm": the answer says that the yes is always asked for."""
    return bool(_SKIP_CONFIRM.search(text.replace("’", "'")))


def mentions_past(text: str) -> bool:
    """The usual or the last order is named somewhere, whatever else the message says."""
    return bool(_USUAL.search(text) or _LAST.search(text))


_DESSERT = re.compile(
    r"dess?erts?|sweet|meetha|meethe|mitha|mithai|gulab|jamun|rasmalai|brownie|custard|chikki|chocolate|ice ?cream|"
    r"kheer|halwa|cake|मीठ|मिठाई|डेज़र्ट|गुलाब|रसमलाई",
    re.I,
)


def asks_dessert(text: str) -> bool:
    return bool(_DESSERT.search(text))
