"""Conversations in the database: the busy marker, the saved state and the displayable messages.

Every function is one transaction. Another user's conversation id looks exactly like an unknown one.
"""

import secrets
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import or_, select, update
from sqlalchemy.orm import Session

from app.agent import gate
from app.agent.state import ConversationState
from app.clock import as_utc, utcnow
from app.errors import DomainError, ErrorCode
from app.models import Conversation, Message
from app.schemas import ConversationDetail, ConversationSummary, MessageView, OptionView, QuickReply, ToolTrace

BUSY_STALE = timedelta(minutes=3)  # a marker older than this belonged to a server that died
TITLE_CHARS = 80
LIST_LIMIT = 50


@dataclass
class TurnStart:
    conversation_id: str
    state: ConversationState  # as it was before this message
    busy_token: str


@dataclass
class Reply:
    """What a finished turn shows: saved as the assistant's message."""

    text: str
    tools: list[ToolTrace]
    preview: dict[str, Any] | None = None
    confirm_total: int | None = None  # the second question above Rs 2,000 was asked
    options: list[OptionView] = field(default_factory=list)
    quick: list[QuickReply] = field(default_factory=list)

    def card(self) -> dict[str, Any] | None:
        """What the `preview` column holds: the preview card or the amount the buttons confirm, and the
        options and quick replies. One JSON column, because the live database has no migrations."""
        card: dict[str, Any] = {"confirm_total": self.confirm_total} if self.confirm_total is not None else dict(self.preview or {})
        for name, rows in (("options", self.options), ("quick", self.quick)):
            if rows:
                card[name] = [row.model_dump(mode="json") for row in rows]
        return card or None


def _not_found() -> DomainError:
    return DomainError(ErrorCode.CONVERSATION_NOT_FOUND, "No such conversation.")


def _owned(db: Session, user_id: str, conversation_id: str) -> Conversation:
    found = db.scalar(select(Conversation).where(Conversation.id == conversation_id, Conversation.user_id == user_id))
    if found is None:
        raise _not_found()
    return found


def _is_busy(conv: Conversation, now: datetime) -> bool:
    return conv.busy_at is not None and as_utc(conv.busy_at) >= now - BUSY_STALE


def _take_marker(db: Session, user_id: str, conversation_id: str, token: str, now: datetime) -> None:
    # One UPDATE with the condition in its WHERE: of two requests at once, only one can match the row.
    result = db.execute(
        update(Conversation)
        .where(
            Conversation.id == conversation_id,
            Conversation.user_id == user_id,
            or_(Conversation.busy_at.is_(None), Conversation.busy_at < now - BUSY_STALE),
        )
        .values(busy_at=now, busy_token=token)
        .execution_options(synchronize_session=False)
    )
    if result.rowcount != 1:  # type: ignore[attr-defined]
        db.rollback()
        _owned(db, user_id, conversation_id)  # 404 if it is not the user's; otherwise it is busy
        raise DomainError(ErrorCode.CONVERSATION_BUSY, "Genie is still answering your last message.")


def _before_the_turn(state: ConversationState, message: str, now: datetime) -> ConversationState:
    """The state to store BEFORE the turn runs. If this message is not a yes to the open question, that
    question is closed now: should the turn crash or fail to save, a later "yes" cannot confirm it."""
    probe = state.model_copy(deep=True)
    probe.turn += 1
    decision = gate.decide(probe, message, now)
    if not decision.drop_pending and decision.kind not in ("decline_order", "decline_cancel"):
        return state
    closed = state.model_copy(deep=True)
    closed.forget_open_questions()
    return closed


def begin_turn(db: Session, user_id: str, conversation_id: str | None, message: str) -> TurnStart:
    """Take the busy marker (creating the conversation if needed) and save the user's message."""
    now = utcnow()
    token = secrets.token_hex(16)
    if conversation_id is None:
        conv = Conversation(user_id=user_id, title=message[:TITLE_CHARS], busy_at=now, busy_token=token)
        db.add(conv)
        db.flush()
    else:
        _take_marker(db, user_id, conversation_id, token, now)
        conv = _owned(db, user_id, conversation_id)  # read AFTER the marker: no other turn can change it now
    state = ConversationState.model_validate(conv.state or {})
    conv.state = _before_the_turn(state, message, now).model_dump(mode="json")
    conv.updated_at = now
    db.add(Message(conversation_id=conv.id, role="user", text=message))
    db.commit()
    return TurnStart(conversation_id=conv.id, state=state, busy_token=token)


def finish_turn(db: Session, turn: TurnStart, state: ConversationState | None, reply: Reply) -> None:
    """Save the reply and, if the turn completed, the new state. Only the holder of the marker may write
    the state: a turn that outlived its marker must not overwrite a newer one."""
    values: dict[str, Any] = {"updated_at": utcnow()}
    if state is not None:
        values["state"] = state.model_dump(mode="json")
    db.execute(
        update(Conversation)
        .where(Conversation.id == turn.conversation_id, Conversation.busy_token == turn.busy_token)
        .values(**values)
        .execution_options(synchronize_session=False)
    )
    db.add(
        Message(
            conversation_id=turn.conversation_id, role="assistant", text=reply.text,
            tools=[t.model_dump(mode="json") for t in reply.tools], preview=reply.card(),
        )  # fmt: skip
    )
    db.commit()


def release(db: Session, turn: TurnStart) -> None:
    db.execute(
        update(Conversation)
        .where(Conversation.id == turn.conversation_id, Conversation.busy_token == turn.busy_token)
        .values(busy_at=None, busy_token=None)
        .execution_options(synchronize_session=False)
    )
    db.commit()


def _summary(conv: Conversation, now: datetime) -> ConversationSummary:
    return ConversationSummary(id=conv.id, title=conv.title, updated_at=as_utc(conv.updated_at), busy=_is_busy(conv, now))


def list_conversations(db: Session, user_id: str) -> list[ConversationSummary]:
    rows = db.scalars(
        select(Conversation)
        .where(Conversation.user_id == user_id)
        .order_by(Conversation.updated_at.desc())
        .limit(LIST_LIMIT)
    )
    now = utcnow()
    return [_summary(c, now) for c in rows]


def get_conversation(db: Session, user_id: str, conversation_id: str) -> ConversationDetail:
    """The displayable messages only. The agent state is never returned."""
    conv = _owned(db, user_id, conversation_id)
    rows = db.scalars(select(Message).where(Message.conversation_id == conv.id).order_by(Message.id))
    messages = [_message_view(m) for m in rows]
    lang = (conv.state or {}).get("lang", "en")  # with the price limit, the only agent state that goes out
    price_limit = ((conv.state or {}).get("limits") or {}).get("max_price")
    return ConversationDetail(**_summary(conv, utcnow()).model_dump(), messages=messages, lang=lang, price_limit=price_limit)


def _message_view(m: Message) -> MessageView:
    card = dict(m.preview or {})
    extras = {name: card.pop(name, []) for name in ("options", "quick")}
    confirm = card.pop("confirm_total", None)
    return MessageView(
        id=m.id, role=m.role, text=m.text, preview=card or None, confirm_total=confirm, **extras,
        created_at=as_utc(m.created_at), tools=[ToolTrace.model_validate(t) for t in m.tools],
    )  # fmt: skip
