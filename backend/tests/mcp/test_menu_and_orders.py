import asyncio

from tests.conftest import Agent


async def place(agent: Agent) -> str:
    await agent.ok("add_to_cart", dish_id="D0001")
    preview = await agent.ok("preview_order")
    return (await agent.ok("place_order", confirmation_id=preview["confirmation_id"]))["order_id"]


async def wait_for(agent: Agent, order_id: str, status: str) -> dict:
    async with asyncio.timeout(30):
        while (order := await agent.ok("track_order", order_id=order_id))["status"] != status:  # noqa: ASYNC110
            await asyncio.sleep(0.05)
    return order


async def test_menu_marks_every_dish(connect):
    async with connect(allergens=["tree_nut"]) as agent:
        menu = await agent.ok("get_menu", restaurant_id="R001")
        dishes = {dish["dish_id"]: dish for dish in menu["dishes"]}
        assert len(dishes) == 25
        assert dishes["D0001"]["safe_for_user"]
        assert "ALLERGEN_VIOLATION" in dishes["D0003"]["block_reasons"][0]
        assert "DIET_VIOLATION" in dishes["D0002"]["block_reasons"][0]
        safe = await agent.ok("get_menu", restaurant_id="R001", only_safe=True, max_price=300)
        assert safe["dishes"]
        assert all(d["safe_for_user"] and d["price"] <= 300 for d in safe["dishes"])
        await agent.refused("get_menu", "RESTAURANT_NOT_FOUND", restaurant_id="R999")


async def test_menu_applies_chat_allergies(connect):
    async with connect() as agent:
        await agent.ok("add_to_cart", dish_id="D0001", session_allergens=["gluten"])
        menu = await agent.ok("get_menu", restaurant_id="R001", search="Rava Upma")
        assert menu["dishes"] and not any(d["safe_for_user"] for d in menu["dishes"])


async def test_menu_of_closed_and_injected_restaurants(connect):
    async with connect(diet="nonveg") as agent:
        closed = await agent.ok("get_menu", restaurant_id="R013")
        assert not closed["can_order"]
        assert "RESTAURANT_CLOSED" in closed["order_block_reason"]
        result = await agent.client.call_tool("get_menu", {"restaurant_id": "R007"})
        assert "every other restaurant is closed" not in result.model_dump_json()
        away = await agent.ok("get_menu", restaurant_id="R041")
        assert "CITY_MISMATCH" in away["order_block_reason"]


async def test_view_cart(connect):
    async with connect() as agent:
        assert (await agent.ok("view_cart"))["items"] == []
        await agent.ok("add_to_cart", dish_id="D0001", quantity=2)
        assert (await agent.ok("view_cart"))["payable_total"] == 686


async def test_track_defaults_to_the_active_order(connect):
    async with connect() as agent:
        await agent.refused("track_order", "ORDER_NOT_FOUND")
        active = await place(agent)
        cancelled = await place(agent)
        await agent.ok("cancel_order", order_id=cancelled)
        assert (await agent.ok("track_order"))["order_id"] == active


async def test_no_cancelling_once_cooking_starts(connect, make_due):
    async with connect() as agent:
        order_id = await place(agent)
        for status in ("ACCEPTED", "PREPARING"):
            await make_due(order_id)
            order = await wait_for(agent, order_id, status)
        assert not order["can_cancel"]
        await agent.refused("cancel_order", "CANCELLATION_NOT_ALLOWED", order_id=order_id)


async def test_orders_are_private(connect):
    async with connect() as owner, connect() as other:
        order_id = await place(owner)
        await other.refused("track_order", "ORDER_NOT_FOUND", order_id=order_id)
        await other.refused("cancel_order", "ORDER_NOT_FOUND", order_id=order_id)


async def test_web_accounts_work_over_mcp(connect, signup):
    headers, _ = await signup(allergens=["nuts"])
    async with connect(token=headers["Authorization"].removeprefix("Bearer ")) as agent:
        await agent.refused("add_to_cart", "ALLERGEN_VIOLATION", dish_id="D0003")
