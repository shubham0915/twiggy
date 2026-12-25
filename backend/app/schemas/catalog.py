from pydantic import BaseModel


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
