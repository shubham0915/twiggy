from pydantic import BaseModel


class CartLine(BaseModel):
    dish_id: str
    name: str
    quantity: int
    unit_price: int
    line_total: int
    block_reasons: list[str]


class EffectiveLimits(BaseModel):
    diet: str
    allergens: list[str]
    session_budget: int | None
    default_budget: int | None


class TotalsOut(BaseModel):
    subtotal: int
    delivery_fee: int
    packaging_fee: int
    gst: int
    payable_total: int


class CartResponse(TotalsOut):
    restaurant_id: str | None
    restaurant_name: str | None
    items: list[CartLine]
    eta_minutes: int | None
    delivery_address: str
    limits: EffectiveLimits
    over_budget: bool
    over_budget_by: int
    requires_high_value_ack: bool
    cart_version: int
