"""Order stages and who may move between them."""

from enum import StrEnum


class OrderStatus(StrEnum):
    PLACED = "PLACED"
    ACCEPTED = "ACCEPTED"
    PREPARING = "PREPARING"
    OUT_FOR_DELIVERY = "OUT_FOR_DELIVERY"
    DELIVERED = "DELIVERED"
    CANCELLED = "CANCELLED"


_NEXT = {
    OrderStatus.PLACED: OrderStatus.ACCEPTED,
    OrderStatus.ACCEPTED: OrderStatus.PREPARING,
    OrderStatus.PREPARING: OrderStatus.OUT_FOR_DELIVERY,
    OrderStatus.OUT_FOR_DELIVERY: OrderStatus.DELIVERED,
}

MESSAGES = {
    OrderStatus.PLACED: "Order placed",
    OrderStatus.ACCEPTED: "The restaurant accepted the order",
    OrderStatus.PREPARING: "The food is being prepared",
    OrderStatus.OUT_FOR_DELIVERY: "The order is out for delivery",
    OrderStatus.DELIVERED: "Delivered",
    OrderStatus.CANCELLED: "Order cancelled",
}


def next_status(status: OrderStatus) -> OrderStatus | None:
    """The following stage, or None once the order is finished."""
    return _NEXT.get(status)


def is_finished(status: OrderStatus) -> bool:
    return status not in _NEXT


def can_cancel(status: OrderStatus) -> bool:
    """Free to cancel until the kitchen starts cooking."""
    return status in {OrderStatus.PLACED, OrderStatus.ACCEPTED}
