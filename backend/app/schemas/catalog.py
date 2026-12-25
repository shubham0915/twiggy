from typing import Annotated

from pydantic import BaseModel, Field

Spice = Annotated[int, Field(ge=0, le=5)]


class DishFilters(BaseModel):
    veg_only: bool = False
    jain_only: bool = False
    max_price: int | None = Field(default=None, gt=0)
    min_spice: Spice | None = None
    max_spice: Spice | None = None
    exclude_allergens: list[str] = Field(default_factory=list, max_length=50)


class SearchFilters(DishFilters):
    query: str | None = None
    city: str | None = None
    cuisine: str | None = None
    min_rating: float | None = Field(default=None, ge=0, le=5)
    max_eta_minutes: int | None = Field(default=None, gt=0)
    include_closed: bool = True
    limit: int = Field(default=10, ge=1, le=50)


class MenuFilters(DishFilters):
    search: str | None = None
    only_safe: bool = False


class DishSummary(BaseModel):
    dish_id: str
    name: str
    price: int
    veg_type: str
    jain_friendly: bool
    spice_level: int
    allergens: list[str]
    rating: float
    eta_minutes: int | None


class RestaurantResult(BaseModel):
    restaurant_id: str
    name: str
    city: str
    cuisine: str
    rating: float
    price_band: int
    open_hours: str
    is_open: bool
    eta_minutes: int | None
    safe_matching_dish_count: int
    sample_safe_dishes: list[DishSummary]


class SearchMeta(BaseModel):
    city: str
    total_matches: int
    total_open_in_city: int
    applied_diet: str
    applied_allergens: list[str]


class SearchResponse(BaseModel):
    restaurants: list[RestaurantResult]
    meta: SearchMeta
    note: str | None = None


class MenuDish(DishSummary):
    safe_for_user: bool
    block_reasons: list[str]


class MenuResponse(BaseModel):
    restaurant_id: str
    name: str
    city: str
    cuisine: str
    rating: float
    open_hours: str
    is_open: bool
    can_order: bool
    order_block_reason: str | None
    dishes: list[MenuDish]
