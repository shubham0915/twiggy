from typing import Literal

from pydantic import BaseModel, Field

from app.core.diet import Diet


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


class AddItemRequest(BaseModel):
    dish_id: str
    quantity: int = Field(default=1, ge=0, le=50)
    mode: Literal["add", "set"] = "add"
    replace_cart: bool = False
    session_allergens: list[str] = Field(default_factory=list, max_length=50)
    session_diet: Diet | None = None
    session_budget: int | None = Field(default=None, gt=0)


class SetQuantityRequest(BaseModel):
    quantity: int = Field(ge=0, le=50)
