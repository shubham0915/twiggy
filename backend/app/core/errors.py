"""The one exception type for every business-rule refusal."""

from enum import StrEnum


class ErrorCode(StrEnum):
    UNKNOWN_ALLERGEN = "UNKNOWN_ALLERGEN"
    UNKNOWN_CITY = "UNKNOWN_CITY"
    DISH_NOT_FOUND = "DISH_NOT_FOUND"
    CITY_MISMATCH = "CITY_MISMATCH"
    RESTAURANT_CLOSED = "RESTAURANT_CLOSED"
    RESTAURANT_CONFLICT = "RESTAURANT_CONFLICT"
    ALLERGEN_VIOLATION = "ALLERGEN_VIOLATION"
    DIET_VIOLATION = "DIET_VIOLATION"
    BUDGET_EXCEEDED = "BUDGET_EXCEEDED"
    INVALID_QUANTITY = "INVALID_QUANTITY"
    CART_EMPTY = "CART_EMPTY"
    CONFIRMATION_INVALID = "CONFIRMATION_INVALID"
    CONFIRMATION_EXPIRED = "CONFIRMATION_EXPIRED"
    CONFIRMATION_STALE = "CONFIRMATION_STALE"
    HIGH_VALUE_CONFIRMATION_REQUIRED = "HIGH_VALUE_CONFIRMATION_REQUIRED"


class DomainError(Exception):
    def __init__(self, code: ErrorCode, message: str) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message
