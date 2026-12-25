from datetime import datetime

from pydantic import BaseModel, Field

from app.schemas.cart import CartLine, TotalsOut


class PreviewResponse(TotalsOut):
    confirmation_id: str
    expires_at: datetime
    restaurant_id: str
    restaurant_name: str
    items: list[CartLine]
    eta_minutes: int
    delivery_address: str
    over_budget: bool
    over_budget_by: int
    requires_high_value_ack: bool
    next_step: str


class PlaceOrderResponse(BaseModel):
    order_id: str
    status: str
    restaurant_id: str
    payable_total: int
    eta_minutes: int
    delivery_address: str
    idempotent_replay: bool


class PlaceOrderRequest(BaseModel):
    confirmation_id: str
    confirm_high_value: bool = False


class CancelOrderRequest(BaseModel):
    reason: str | None = Field(default=None, max_length=200)


class OrderItem(BaseModel):
    dish_id: str
    name: str
    quantity: int
    unit_price: int
    line_total: int


class TimelineEvent(BaseModel):
    status: str
    message: str
    at: datetime


class OrderResponse(BaseModel):
    order_id: str
    status: str
    restaurant_id: str
    restaurant_name: str
    items: list[OrderItem]
    payable_total: int
    eta_minutes: int
    delivery_address: str
    placed_at: datetime
    timeline: list[TimelineEvent]
    can_cancel: bool
    is_finished: bool
    cancel_reason: str | None
