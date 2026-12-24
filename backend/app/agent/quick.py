"""The quick replies under a reply: which ones, chosen by code from what the tools returned. Pure.

A button only appears when the facts show it leads somewhere: a dish that fits is already known, and
the limit is tighter than what the user has. Each one sends an ordinary chat message.
"""

from app.agent.reading import Lang
from app.agent.state import ConversationState, SeenDish
from app.schemas import QuickReply

MAX_QUICK = 4
PRICE_STEP = 50
TIME_STEP = 5
# (label, message). The messages name the limit, so nothing is left to guess.
_WORDS: dict[str, dict[Lang, tuple[str, str]]] = {
    "price": {
        "en": ("Under ₹{n}", "Show me ones under ₹{n}"),
        "hinglish": ("₹{n} ke andar", "₹{n} ke andar wale dikhao"),
        "hi": ("₹{n} के अंदर", "₹{n} के अंदर वाले दिखाओ"),
    },
    "time": {
        "en": ("Faster", "Show me faster ones, within {n} min"),
        "hinglish": ("Jaldi wale", "Jaldi wale dikhao, {n} min ke andar"),
        "hi": ("जल्दी वाले", "जल्दी वाले दिखाओ, {n} मिनट के अंदर"),
    },
    "spice": {
        "en": ("Less spicy", "Show me less spicy ones, spice {n} or lower"),
        "hinglish": ("Kam teekha", "Kam teekha dikhao, spice {n} ya usse kam"),
        "hi": ("कम तीखा", "कम तीखा दिखाओ, तीखापन {n} या उससे कम"),
    },
    "double": {
        "en": ("Make it 2", "Make it 2"),
        "hinglish": ("2 kar do", "Isko 2 kar do"),
        "hi": ("2 कर दो", "इसे 2 कर दो"),
    },
    "other": {
        "en": ("Something else", "Show me something else"),
        "hinglish": ("Kuch aur", "Kuch aur dikhao"),
        "hi": ("कुछ और", "कुछ और दिखाओ"),
    },
}


def _reply(kind: str, lang: Lang, n: int = 0) -> QuickReply:
    label, message = _WORDS[kind][lang]
    return QuickReply(label=label.format(n=n), message=message.format(n=n))


def _price_limit(shown: list[SeenDish], pool: list[SeenDish]) -> int | None:
    """The round amount that leaves nearest to half of the search: some dishes fit it, and at least one
    on screen does not. Always below a limit already set, because every dish in the pool is within that."""
    dearest = max(d.price for d in shown)
    fits = {n: sum(d.price <= n for d in pool) for n in range(PRICE_STEP, dearest, PRICE_STEP)}
    useful = [n for n, count in fits.items() if count]
    return min(useful, key=lambda n: (abs(fits[n] - len(pool) / 2), n), default=None)


def _time_limit(shown: list[SeenDish], pool: list[SeenDish]) -> int | None:
    """The longest round wait that is shorter than every option on screen and that some dish meets."""
    fastest = min((d.eta_min for d in shown if d.eta_min), default=0)
    limit = (fastest - 1) // TIME_STEP * TIME_STEP
    return limit if any(d.eta_min and d.eta_min <= limit for d in pool) else None


def _spice_limit(shown: list[SeenDish], pool: list[SeenDish]) -> int | None:
    """One level below the mildest option on screen, if some dish is that mild."""
    levels = [d.spice_level for d in shown if d.spice_level is not None]
    limit = min(levels, default=0) - 1
    return limit if any(d.spice_level is not None and d.spice_level <= limit for d in pool) else None


def after_options(st: ConversationState, listed: list[str], pool_ids: set[str]) -> list[QuickReply]:
    """`pool_ids`: every dish the search behind these options returned."""
    shown = [st.dishes[k] for k in listed]
    pool = [st.dishes[k] for k in pool_ids if k in st.dishes]
    if not shown or not pool:
        return []
    limits = {"price": _price_limit(shown, pool), "time": _time_limit(shown, pool), "spice": _spice_limit(shown, pool)}
    return [_reply(kind, st.lang, n) for kind, n in limits.items() if n is not None][:MAX_QUICK]


def after_preview(st: ConversationState) -> list[QuickReply]:
    """"It" is only clear when the order is one of one dish."""
    out = [_reply("double", st.lang)] if list(st.cart_lines.values()) == [1] else []
    if st.dishes.keys() - st.cart_lines.keys():  # some other dish is known to exist for this user
        out.append(_reply("other", st.lang))
    return out[:MAX_QUICK]
