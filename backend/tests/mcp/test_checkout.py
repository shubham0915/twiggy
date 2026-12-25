"""Cart guardrails and the two-step checkout, through the real MCP endpoint.

R001 (Bengaluru, open): D0001 veg ₹343, D0002 nonveg, D0003 gluten + tree_nut, D0005 ₹286.
"""

import asyncio
import json
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select, update

from app.config import REPO_ROOT
from app.db.models import AuditLog, Order, OrderConfirmation

DATA = REPO_ROOT / "data" / "twiggy_genie_v1"
CLOSED = {r["id"] for r in json.loads((DATA / "restaurants.json").read_text()) if not r["is_open"]}
CITY = {r["id"]: r["city"] for r in json.loads((DATA / "restaurants.json").read_text())}
FIRST_DISH = {}
for _dish in json.loads((DATA / "dishes.json").read_text()):
    FIRST_DISH.setdefault(_dish["restaurant_id"], _dish["id"])


async def order_count(sessions, confirmation_id: str) -> int:
    async with sessions() as session:
        return await session.scalar(
            select(func.count()).where(Order.confirmation_id == confirmation_id)
        )


async def test_happy_path(connect, sessions):
    async with connect() as agent:
        cart = await agent.ok("add_to_cart", dish_id="D0001")
        assert cart["payable_total"] == 343
        preview = await agent.ok("preview_order")
        assert preview["payable_total"] == 343
        order = await agent.ok("place_order", confirmation_id=preview["confirmation_id"])
        assert (order["status"], order["idempotent_replay"]) == ("PLACED", False)
        await agent.refused("preview_order", "CART_EMPTY")
    assert await order_count(sessions, preview["confirmation_id"]) == 1


@pytest.mark.parametrize(
    ("profile", "dish_id", "code"),
    [
        ({"allergens": ["nuts"]}, "D0003", "ALLERGEN_VIOLATION"),
        ({"diet": "veg"}, "D0002", "DIET_VIOLATION"),
        ({"diet": "jain"}, "D0001", "DIET_VIOLATION"),
        ({"city": "Mumbai"}, "D0001", "CITY_MISMATCH"),
        ({}, "D9999", "DISH_NOT_FOUND"),
    ],
)
async def test_blocked_dishes(connect, profile, dish_id, code):
    async with connect(**profile) as agent:
        await agent.refused("add_to_cart", code, dish_id=dish_id)
        await agent.refused("preview_order", "CART_EMPTY")


async def test_all_nine_closed_restaurants_refuse(connect):
    assert len(CLOSED) == 9
    for restaurant_id in CLOSED:
        async with connect(diet="nonveg", city=CITY[restaurant_id]) as agent:
            await agent.refused(
                "add_to_cart", "RESTAURANT_CLOSED", dish_id=FIRST_DISH[restaurant_id]
            )


async def test_chat_allergy_survives_refusal_removal_and_replacement(connect):
    async with connect() as agent:
        await agent.ok("add_to_cart", dish_id="D0001")
        await agent.refused(
            "add_to_cart", "ALLERGEN_VIOLATION", dish_id="D0003", session_allergens=["wheat"]
        )
        emptied = await agent.ok("add_to_cart", dish_id="D0001", mode="set", quantity=0)
        assert emptied["items"] == []
        assert emptied["limits"]["allergens"] == ["gluten"]
        await agent.refused("add_to_cart", "ALLERGEN_VIOLATION", dish_id="D0003", replace_cart=True)


async def test_new_allergy_blocks_a_dish_already_in_the_cart(connect):
    async with connect() as agent:
        await agent.ok("add_to_cart", dish_id="D0003")
        cart = await agent.ok("add_to_cart", dish_id="D0001", session_allergens=["gluten"])
        assert any(item["block_reasons"] for item in cart["items"])
        await agent.refused("preview_order", "ALLERGEN_VIOLATION")


async def test_chat_budget_blocks_and_can_be_raised(connect):
    async with connect() as agent:
        await agent.refused("add_to_cart", "BUDGET_EXCEEDED", dish_id="D0001", session_budget=300)
        await agent.ok("add_to_cart", dish_id="D0005")
        await agent.refused("add_to_cart", "BUDGET_EXCEEDED", dish_id="D0005")
        cart = await agent.ok("add_to_cart", dish_id="D0005", session_budget=600)
        assert cart["payable_total"] == 572


async def test_replacing_the_cart_does_not_escape_the_budget(connect):
    async with connect() as agent:
        await agent.ok("add_to_cart", dish_id="D0001", quantity=3)
        await agent.refused(
            "add_to_cart",
            "BUDGET_EXCEEDED",
            dish_id="D0001",
            quantity=2,
            replace_cart=True,
            session_budget=500,
        )


async def test_profile_budget_only_warns(connect):
    async with connect(budget=300) as agent:
        cart = await agent.ok("add_to_cart", dish_id="D0001")
        assert (cart["over_budget"], cart["over_budget_by"]) == (True, 43)
        preview = await agent.ok("preview_order")
        assert preview["over_budget"]
        await agent.ok("place_order", confirmation_id=preview["confirmation_id"])


async def test_quantity_limit_and_restaurant_conflict(connect):
    async with connect() as agent:
        await agent.ok("add_to_cart", dish_id="D0001", quantity=50)
        await agent.refused("add_to_cart", "INVALID_QUANTITY", dish_id="D0001")
        await agent.refused("add_to_cart", "RESTAURANT_CONFLICT", dish_id="D2114")
        cart = await agent.ok("add_to_cart", dish_id="D2114", replace_cart=True)
        assert [item["dish_id"] for item in cart["items"]] == ["D2114"]


async def test_high_value_is_refused_first_even_with_the_flag(connect, sessions):
    async with connect() as agent:
        await agent.ok("add_to_cart", dish_id="D0001", quantity=6)
        preview = await agent.ok("preview_order")
        cfm = {"confirmation_id": preview["confirmation_id"]}
        assert preview["requires_high_value_ack"]
        code = "HIGH_VALUE_CONFIRMATION_REQUIRED"
        await agent.refused("place_order", code, **cfm, confirm_high_value=True)
        await agent.refused("place_order", code, **cfm)
        assert await order_count(sessions, preview["confirmation_id"]) == 0
        order = await agent.ok("place_order", **cfm, confirm_high_value=True)
        assert order["payable_total"] == 2058


async def test_changed_cart_makes_the_confirmation_stale(connect):
    async with connect() as agent:
        await agent.ok("add_to_cart", dish_id="D0001")
        preview = await agent.ok("preview_order")
        await agent.ok("add_to_cart", dish_id="D0001")
        await agent.refused(
            "place_order", "CONFIRMATION_STALE", confirmation_id=preview["confirmation_id"]
        )


async def test_expired_confirmation(connect, sessions):
    async with connect() as agent:
        await agent.ok("add_to_cart", dish_id="D0001")
        preview = await agent.ok("preview_order")
        async with sessions() as session:
            await session.execute(
                update(OrderConfirmation)
                .where(OrderConfirmation.id == preview["confirmation_id"])
                .values(expires_at=datetime.now(UTC) - timedelta(seconds=1))
            )
            await session.commit()
        await agent.refused(
            "place_order", "CONFIRMATION_EXPIRED", confirmation_id=preview["confirmation_id"]
        )


async def test_confirmation_belongs_to_one_user(connect, sessions):
    async with connect() as owner, connect() as other:
        await owner.ok("add_to_cart", dish_id="D0001")
        await other.ok("add_to_cart", dish_id="D0001")
        preview = await owner.ok("preview_order")
        cfm = {"confirmation_id": preview["confirmation_id"]}
        await other.refused("place_order", "CONFIRMATION_INVALID", **cfm)
        await owner.ok("place_order", **cfm)
        # Even after it became an order, another user cannot replay it.
        await other.refused("place_order", "CONFIRMATION_INVALID", **cfm)
        await other.refused("place_order", "CONFIRMATION_INVALID", confirmation_id="cfm_made_up")


async def test_ten_concurrent_places_create_one_order(connect, mint, sessions):
    token = await mint()
    async with connect(token=token) as agent:
        await agent.ok("add_to_cart", dish_id="D0001")
        preview = await agent.ok("preview_order")
        cfm = {"confirmation_id": preview["confirmation_id"]}
        orders = await asyncio.gather(*(agent.ok("place_order", **cfm) for _ in range(10)))
    assert len({order["order_id"] for order in orders}) == 1
    assert [order["idempotent_replay"] for order in orders].count(False) == 1
    assert await order_count(sessions, preview["confirmation_id"]) == 1


async def test_concurrent_adds_are_not_lost(connect):
    async with connect() as agent:
        await asyncio.gather(*(agent.ok("add_to_cart", dish_id="D0001") for _ in range(8)))
        preview = await agent.ok("preview_order")
    assert preview["items"][0]["quantity"] == 8


async def test_order_clears_chat_limits_and_is_audited(connect, sessions):
    async with connect() as agent:
        await agent.ok(
            "add_to_cart", dish_id="D0001", session_allergens=["gluten"], session_budget=400
        )
        preview = await agent.ok("preview_order")
        order = await agent.ok("place_order", confirmation_id=preview["confirmation_id"])
        cart = await agent.ok("add_to_cart", dish_id="D0003")
        assert cart["limits"]["allergens"] == []
        assert cart["limits"]["session_budget"] is None
        await agent.refused("add_to_cart", "DIET_VIOLATION", dish_id="D0002")
    async with sessions() as session:
        user_id = await session.scalar(select(Order.user_id).where(Order.id == order["order_id"]))
        rows = await session.scalars(
            select(AuditLog).where(AuditLog.user_id == user_id).order_by(AuditLog.created_at)
        )
        log = [(row.action, row.outcome, row.reason_code) for row in rows]
    assert log == [
        ("place_order", "allow", None),
        ("add_to_cart", "blocked", "DIET_VIOLATION"),
    ]
