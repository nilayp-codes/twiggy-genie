"""One typed domain error for every business-rule failure (TRD §7-8).

Services raise `DomainError`; the MCP layer and the agent turn it into a
structured `{code, message, details}` so a caller can act on the code.
"""

from enum import StrEnum
from typing import Any


class ErrorCode(StrEnum):
    # Guardrails (TRD §7)
    ALLERGEN_CONFLICT = "ALLERGEN_CONFLICT"
    DIET_CONFLICT = "DIET_CONFLICT"
    RESTAURANT_CLOSED = "RESTAURANT_CLOSED"
    HIGH_VALUE_NOT_CONFIRMED = "HIGH_VALUE_NOT_CONFIRMED"
    # Confirmation flow (TRD §8)
    CONFIRMATION_REQUIRED = "CONFIRMATION_REQUIRED"
    CONFIRMATION_INVALID = "CONFIRMATION_INVALID"
    CONFIRMATION_EXPIRED = "CONFIRMATION_EXPIRED"
    CONFIRMATION_USED = "CONFIRMATION_USED"
    CART_CHANGED = "CART_CHANGED"
    # Lookups. Also used for a restaurant in another city, so we don't leak what exists elsewhere.
    RESTAURANT_NOT_FOUND = "RESTAURANT_NOT_FOUND"


class DomainError(Exception):
    def __init__(self, code: ErrorCode, message: str, details: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.details: dict[str, Any] = details or {}

    def to_dict(self) -> dict[str, Any]:
        return {"code": self.code.value, "message": self.message, "details": self.details}
