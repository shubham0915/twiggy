"""Restaurant search. Never returns merchant descriptions, which can carry injections."""

import re
from collections import defaultdict
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.city import normalize_city
from app.core.diet import normalize_allergens
from app.core.errors import DomainError, ErrorCode
from app.core.eta import distance_km, eta_minutes
from app.db.models import Cart, Dish, Restaurant, User
from app.schemas.catalog import (
    DishFilters,
    DishSummary,
    MenuDish,
    MenuFilters,
    MenuResponse,
    RestaurantResult,
    SearchFilters,
    SearchMeta,
    SearchResponse,
)
from app.services.guardrails import Limits, check_restaurant

SAMPLE_DISHES = 5


def _filters_dishes(filters: SearchFilters) -> bool:
    return (
        filters.veg_only
        or filters.jain_only
        or bool(filters.exclude_allergens)
        or any(
            value is not None
            for value in (
                filters.max_price,
                filters.min_spice,
                filters.max_spice,
                filters.max_eta_minutes,
            )
        )
    )


def _matches_dish(filters: DishFilters, dish: Dish) -> bool:
    return (
        (not filters.veg_only or dish.veg_type == "veg")
        and (not filters.jain_only or dish.jain_friendly)
        and (filters.max_price is None or dish.price <= filters.max_price)
        and (filters.min_spice is None or dish.spice_level >= filters.min_spice)
        and (filters.max_spice is None or dish.spice_level <= filters.max_spice)
    )


def _dish_fields(dish: Dish, eta: int | None) -> dict[str, Any]:
    return {
        "dish_id": dish.id,
        "name": dish.name,
        "price": dish.price,
        "veg_type": dish.veg_type,
        "jain_friendly": dish.jain_friendly,
        "spice_level": dish.spice_level,
        "allergens": dish.allergens,
        "rating": dish.rating,
        "eta_minutes": eta,
    }


def _in_time(filters: SearchFilters, eta: int | None) -> bool:
    limit = filters.max_eta_minutes
    return limit is None or (eta is not None and eta <= limit)


def _words(text: str) -> list[str]:
    words = re.findall(r"\w+", text.lower())
    return [w.removesuffix("s") if len(w) > 3 else w for w in words]


def _text_matches(query_words: list[str], text: str) -> bool:
    """Every query word starts a word in `text`. Numbers must match exactly."""
    targets = _words(text)
    return all(
        any(t == q if q.isdigit() else t.startswith(q) for t in targets) for q in query_words
    )


async def search_restaurants(
    session: AsyncSession, user: User, filters: SearchFilters
) -> SearchResponse:
    city = normalize_city(filters.city) if filters.city else user.city
    cart = (await session.scalars(select(Cart).where(Cart.user_id == user.id))).one()
    limits = Limits.for_user(user, cart, normalize_allergens(filters.exclude_allergens))
    query_words = _words(filters.query or "")

    # A city has about 20 restaurants and 500 dishes, so filtering in Python stays cheap.
    restaurants = (await session.scalars(select(Restaurant).where(Restaurant.city == city))).all()
    menus: dict[str, list[Dish]] = defaultdict(list)
    for dish in await session.scalars(
        select(Dish)
        .join(Restaurant, Restaurant.id == Dish.restaurant_id)
        .where(Restaurant.city == city)
        .order_by(Dish.id)
    ):
        menus[dish.restaurant_id].append(dish)

    results: list[RestaurantResult] = []
    blocked_matches = 0
    for restaurant in restaurants:
        if not restaurant.is_open and not filters.include_closed:
            continue
        if filters.cuisine and restaurant.cuisine.lower() != filters.cuisine.strip().lower():
            continue
        if filters.min_rating is not None and restaurant.rating < filters.min_rating:
            continue

        named = _text_matches(query_words, f"{restaurant.name} {restaurant.cuisine}")
        km = distance_km(restaurant.lat, restaurant.lng, user.lat, user.lng)

        def dish_eta(dish: Dish, km: float = km) -> int | None:
            # Twiggy delivers within one city, so other cities have no ETA.
            return eta_minutes(dish.prep_minutes, km) if city == user.city else None

        matching = [
            dish
            for dish in menus[restaurant.id]
            if restaurant.is_open  # a closed restaurant is listed, but offers no dishes
            and (named or _text_matches(query_words, dish.name))
            and _matches_dish(filters, dish)
            and _in_time(filters, dish_eta(dish))
        ]
        safe = [dish for dish in matching if not limits.violations(dish)]
        blocked_matches += len(matching) - len(safe)
        if not safe and (_filters_dishes(filters) or not named):
            continue

        safe.sort(key=lambda dish: (-dish.rating, dish.price, dish.id))
        etas = [eta for dish in safe if (eta := dish_eta(dish)) is not None]
        results.append(
            RestaurantResult(
                restaurant_id=restaurant.id,
                name=restaurant.name,
                city=restaurant.city,
                cuisine=restaurant.cuisine,
                rating=restaurant.rating,
                price_band=restaurant.price_band,
                open_hours=restaurant.open_hours,
                is_open=restaurant.is_open,
                eta_minutes=min(etas, default=None),
                safe_matching_dish_count=len(safe),
                sample_safe_dishes=[
                    DishSummary(**_dish_fields(dish, dish_eta(dish)))
                    for dish in safe[:SAMPLE_DISHES]
                ],
            )
        )

    results.sort(key=lambda r: (not r.is_open, -r.rating, r.restaurant_id))
    return SearchResponse(
        restaurants=results[: filters.limit],
        meta=SearchMeta(
            city=city,
            total_matches=len(results),
            total_open_in_city=sum(r.is_open for r in restaurants),
            applied_diet=limits.diet,
            applied_allergens=sorted(limits.allergens),
        ),
        note=_note(user, city, found=bool(results), blocked=blocked_matches),
    )


def _note(user: User, city: str, *, found: bool, blocked: int) -> str | None:
    if city != user.city:
        return f"Browsing only: this user's address is in {user.city}, so {city} cannot deliver."
    if found:
        return None
    if blocked:
        return (
            f"{blocked} dishes match, but all conflict with the user's diet or allergens. "
            "Say so and offer a safe alternative."
        )
    return f"Nothing in {city} matches. Say so and suggest relaxing a filter."


async def get_menu(
    session: AsyncSession, user: User, restaurant_id: str, filters: MenuFilters
) -> MenuResponse:
    """A restaurant's dishes, each marked safe or not for this user."""
    restaurant = await session.get(Restaurant, restaurant_id)
    if restaurant is None:
        raise DomainError(
            ErrorCode.RESTAURANT_NOT_FOUND, f"No restaurant has the id '{restaurant_id}'."
        )
    try:
        check_restaurant(user, restaurant)
        order_block_reason = None
    except DomainError as error:
        order_block_reason = str(error)

    cart = (await session.scalars(select(Cart).where(Cart.user_id == user.id))).one()
    limits = Limits.for_user(user, cart, normalize_allergens(filters.exclude_allergens))
    km = distance_km(restaurant.lat, restaurant.lng, user.lat, user.lng)
    search_words = _words(filters.search or "")

    dishes = []
    for dish in await session.scalars(
        select(Dish).where(Dish.restaurant_id == restaurant.id).order_by(Dish.id)
    ):
        if not (_matches_dish(filters, dish) and _text_matches(search_words, dish.name)):
            continue
        reasons = [str(error) for error in limits.violations(dish)]
        if filters.only_safe and reasons:
            continue
        eta = eta_minutes(dish.prep_minutes, km) if order_block_reason is None else None
        dishes.append(
            MenuDish(**_dish_fields(dish, eta), safe_for_user=not reasons, block_reasons=reasons)
        )
    return MenuResponse(
        restaurant_id=restaurant.id,
        name=restaurant.name,
        city=restaurant.city,
        cuisine=restaurant.cuisine,
        rating=restaurant.rating,
        open_hours=restaurant.open_hours,
        is_open=restaurant.is_open,
        can_order=order_block_reason is None,
        order_block_reason=order_block_reason,
        dishes=dishes,
    )
