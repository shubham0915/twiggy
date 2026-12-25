"""Map business-rule refusals to HTTP responses, and audit them."""

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from app.core.errors import DomainError, ErrorCode
from app.services import audit_service

_STATUS = {
    ErrorCode.INVALID_CREDENTIALS: 401,
    ErrorCode.RESTAURANT_NOT_FOUND: 404,
    ErrorCode.DISH_NOT_FOUND: 404,
    ErrorCode.ORDER_NOT_FOUND: 404,
    ErrorCode.CONFIRMATION_INVALID: 404,
    ErrorCode.UNKNOWN_ALLERGEN: 422,
    ErrorCode.UNKNOWN_CITY: 422,
    ErrorCode.INVALID_LOCATION: 422,
    ErrorCode.INVALID_QUANTITY: 422,
    ErrorCode.TOO_MANY_ATTEMPTS: 429,
}


async def _handle(request: Request, error: DomainError) -> JSONResponse:
    if user_id := getattr(request.state, "user_id", None):
        async with request.app.state.sessions() as session:
            audit_service.record(
                session,
                user_id=user_id,
                source="rest",
                action=request.scope["route"].name,
                reason_code=error.code,
            )
            await session.commit()
    body = {"error": {"code": error.code, "message": error.message}}
    return JSONResponse(body, _STATUS.get(error.code, 409))


async def _handle_invalid_input(_: Request, error: RequestValidationError) -> JSONResponse:
    """FastAPI's default response echoes the input, which could include a password."""
    detail = [{"field": list(e["loc"]), "message": e["msg"]} for e in error.errors()]
    return JSONResponse({"error": {"code": "INVALID_INPUT", "message": detail}}, 422)


def register_error_handlers(app: FastAPI) -> None:
    app.add_exception_handler(RequestValidationError, _handle_invalid_input)
    app.add_exception_handler(DomainError, _handle)
