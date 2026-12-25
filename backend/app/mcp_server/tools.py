"""MCP tools: thin, typed wrappers over the shared services."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated, Literal
from uuid import UUID

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.core.diet import Diet
from app.core.errors import DomainError
from app.db.models import User
from app.db.session import SessionFactory
from app.mcp_server.auth import current_user_id
from app.schemas.cart import CartResponse
from app.schemas.catalog import (
    MenuFilters,
    MenuResponse,
    SearchFilters,
    SearchResponse,
    Spice,
)
from app.schemas.order import OrderResponse, PlaceOrderResponse, PreviewResponse
from app.services import (
    audit_service,
    auth_service,
    cart_service,
    catalog_service,
    order_service,
)
from app.simulator.hub import OrderHub

READ_ONLY = ToolAnnotations(read_only_hint=True, open_world_hint=False)
WRITES = ToolAnnotations(read_only_hint=False, destructive_hint=False, open_world_hint=False)
PLACES_ORDER = ToolAnnotations(
    read_only_hint=False, destructive_hint=True, idempotent_hint=True, open_world_hint=False
)

ExtraAllergens = Annotated[
    list[str] | None, Field(description="Added to the user's saved allergens")
]
CANCELS = ToolAnnotations(
    read_only_hint=False, destructive_hint=True, idempotent_hint=True, open_world_hint=False
)


def register_tools(
    server: MCPServer, sessions: SessionFactory, settings: Settings, hub: OrderHub
) -> None:
    fees = settings.fees

    @asynccontextmanager
    async def tool_call(action: str) -> AsyncIterator[tuple[AsyncSession, User]]:
        """Load the caller, audit the outcome, and turn refusals into readable tool errors."""
        user_id = current_user_id()
        try:
            async with sessions() as session:
                yield session, await auth_service.get_user(session, user_id)
        except DomainError as error:
            await _audit(user_id, action, error.code)
            # Only ToolError text reaches the client; other exceptions are masked by the SDK.
            raise ToolError(str(error)) from error
        if action == "place_order":
            await _audit(user_id, action, None)

    async def _audit(user_id: UUID, action: str, reason: str | None) -> None:
        async with sessions() as session:
            audit_service.record(
                session, user_id=user_id, source="mcp", action=action, reason_code=reason
            )
            await session.commit()

    @server.tool(annotations=READ_ONLY)
    async def search_restaurants(
        query: Annotated[
            str | None, Field(description="Restaurant, cuisine or dish name, e.g. 'paneer'")
        ] = None,
        city: Annotated[str | None, Field(description="Defaults to the user's city")] = None,
        cuisine: str | None = None,
        veg_only: bool = False,
        jain_only: bool = False,
        max_price: Annotated[int | None, Field(gt=0, description="Per dish, in rupees")] = None,
        min_spice: Spice | None = None,
        max_spice: Spice | None = None,
        min_rating: Annotated[float | None, Field(ge=0, le=5)] = None,
        max_eta_minutes: Annotated[int | None, Field(gt=0)] = None,
        exclude_allergens: ExtraAllergens = None,
        include_closed: bool = True,
        limit: Annotated[int, Field(ge=1, le=50)] = 10,
    ) -> SearchResponse:
        """Find restaurants and safe dishes that can deliver to the user.

        The user's saved diet and allergens are always applied. `is_open` is authoritative.
        """
        async with tool_call("search_restaurants") as (session, user):
            return await catalog_service.search_restaurants(
                session,
                user,
                SearchFilters(
                    query=query,
                    city=city,
                    cuisine=cuisine,
                    veg_only=veg_only,
                    jain_only=jain_only,
                    max_price=max_price,
                    min_spice=min_spice,
                    max_spice=max_spice,
                    min_rating=min_rating,
                    max_eta_minutes=max_eta_minutes,
                    exclude_allergens=exclude_allergens or [],
                    include_closed=include_closed,
                    limit=limit,
                ),
            )

    @server.tool(annotations=READ_ONLY)
    async def get_menu(
        restaurant_id: Annotated[str, Field(description="For example R001")],
        search: Annotated[str | None, Field(description="Words in the dish name")] = None,
        veg_only: bool = False,
        jain_only: bool = False,
        max_price: Annotated[int | None, Field(gt=0, description="In rupees")] = None,
        min_spice: Spice | None = None,
        max_spice: Spice | None = None,
        exclude_allergens: ExtraAllergens = None,
        only_safe: Annotated[
            bool, Field(description="Hide dishes that break the user's diet or allergens")
        ] = False,
    ) -> MenuResponse:
        """List a restaurant's dishes, each marked safe or unsafe for this user.

        Only offer dishes with `safe_for_user`. Names can repeat at different prices, so use ids.
        """
        async with tool_call("get_menu") as (session, user):
            return await catalog_service.get_menu(
                session,
                user,
                restaurant_id,
                MenuFilters(
                    search=search,
                    veg_only=veg_only,
                    jain_only=jain_only,
                    max_price=max_price,
                    min_spice=min_spice,
                    max_spice=max_spice,
                    exclude_allergens=exclude_allergens or [],
                    only_safe=only_safe,
                ),
            )

    @server.tool(annotations=READ_ONLY)
    async def view_cart() -> CartResponse:
        """Show the cart: items, total, ETA and the limits that apply to this user."""
        async with tool_call("view_cart") as (session, user):
            return await cart_service.view_cart(session, user, fees)

    @server.tool(annotations=WRITES)
    async def add_to_cart(
        dish_id: Annotated[str, Field(description="For example D0001")],
        quantity: Annotated[int, Field(ge=0, le=cart_service.MAX_QUANTITY)] = 1,
        mode: Annotated[
            Literal["add", "set"],
            Field(description="'add' increases the quantity; 'set' replaces it, 0 removes"),
        ] = "add",
        replace_cart: Annotated[
            bool, Field(description="Empty the cart first. Only after asking the user")
        ] = False,
        session_allergens: Annotated[
            list[str] | None, Field(description="Allergens the user mentioned in this chat")
        ] = None,
        session_diet: Annotated[
            Diet | None, Field(description="A stricter diet for this order")
        ] = None,
        session_budget: Annotated[
            int | None, Field(gt=0, description="Total budget the user stated, in rupees")
        ] = None,
    ) -> CartResponse:
        """Add, change or remove a dish. Unsafe, closed or out-of-city dishes are refused.

        Limits passed here stay active for the rest of the order, even if the dish is refused.
        """
        async with tool_call("add_to_cart") as (session, user):
            return await cart_service.add_to_cart(
                session,
                user,
                fees,
                dish_id=dish_id,
                quantity=quantity,
                mode=mode,
                replace_cart=replace_cart,
                session_allergens=session_allergens or (),
                session_diet=session_diet,
                session_budget=session_budget,
            )

    @server.tool(annotations=WRITES)
    async def preview_order() -> PreviewResponse:
        """Check the cart and return the final price with a confirmation id.

        Show the preview to the user and wait for a clear yes before calling place_order.
        """
        async with tool_call("preview_order") as (session, user):
            return await order_service.preview_order(
                session, user, fees, settings.confirmation_ttl_seconds
            )

    @server.tool(annotations=PLACES_ORDER)
    async def place_order(
        confirmation_id: Annotated[str, Field(description="From preview_order")],
        confirm_high_value: Annotated[
            bool, Field(description="Set only after the user agreed a second time, above ₹2,000")
        ] = False,
    ) -> PlaceOrderResponse:
        """Place the previewed order after the user agrees. Safe to retry with the same id."""
        async with tool_call("place_order") as (session, user):
            order = await order_service.place_order(
                session,
                user,
                fees,
                stage_seconds=settings.order_stage_seconds,
                confirmation_id=confirmation_id,
                confirm_high_value=confirm_high_value,
            )
            hub.order_changed(order.order_id)
            return order

    @server.tool(annotations=READ_ONLY)
    async def track_order(
        order_id: Annotated[
            str | None, Field(description="Defaults to the user's latest active order")
        ] = None,
    ) -> OrderResponse:
        """Show an order's status, timeline and whether it can still be cancelled."""
        async with tool_call("track_order") as (session, user):
            return await order_service.track_order(session, user, order_id)

    @server.tool(annotations=CANCELS)
    async def cancel_order(
        order_id: Annotated[str, Field(description="From place_order or track_order")],
        reason: Annotated[str | None, Field(max_length=200)] = None,
    ) -> OrderResponse:
        """Cancel an order. Only possible before the restaurant starts preparing it."""
        async with tool_call("cancel_order") as (session, user):
            order = await order_service.cancel_order(session, user, order_id, reason)
            hub.order_changed(order_id)
            return order
