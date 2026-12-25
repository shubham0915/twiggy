"""Map business-rule refusals to HTTP responses."""

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app.core.errors import DomainError, ErrorCode

_NOT_FOUND = {ErrorCode.DISH_NOT_FOUND, ErrorCode.CONFIRMATION_INVALID}
_BAD_INPUT = {ErrorCode.UNKNOWN_ALLERGEN, ErrorCode.UNKNOWN_CITY, ErrorCode.INVALID_QUANTITY}


async def _handle(_: Request, error: DomainError) -> JSONResponse:
    status = 404 if error.code in _NOT_FOUND else 422 if error.code in _BAD_INPUT else 409
    return JSONResponse({"error": {"code": error.code, "message": error.message}}, status)


def register_error_handlers(app: FastAPI) -> None:
    app.add_exception_handler(DomainError, _handle)
