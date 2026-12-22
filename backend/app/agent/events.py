"""Typed events the loop reports through a callback, so the CLI, the evals and SSE share one loop.

Events carry no tokens and no confirmation ids: they can be sent to a browser as they are.
"""

from collections.abc import Awaitable, Callable
from typing import Any, Literal

from pydantic import BaseModel, Field


class ToolStart(BaseModel):
    type: Literal["tool_start"] = "tool_start"
    name: str
    args: dict[str, Any]


class ToolEnd(BaseModel):
    type: Literal["tool_end"] = "tool_end"
    name: str
    ok: bool
    ms: int
    summary: str


class PreviewShown(BaseModel):
    type: Literal["preview"] = "preview"
    preview: dict[str, Any]  # the PreviewResult without its confirmation_id
    notes: list[str] = Field(default_factory=list)  # the code's own limit warnings


class TextOut(BaseModel):
    type: Literal["text"] = "text"
    text: str


class Done(BaseModel):
    type: Literal["done"] = "done"
    ended_by: str
    llm_calls: int
    prompt_tokens: int
    completion_tokens: int
    cost_usd: float
    latency_ms: int


AgentEvent = ToolStart | ToolEnd | PreviewShown | TextOut | Done
Emit = Callable[[AgentEvent], Awaitable[None]]


async def no_emit(event: AgentEvent) -> None:
    """The default callback: drop the event."""
