import asyncio
from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import APIRouter, Query, Request
from fastapi.responses import StreamingResponse

from app.api.deps import HubDep, SessionDep, SettingsDep, UserDep
from app.schemas.order import (
    CancelOrderRequest,
    OrderResponse,
    PlaceOrderRequest,
    PlaceOrderResponse,
    PreviewResponse,
)
from app.services import audit_service, order_service

KEEPALIVE_SECONDS = 15

router = APIRouter(prefix="/api/orders", tags=["orders"])


@router.post("/preview")
async def preview_order(
    user: UserDep, session: SessionDep, settings: SettingsDep
) -> PreviewResponse:
    return await order_service.preview_order(
        session, user, settings.fees, settings.confirmation_ttl_seconds
    )


@router.post("", status_code=201)
async def place_order(
    body: PlaceOrderRequest,
    user: UserDep,
    session: SessionDep,
    settings: SettingsDep,
    hub: HubDep,
) -> PlaceOrderResponse:
    order = await order_service.place_order(
        session,
        user,
        settings.fees,
        stage_seconds=settings.order_stage_seconds,
        confirmation_id=body.confirmation_id,
        confirm_high_value=body.confirm_high_value,
    )
    hub.order_changed(order.order_id)
    audit_service.record(session, user_id=user.id, source="rest", action="place_order")
    await session.commit()
    return order


@router.get("")
async def list_orders(
    user: UserDep, session: SessionDep, limit: Annotated[int, Query(ge=1, le=50)] = 20
) -> list[OrderResponse]:
    return await order_service.list_orders(session, user, limit)


@router.get("/{order_id}")
async def track_order(order_id: str, user: UserDep, session: SessionDep) -> OrderResponse:
    return await order_service.track_order(session, user, order_id)


@router.post("/{order_id}/cancel")
async def cancel_order(
    order_id: str, body: CancelOrderRequest, user: UserDep, session: SessionDep, hub: HubDep
) -> OrderResponse:
    order = await order_service.cancel_order(session, user, order_id, body.reason)
    hub.order_changed(order_id)
    return order


@router.get("/{order_id}/stream")
async def stream_order(
    order_id: str, request: Request, user: UserDep, hub: HubDep
) -> StreamingResponse:
    """Server-sent events: the full order now, and again each time its status changes."""

    async def load() -> OrderResponse:
        async with request.app.state.sessions() as session:
            return await order_service.track_order(session, user, order_id)

    await load()  # a foreign or unknown id is a normal 404, not a broken stream

    async def events() -> AsyncIterator[str]:
        with hub.subscribe(order_id) as changed:
            while True:
                changed.clear()
                order = await load()
                yield f"event: status\ndata: {order.model_dump_json()}\n\n"
                if order.is_finished:
                    return
                while not changed.is_set():
                    try:
                        await asyncio.wait_for(changed.wait(), KEEPALIVE_SECONDS)
                    except TimeoutError:
                        yield ": keepalive\n\n"

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no"},
    )
