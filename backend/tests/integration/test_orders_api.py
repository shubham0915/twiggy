"""The REST side of ordering, including live tracking."""

import asyncio
import json

STAGES = ["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"]


async def place(http, headers, dish_id="D0001") -> str:
    added = await http.post("/api/cart/items", json={"dish_id": dish_id}, headers=headers)
    assert added.status_code == 200, added.text
    preview = (await http.post("/api/orders/preview", headers=headers)).json()
    order = await http.post(
        "/api/orders", json={"confirmation_id": preview["confirmation_id"]}, headers=headers
    )
    assert order.status_code == 201, order.text
    return order.json()["order_id"]


async def statuses(response):
    async for line in response.aiter_lines():
        if line.startswith("data: "):
            yield json.loads(line.removeprefix("data: "))["status"]


async def test_cart_routes(http, signup):
    headers, _ = await signup()
    await http.post("/api/cart/items", json={"dish_id": "D0001"}, headers=headers)
    cart = (await http.patch("/api/cart/items/D0001", json={"quantity": 2}, headers=headers)).json()
    assert cart["payable_total"] == 686
    await http.post("/api/cart/items", json={"dish_id": "D0005"}, headers=headers)
    cart = (await http.delete("/api/cart/items/D0001", headers=headers)).json()
    assert [item["dish_id"] for item in cart["items"]] == ["D0005"]
    assert (await http.delete("/api/cart", headers=headers)).json()["items"] == []
    assert (await http.get("/api/cart", headers=headers)).json()["payable_total"] == 0


async def test_rest_has_the_same_guardrails(http, signup):
    headers, _ = await signup(allergens=["nuts"])
    for dish_id, code in (("D0003", "ALLERGEN_VIOLATION"), ("D0002", "DIET_VIOLATION")):
        response = await http.post("/api/cart/items", json={"dish_id": dish_id}, headers=headers)
        assert (response.status_code, response.json()["error"]["code"]) == (409, code)


async def test_search_and_menu_routes(http, signup):
    headers, _ = await signup()
    found = await http.get("/api/restaurants?query=dosa&max_price=300", headers=headers)
    assert found.json()["restaurants"]
    assert "description" not in found.text
    assert (await http.get("/api/restaurants/R999/menu", headers=headers)).status_code == 404


async def test_live_tracking_reaches_delivered(http, signup, make_due):
    headers, _ = await signup()
    order_id = await place(http, headers)
    seen = []
    async with asyncio.timeout(60):
        async with http.stream("GET", f"/api/orders/{order_id}/stream", headers=headers) as live:
            assert live.headers["content-type"].startswith("text/event-stream")
            async for status in statuses(live):
                seen.append(status)
                if status != "DELIVERED":
                    await make_due(order_id)
    assert seen == STAGES
    order = (await http.get(f"/api/orders/{order_id}", headers=headers)).json()
    assert [event["status"] for event in order["timeline"]] == STAGES
    assert order["is_finished"] and not order["can_cancel"]


async def test_cancel_is_pushed_and_repeatable(http, signup):
    headers, _ = await signup()
    order_id = await place(http, headers)
    async with asyncio.timeout(60):
        async with http.stream("GET", f"/api/orders/{order_id}/stream", headers=headers) as live:
            updates = statuses(live)
            assert await anext(updates) == "PLACED"
            url = f"/api/orders/{order_id}/cancel"
            cancelled = await http.post(url, json={"reason": "Changed my mind"}, headers=headers)
            assert cancelled.json()["cancel_reason"] == "Changed my mind"
            assert await anext(updates) == "CANCELLED"
    again = await http.post(url, json={}, headers=headers)
    assert again.status_code == 200
    assert [e["status"] for e in again.json()["timeline"]] == ["PLACED", "CANCELLED"]


async def test_users_cannot_see_or_cancel_each_others_orders(http, signup):
    owner, _ = await signup()
    other, _ = await signup()
    order_id = await place(http, owner)
    assert (await http.get(f"/api/orders/{order_id}", headers=other)).status_code == 404
    assert (await http.get(f"/api/orders/{order_id}/stream", headers=other)).status_code == 404
    cancel = await http.post(f"/api/orders/{order_id}/cancel", json={}, headers=other)
    assert cancel.status_code == 404
    assert (await http.get("/api/orders", headers=other)).json() == []
    assert len((await http.get("/api/orders", headers=owner)).json()) == 1


async def test_moving_city_blocks_the_old_cart(http, signup):
    headers, _ = await signup()
    await http.post("/api/cart/items", json={"dish_id": "D0001"}, headers=headers)
    await http.patch("/api/profile", json={"city": "Pune"}, headers=headers)
    response = await http.post("/api/orders/preview", headers=headers)
    assert response.json()["error"]["code"] == "CITY_MISMATCH"


async def test_new_address_makes_the_preview_stale(http, signup):
    headers, _ = await signup()
    await http.post("/api/cart/items", json={"dish_id": "D0001"}, headers=headers)
    preview = (await http.post("/api/orders/preview", headers=headers)).json()
    await http.patch("/api/profile", json={"address": "99 New Street"}, headers=headers)
    response = await http.post(
        "/api/orders", json={"confirmation_id": preview["confirmation_id"]}, headers=headers
    )
    assert response.json()["error"]["code"] == "CONFIRMATION_STALE"
