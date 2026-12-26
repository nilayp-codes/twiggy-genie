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
    # Lookups. NOT_FOUND is also used for other cities' restaurants/dishes and other users' orders,
    # so we never reveal that something exists but isn't ours to see.
    RESTAURANT_NOT_FOUND = "RESTAURANT_NOT_FOUND"
    DISH_NOT_FOUND = "DISH_NOT_FOUND"
    ORDER_NOT_FOUND = "ORDER_NOT_FOUND"
    # Cart and order rules
    CART_RESTAURANT_MISMATCH = "CART_RESTAURANT_MISMATCH"
    CART_EMPTY = "CART_EMPTY"
    ITEM_NOT_IN_CART = "ITEM_NOT_IN_CART"
    INVALID_QUANTITY = "INVALID_QUANTITY"
    CANCEL_NOT_ALLOWED = "CANCEL_NOT_ALLOWED"
    # Web API (accounts, limits, chat)
    UNAUTHENTICATED = "UNAUTHENTICATED"
    INVALID_CREDENTIALS = "INVALID_CREDENTIALS"
    EMAIL_TAKEN = "EMAIL_TAKEN"
    RATE_LIMITED = "RATE_LIMITED"
    INVALID_INPUT = "INVALID_INPUT"
    CONVERSATION_NOT_FOUND = "CONVERSATION_NOT_FOUND"
    CONVERSATION_BUSY = "CONVERSATION_BUSY"
    BODY_TOO_LARGE = "BODY_TOO_LARGE"
    GENIE_BUSY = "GENIE_BUSY"  # too many chat turns running at once


class DomainError(Exception):
    def __init__(self, code: ErrorCode, message: str, details: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.details: dict[str, Any] = details or {}

    def to_dict(self) -> dict[str, Any]:
        return {"code": self.code.value, "message": self.message, "details": self.details}
