"""Moves orders through their stages.

It sleeps until the next order is due, or until one is placed. With no active orders it runs no
queries at all, which lets the database scale to zero.
"""

import asyncio
from datetime import UTC, datetime, timedelta

import structlog
from sqlalchemy import func, select

from app.core.order_lifecycle import MESSAGES, OrderStatus, next_status
from app.db.models import Order, OrderEvent
from app.db.session import SessionFactory
from app.simulator.hub import OrderHub

BATCH_SIZE = 100
RETRY_SECONDS = 5.0

log = structlog.get_logger(__name__)


class OrderSimulator:
    def __init__(self, sessions: SessionFactory, hub: OrderHub, stage_seconds: int) -> None:
        self._sessions = sessions
        self._hub = hub
        self._stage = timedelta(seconds=stage_seconds)

    async def run(self) -> None:
        while True:
            # Clear before reading, so a change made during the queries is not missed.
            self._hub.schedule_changed.clear()
            try:
                while await self._advance_due_orders():
                    pass
                delay = await self._seconds_until_next()
            except Exception:
                # A database blip must not stop deliveries for good.
                log.exception("simulator_failed", retry_in_seconds=RETRY_SECONDS)
                delay = RETRY_SECONDS
            try:
                await asyncio.wait_for(self._hub.schedule_changed.wait(), delay)
            except TimeoutError:
                pass

    async def _advance_due_orders(self) -> int:
        async with self._sessions() as session:
            orders = (
                await session.scalars(
                    select(Order)
                    .where(Order.next_transition_at <= datetime.now(UTC))
                    .order_by(Order.next_transition_at)
                    .limit(BATCH_SIZE)
                    .with_for_update(skip_locked=True)
                )
            ).all()
            for order in orders:
                status = next_status(OrderStatus(order.status))
                if status is None or order.next_transition_at is None:
                    order.next_transition_at = None
                    continue
                order.status = status
                # Based on the due time, not now, so orders catch up after the server slept.
                order.next_transition_at = (
                    order.next_transition_at + self._stage if next_status(status) else None
                )
                session.add(OrderEvent(order_id=order.id, status=status, message=MESSAGES[status]))
            await session.commit()
        for order in orders:
            self._hub.publish(order.id)
        return len(orders)

    async def _seconds_until_next(self) -> float | None:
        async with self._sessions() as session:
            due = await session.scalar(select(func.min(Order.next_transition_at)))
        return max(0.0, (due - datetime.now(UTC)).total_seconds()) if due else None
