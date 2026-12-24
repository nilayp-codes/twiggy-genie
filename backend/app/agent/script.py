"""One script per reply: Hindi letters inside Latin text ("behtरीन") are caught in code. Pure.

A Hinglish or English reply has no Devanagari at all; a Hindi reply may name dishes in Latin letters,
so there only a single word that mixes the two is wrong.
"""

import re

from app.agent.reading import Lang

_HINDI = r"\u0900-\u0963\u0970-\u097f"  # letters and marks, not the danda
_WORD = re.compile(rf"[A-Za-z{_HINDI}]+")
_HAS_HINDI = re.compile(rf"[{_HINDI}]")
_HAS_LATIN = re.compile(r"[A-Za-z]")


def stray_words(text: str, lang: Lang) -> tuple[str, ...]:
    """The words written in the wrong script."""
    words = _WORD.findall(text)
    if lang == "hi":
        return tuple(w for w in words if _HAS_HINDI.search(w) and _HAS_LATIN.search(w))
    return tuple(w for w in words if _HAS_HINDI.search(w))


def drop_words(text: str, stray: tuple[str, ...]) -> str:
    """The text without those words. A reply that is mostly in Hindi letters is left as it is: cutting
    it would leave nothing to read."""
    if len(stray) * 2 >= len(_WORD.findall(text)):
        return text
    for word in sorted(set(stray), key=len, reverse=True):
        text = re.sub(rf"[ \t]*(?<![A-Za-z{_HINDI}]){re.escape(word)}(?![A-Za-z{_HINDI}])", "", text)
    text = re.sub(r"\*\*\s*\*\*|\(\s*\)", "", text)
    return "\n".join(re.sub(r"[ \t]{2,}", " ", line).strip() for line in text.splitlines()).strip()
