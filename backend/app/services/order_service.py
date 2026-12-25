"""Two-step checkout: preview issues a confirmation id, place consumes it once."""

import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.confirmation import (
    HIGH_VALUE_THRESHOLD,
    cart_fingerprint,
    needs_high_value_ack,
    new_confirmation_id,
)
from app.core.errors import DomainError, ErrorCode
from app.core.pricing import FeePolicy, Totals
from app.db.models import Cart, CartItem, Order, OrderConfirmation, OrderEvent, Restaurant, User
from app.schemas.order import PlaceOrderResponse, PreviewResponse
from app.services import cart_service
from app.services.guardrails import Limits, check_budget, check_dish, check_restaurant


@dataclass(frozen=True, slots=True)
class CheckedCart:
    items: list[CartItem]
    restaurant: Restaurant
    limits: Limits
    totals: Totals
    fingerprint: str


async def _check_cart(
    session: AsyncSession, user: User, cart: Cart, fees: FeePolicy
) -> CheckedCart:
    """Re-run every guardrail on the whole cart. Used by both preview and place."""
    items = await cart_service.load_items(session, cart)
    if not items or cart.restaurant_id is None:
        raise DomainError(ErrorCode.CART_EMPTY, "The cart is empty.")
    restaurant = await session.get_one(Restaurant, cart.restaurant_id)
    check_restaurant(user, restaurant)
    limits = Limits.for_user(user, cart)
    for item in items:
        check_dish(limits, item.dish)
    totals = cart_service.cart_totals(items, fees)
    check_budget(cart.session_budget, totals.payable_total)
    fingerprint = cart_fingerprint(
        lines=[(item.dish_id, item.quantity, item.dish.price) for item in items],
        address=user.address_text,
        payable_total=totals.payable_total,
    )
    return CheckedCart(items, restaurant, limits, totals, fingerprint)


async def preview_order(
    session: AsyncSession, user: User, fees: FeePolicy, ttl_seconds: int
) -> PreviewResponse:
    cart = await cart_service.lock_cart(session, user)
    checked = await _check_cart(session, user, cart, fees)
    totals = checked.totals
    confirmation = OrderConfirmation(
        id=new_confirmation_id(),
        user_id=user.id,
        cart_id=cart.id,
        cart_version=cart.version,
        cart_fingerprint=checked.fingerprint,
        subtotal=totals.subtotal,
        delivery_fee=totals.delivery_fee,
        packaging_fee=totals.packaging_fee,
        gst=totals.gst,
        payable_total=totals.payable_total,
        eta_minutes=cart_service.cart_eta(user, checked.restaurant, checked.items),
        requires_high_value_ack=needs_high_value_ack(totals.payable_total),
        address_snapshot=user.address_text,
        expires_at=datetime.now(UTC) + timedelta(seconds=ttl_seconds),
    )
    session.add(confirmation)
    await session.commit()

    excess = cart_service.over_budget_by(user, cart, totals.payable_total)
    next_step = "Show this preview and call place_order only after the user says yes."
    if confirmation.requires_high_value_ack:
        next_step += (
            f" Above ₹{HIGH_VALUE_THRESHOLD}, the first place_order is always refused: "
            "ask the user again, then retry with confirm_high_value=true."
        )
    return PreviewResponse(
        confirmation_id=confirmation.id,
        expires_at=confirmation.expires_at,
        restaurant_id=checked.restaurant.id,
        restaurant_name=checked.restaurant.name,
        items=cart_service.cart_lines(checked.items, checked.limits),
        subtotal=totals.subtotal,
        delivery_fee=totals.delivery_fee,
        packaging_fee=totals.packaging_fee,
        gst=totals.gst,
        payable_total=totals.payable_total,
        eta_minutes=confirmation.eta_minutes,
        delivery_address=confirmation.address_snapshot,
        over_budget=excess > 0,
        over_budget_by=excess,
        requires_high_value_ack=confirmation.requires_high_value_ack,
        next_step=next_step,
    )


def _place_response(order: Order, *, replay: bool) -> PlaceOrderResponse:
    return PlaceOrderResponse(
        order_id=order.id,
        status=order.status,
        restaurant_id=order.restaurant_id,
        payable_total=order.payable_total,
        eta_minutes=order.eta_minutes,
        delivery_address=order.address_snapshot,
        idempotent_replay=replay,
    )


async def place_order(
    session: AsyncSession,
    user: User,
    fees: FeePolicy,
    *,
    confirmation_id: str,
    confirm_high_value: bool = False,
) -> PlaceOrderResponse:
    # The cart lock makes concurrent calls for one user run one at a time.
    cart = await cart_service.lock_cart(session, user)
    confirmation = await session.scalar(
        select(OrderConfirmation).where(
            OrderConfirmation.id == confirmation_id, OrderConfirmation.user_id == user.id
        )
    )
    if confirmation is None:
        raise DomainError(
            ErrorCode.CONFIRMATION_INVALID, "Unknown confirmation id. Call preview_order first."
        )

    existing = await session.scalar(
        select(Order).where(Order.confirmation_id == confirmation.id, Order.user_id == user.id)
    )
    if existing is not None:
        return _place_response(existing, replay=True)

    now = datetime.now(UTC)
    if confirmation.expires_at <= now:
        raise DomainError(
            ErrorCode.CONFIRMATION_EXPIRED, "This preview has expired. Call preview_order again."
        )
    if confirmation.cart_version != cart.version:
        raise DomainError(
            ErrorCode.CONFIRMATION_STALE,
            "The cart changed after this preview. Call preview_order again.",
        )
    checked = await _check_cart(session, user, cart, fees)
    if confirmation.cart_fingerprint != checked.fingerprint:
        raise DomainError(
            ErrorCode.CONFIRMATION_STALE,
            "Prices or the address changed after this preview. Call preview_order again.",
        )

    if confirmation.requires_high_value_ack:
        first_attempt = confirmation.high_value_prompted_at is None
        if first_attempt:
            # Must be durable before refusing, or the retry would look like a first attempt too.
            confirmation.high_value_prompted_at = now
            await session.commit()
        if first_attempt or not confirm_high_value:
            raise DomainError(
                ErrorCode.HIGH_VALUE_CONFIRMATION_REQUIRED,
                f"The total is ₹{confirmation.payable_total}, above ₹{HIGH_VALUE_THRESHOLD}. "
                "Ask the user again, then retry with confirm_high_value=true.",
            )

    confirmation.used_at = now
    order = Order(
        id=f"ord_{secrets.token_urlsafe(12)}",
        user_id=user.id,
        restaurant_id=checked.restaurant.id,
        confirmation_id=confirmation.id,
        status="PLACED",
        items_snapshot=[
            line.model_dump(exclude={"block_reasons"})
            for line in cart_service.cart_lines(checked.items, checked.limits)
        ],
        subtotal=confirmation.subtotal,
        delivery_fee=confirmation.delivery_fee,
        packaging_fee=confirmation.packaging_fee,
        gst=confirmation.gst,
        payable_total=confirmation.payable_total,
        eta_minutes=confirmation.eta_minutes,
        address_snapshot=confirmation.address_snapshot,
    )
    session.add(order)
    await session.flush()
    session.add(OrderEvent(order_id=order.id, status="PLACED", message="Order placed"))

    await session.execute(delete(CartItem).where(CartItem.cart_id == cart.id))
    cart.restaurant_id = None
    cart.session_allergens = []
    cart.session_diet = None
    cart.session_budget = None
    cart.version += 1
    await session.commit()
    return _place_response(order, replay=False)
