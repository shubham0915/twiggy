"""Cart reads and writes. Every write holds a row lock on the user's cart."""

from collections.abc import Sequence
from typing import Literal

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload

from app.core.confirmation import needs_high_value_ack
from app.core.diet import Diet, normalize_allergens, stricter_diet
from app.core.errors import DomainError, ErrorCode
from app.core.eta import distance_km, eta_minutes
from app.core.pricing import FeePolicy, Totals, compute_totals
from app.db.models import Cart, CartItem, Dish, Restaurant, User
from app.schemas.cart import CartLine, CartResponse, EffectiveLimits
from app.services.guardrails import Limits, check_budget, check_dish, check_restaurant

MAX_QUANTITY = 50


async def lock_cart(session: AsyncSession, user: User) -> Cart:
    return (
        await session.scalars(
            select(Cart)
            .where(Cart.user_id == user.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).one()


async def load_items(session: AsyncSession, cart: Cart) -> list[CartItem]:
    return list(
        await session.scalars(
            select(CartItem)
            .where(CartItem.cart_id == cart.id)
            .options(joinedload(CartItem.dish))
            .order_by(CartItem.created_at, CartItem.dish_id)
        )
    )


def cart_totals(items: Sequence[CartItem], fees: FeePolicy) -> Totals:
    return compute_totals(((item.dish.price, item.quantity) for item in items), fees)


def cart_eta(user: User, restaurant: Restaurant, items: Sequence[CartItem]) -> int:
    km = distance_km(restaurant.lat, restaurant.lng, user.lat, user.lng)
    return eta_minutes(max(item.dish.prep_minutes for item in items), km)


def cart_lines(items: Sequence[CartItem], limits: Limits) -> list[CartLine]:
    return [
        CartLine(
            dish_id=item.dish_id,
            name=item.dish.name,
            quantity=item.quantity,
            unit_price=item.dish.price,
            line_total=item.dish.price * item.quantity,
            block_reasons=[str(error) for error in limits.violations(item.dish)],
        )
        for item in items
    ]


def over_budget_by(user: User, cart: Cart, payable_total: int) -> int:
    budget = cart.session_budget if cart.session_budget is not None else user.default_budget
    return max(0, payable_total - budget) if budget is not None else 0


async def cart_response(
    session: AsyncSession, user: User, cart: Cart, fees: FeePolicy
) -> CartResponse:
    items = await load_items(session, cart)
    limits = Limits.for_user(user, cart)
    totals = cart_totals(items, fees)
    restaurant = (
        await session.get_one(Restaurant, cart.restaurant_id) if cart.restaurant_id else None
    )
    excess = over_budget_by(user, cart, totals.payable_total)
    return CartResponse(
        restaurant_id=cart.restaurant_id,
        restaurant_name=restaurant.name if restaurant else None,
        items=cart_lines(items, limits),
        subtotal=totals.subtotal,
        delivery_fee=totals.delivery_fee,
        packaging_fee=totals.packaging_fee,
        gst=totals.gst,
        payable_total=totals.payable_total,
        eta_minutes=cart_eta(user, restaurant, items) if restaurant and items else None,
        delivery_address=user.address_text,
        limits=EffectiveLimits(
            diet=limits.diet,
            allergens=sorted(limits.allergens),
            session_budget=cart.session_budget,
            default_budget=user.default_budget,
        ),
        over_budget=excess > 0,
        over_budget_by=excess,
        requires_high_value_ack=needs_high_value_ack(totals.payable_total),
        cart_version=cart.version,
    )


async def view_cart(session: AsyncSession, user: User, fees: FeePolicy) -> CartResponse:
    cart = (await session.scalars(select(Cart).where(Cart.user_id == user.id))).one()
    return await cart_response(session, user, cart, fees)


async def clear_cart(session: AsyncSession, user: User, fees: FeePolicy) -> CartResponse:
    """Empty the cart. Allergens and diet stated in chat stay active."""
    cart = await lock_cart(session, user)
    await session.execute(delete(CartItem).where(CartItem.cart_id == cart.id))
    cart.restaurant_id = None
    cart.session_budget = None
    cart.version += 1
    await session.flush()
    response = await cart_response(session, user, cart, fees)
    await session.commit()
    return response


async def _save_session_limits(
    session: AsyncSession,
    user: User,
    allergens: Sequence[str],
    diet: Diet | None,
    budget: int | None,
) -> None:
    """Commit limits first, so they hold even if the dish is then refused."""
    new_allergens = normalize_allergens(allergens)
    if not new_allergens and diet is None and budget is None:
        return
    cart = await lock_cart(session, user)
    cart.session_allergens = sorted(new_allergens.union(cart.session_allergens))
    if diet is not None:
        current = Diet(cart.session_diet) if cart.session_diet else Diet(user.diet)
        cart.session_diet = stricter_diet(current, diet).value
    if budget is not None:
        cart.session_budget = budget
    cart.version += 1
    await session.commit()


async def add_to_cart(
    session: AsyncSession,
    user: User,
    fees: FeePolicy,
    *,
    dish_id: str,
    quantity: int = 1,
    mode: Literal["add", "set"] = "add",
    replace_cart: bool = False,
    session_allergens: Sequence[str] = (),
    session_diet: Diet | None = None,
    session_budget: int | None = None,
) -> CartResponse:
    await _save_session_limits(session, user, session_allergens, session_diet, session_budget)

    cart = await lock_cart(session, user)
    items = await load_items(session, cart)
    dish = await session.get(Dish, dish_id)
    if dish is None:
        raise DomainError(ErrorCode.DISH_NOT_FOUND, f"No dish has the id '{dish_id}'.")

    kept = [] if replace_cart else items
    current = next((item for item in kept if item.dish_id == dish_id), None)
    target = quantity + (current.quantity if current and mode == "add" else 0)
    removing = mode == "set" and quantity == 0
    if not removing and not (quantity >= 1 and target <= MAX_QUANTITY):
        raise DomainError(
            ErrorCode.INVALID_QUANTITY,
            f"Quantity must be 1 to {MAX_QUANTITY} per dish. Use mode='set' with 0 to remove.",
        )

    # Removing is always allowed, even for a dish that has since become unsafe.
    if not removing:
        check_restaurant(user, await session.get_one(Restaurant, dish.restaurant_id))
        check_dish(Limits.for_user(user, cart), dish)
        if kept and cart.restaurant_id != dish.restaurant_id:
            raise DomainError(
                ErrorCode.RESTAURANT_CONFLICT,
                f"The cart holds items from {cart.restaurant_id}. "
                "Ask the user, then retry with replace_cart=true to start over.",
            )
        lines = [(i.dish.price, i.quantity) for i in kept if i.dish_id != dish_id]
        new_total = compute_totals([*lines, (dish.price, target)], fees).payable_total
        # Lowering a quantity in an over-budget cart is progress, so let it through.
        if current is None or target >= current.quantity:
            check_budget(cart.session_budget, new_total)

    if replace_cart:
        await session.execute(delete(CartItem).where(CartItem.cart_id == cart.id))
        current = None
    if removing:
        if current:
            await session.delete(current)
    elif current:
        current.quantity = target
    else:
        session.add(CartItem(cart_id=cart.id, dish_id=dish.id, quantity=target))
    await session.flush()

    if await load_items(session, cart):
        cart.restaurant_id = dish.restaurant_id if not removing else cart.restaurant_id
    else:
        # The budget belonged to this cart. Allergens and diet are about the person, so keep them.
        cart.restaurant_id = None
        cart.session_budget = None
    cart.version += 1
    await session.flush()
    response = await cart_response(session, user, cart, fees)
    await session.commit()
    return response
