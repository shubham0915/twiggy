from datetime import datetime

from pydantic import BaseModel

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
