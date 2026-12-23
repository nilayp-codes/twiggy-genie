"""How much of the conversation the model is sent (D-31).

The saved history keeps everything; only the copy sent to the model is cut. It is cut by whole turns,
oldest first, so a tool call is never separated from its result, and the current turn always goes.
"""

import json
from typing import Any

from app.agent.grounding import NOTE_HEAD

# Characters of JSON (roughly 20,000 tokens). The largest conversation in the saved eval runs has about
# 15,000 characters of text and tool results, so no eval case gets near this.
MAX_HISTORY_CHARS = 80_000


def _starts_turn(message: dict[str, Any]) -> bool:
    """A user message, except the code's own rewrite request, which belongs to the turn it is in."""
    return message.get("role") == "user" and not str(message.get("content", "")).startswith(NOTE_HEAD)


def recent(messages: list[dict[str, Any]], max_chars: int) -> list[dict[str, Any]]:
    """The newest whole turns that fit in `max_chars`; the last turn even if it does not fit."""
    starts = [i for i, m in enumerate(messages) if _starts_turn(m)]
    if not starts:
        return messages
    sizes = [len(json.dumps(m, ensure_ascii=False)) for m in messages]
    for start in starts:  # oldest first: the first one that fits keeps the most
        if sum(sizes[start:]) <= max_chars:
            return messages[start:]
    return messages[starts[-1] :]
