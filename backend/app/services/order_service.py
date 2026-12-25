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
from app.core.order_lifecycle import (
    MESSAGES,
    OrderStatus,
    can_cancel,
    is_finished,
)
from app.core.pricing import FeePolicy, Totals
from app.db.models import Cart, CartItem, Order, OrderConfirmation, OrderEvent, Restaurant, User
from app.schemas.order import (
    OrderItem,
    OrderResponse,
    PlaceOrderResponse,
    PreviewResponse,
    TimelineEvent,
)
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
    stage_seconds: int,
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
        status=OrderStatus.PLACED,
        next_transition_at=now + timedelta(seconds=stage_seconds),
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
    session.add(
        OrderEvent(
            order_id=order.id, status=OrderStatus.PLACED, message=MESSAGES[OrderStatus.PLACED]
        )
    )

    await session.execute(delete(CartItem).where(CartItem.cart_id == cart.id))
    cart.restaurant_id = None
    cart.session_allergens = []
    cart.session_diet = None
    cart.session_budget = None
    cart.version += 1
    await session.commit()
    return _place_response(order, replay=False)


async def _order_response(session: AsyncSession, order: Order) -> OrderResponse:
    restaurant = await session.get_one(Restaurant, order.restaurant_id)
    events = await session.scalars(
        select(OrderEvent).where(OrderEvent.order_id == order.id).order_by(OrderEvent.created_at)
    )
    status = OrderStatus(order.status)
    return OrderResponse(
        order_id=order.id,
        status=status,
        restaurant_id=order.restaurant_id,
        restaurant_name=restaurant.name,
        items=[OrderItem.model_validate(item) for item in order.items_snapshot],
        payable_total=order.payable_total,
        eta_minutes=order.eta_minutes,
        delivery_address=order.address_snapshot,
        placed_at=order.created_at,
        timeline=[
            TimelineEvent(status=e.status, message=e.message, at=e.created_at) for e in events
        ],
        can_cancel=can_cancel(status),
        is_finished=is_finished(status),
        cancel_reason=order.cancel_reason,
    )


async def track_order(
    session: AsyncSession, user: User, order_id: str | None = None
) -> OrderResponse:
    """One order, or by default the newest active one, or else the newest."""
    query = select(Order).where(Order.user_id == user.id)
    if order_id:
        query = query.where(Order.id == order_id)
    else:
        # Finished orders have no next transition.
        query = query.order_by(Order.next_transition_at.is_(None), Order.created_at.desc())
    order = await session.scalar(query.limit(1))
    if order is None:
        raise DomainError(ErrorCode.ORDER_NOT_FOUND, "No such order for this user.")
    return await _order_response(session, order)


async def list_orders(session: AsyncSession, user: User, limit: int) -> list[OrderResponse]:
    orders = await session.scalars(
        select(Order).where(Order.user_id == user.id).order_by(Order.created_at.desc()).limit(limit)
    )
    return [await _order_response(session, order) for order in orders.all()]


async def cancel_order(
    session: AsyncSession, user: User, order_id: str, reason: str | None = None
) -> OrderResponse:
    # The row lock means a cancel and a simulator step cannot both win.
    order = await session.scalar(
        select(Order).where(Order.id == order_id, Order.user_id == user.id).with_for_update()
    )
    if order is None:
        raise DomainError(ErrorCode.ORDER_NOT_FOUND, "No such order for this user.")
    status = OrderStatus(order.status)
    if status is not OrderStatus.CANCELLED:
        if not can_cancel(status):
            raise DomainError(
                ErrorCode.CANCELLATION_NOT_ALLOWED,
                f"The order is already {status} and can no longer be cancelled.",
            )
        order.status = OrderStatus.CANCELLED
        order.cancel_reason = reason
        order.next_transition_at = None
        session.add(
            OrderEvent(
                order_id=order.id,
                status=OrderStatus.CANCELLED,
                message=MESSAGES[OrderStatus.CANCELLED],
            )
        )
        await session.commit()
    return await _order_response(session, order)
