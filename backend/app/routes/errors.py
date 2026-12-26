"""DomainError -> `{code, message, details}` with an HTTP status. One table for every REST route."""

from fastapi import FastAPI, Request
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response

from app.errors import DomainError, ErrorCode

STATUS: dict[ErrorCode, int] = {
    ErrorCode.ALLERGEN_CONFLICT: 422,
    ErrorCode.DIET_CONFLICT: 422,
    ErrorCode.RESTAURANT_CLOSED: 409,
    ErrorCode.HIGH_VALUE_NOT_CONFIRMED: 409,
    ErrorCode.CONFIRMATION_REQUIRED: 400,
    ErrorCode.CONFIRMATION_INVALID: 400,
    ErrorCode.CONFIRMATION_EXPIRED: 409,
    ErrorCode.CONFIRMATION_USED: 409,
    ErrorCode.CART_CHANGED: 409,
    ErrorCode.RESTAURANT_NOT_FOUND: 404,
    ErrorCode.DISH_NOT_FOUND: 404,
    ErrorCode.ORDER_NOT_FOUND: 404,
    ErrorCode.CART_RESTAURANT_MISMATCH: 409,
    ErrorCode.CART_EMPTY: 409,
    ErrorCode.ITEM_NOT_IN_CART: 404,
    ErrorCode.INVALID_QUANTITY: 422,
    ErrorCode.CANCEL_NOT_ALLOWED: 409,
    ErrorCode.UNAUTHENTICATED: 401,
    ErrorCode.INVALID_CREDENTIALS: 401,
    ErrorCode.EMAIL_TAKEN: 409,
    ErrorCode.RATE_LIMITED: 429,
    ErrorCode.INVALID_INPUT: 422,
    ErrorCode.CONVERSATION_NOT_FOUND: 404,
    ErrorCode.CONVERSATION_BUSY: 409,
    ErrorCode.BODY_TOO_LARGE: 413,
    ErrorCode.GENIE_BUSY: 503,
}


async def _domain_error(_: Request, exc: Exception) -> Response:
    assert isinstance(exc, DomainError)
    status = STATUS[exc.code]
    headers: dict[str, str] = {}
    if exc.code is ErrorCode.UNAUTHENTICATED:
        headers["WWW-Authenticate"] = "Bearer"
    if exc.code in (ErrorCode.RATE_LIMITED, ErrorCode.GENIE_BUSY):
        headers["Retry-After"] = str(exc.details.get("retry_after_s", 60))
    return JSONResponse(exc.to_dict(), status_code=status, headers=headers)


async def _invalid_input(request: Request, exc: Exception) -> Response:
    assert isinstance(exc, RequestValidationError)
    if request.url.path == "/api/eval/token":  # part of the hard contract: its 422 keeps FastAPI's shape
        return await request_validation_exception_handler(request, exc)
    # Field and problem only: FastAPI's default echoes the input back, and that can be a password.
    problems = [
        {"field": ".".join(str(p) for p in e["loc"] if p not in ("body", "query")), "problem": str(e["msg"])}
        for e in exc.errors()
    ]
    text = "; ".join(f"{p['field']}: {p['problem']}" for p in problems)
    error = DomainError(ErrorCode.INVALID_INPUT, f"Invalid request. {text}", {"problems": problems})
    return JSONResponse(error.to_dict(), status_code=422)


def install_error_handlers(app: FastAPI) -> None:
    app.add_exception_handler(DomainError, _domain_error)
    app.add_exception_handler(RequestValidationError, _invalid_input)
