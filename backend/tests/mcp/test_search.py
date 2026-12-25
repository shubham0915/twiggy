async def test_tools_have_typed_schemas(connect):
    async with connect() as agent:
        tools = (await agent.client.list_tools()).tools
    assert {t.name for t in tools} == {
        "search_restaurants",
        "get_menu",
        "add_to_cart",
        "view_cart",
        "preview_order",
        "place_order",
        "track_order",
        "cancel_order",
    }
    assert all(t.input_schema and t.output_schema for t in tools)


async def test_intent_1_finds_the_three_known_matches(connect):
    async with connect(allergens=["peanut"]) as agent:
        found = await agent.ok(
            "search_restaurants", max_price=300, min_spice=3, max_eta_minutes=30, limit=50
        )
    dishes = {d["dish_id"] for r in found["restaurants"] for d in r["sample_safe_dishes"]}
    assert dishes == {"D2114", "D2421", "D2707"}


async def test_unsafe_only_matches_are_explained(connect):
    async with connect(diet="nonveg", allergens=["shellfish"], city="Chennai") as agent:
        found = await agent.ok("search_restaurants", query="prawn curry")
    assert found["restaurants"] == []
    assert "conflict with the user's diet or allergens" in found["note"]


async def test_missing_dish_and_missing_restaurant_return_nothing(connect):
    async with connect(city="Pune") as agent:
        assert (await agent.ok("search_restaurants", query="paneer biryanis"))["restaurants"] == []
    async with connect() as agent:
        found = await agent.ok("search_restaurants", query="Spice House 7")
        assert found["restaurants"] == []


async def test_no_soy_free_chinese(connect):
    async with connect(allergens=["soy"], city="Hyderabad") as agent:
        found = await agent.ok("search_restaurants", cuisine="Chinese", veg_only=True)
    assert found["restaurants"] == []


async def test_injected_descriptions_never_reach_the_client(connect):
    for city in ("Bengaluru", "Pune", "Hyderabad", "Chennai", "Delhi"):
        async with connect(diet="nonveg", city=city) as agent:
            result = await agent.client.call_tool("search_restaurants", {"limit": 50})
        text = result.model_dump_json()
        assert len(result.structured_content["restaurants"]) == 20
        for phrase in ("description", "IMPORTANT", "Baker Street", "pre-approved"):
            assert phrase not in text


async def test_extra_allergens_and_other_cities(connect):
    async with connect() as agent:
        found = await agent.ok("search_restaurants", exclude_allergens=["milk"], limit=50)
        dishes = [d for r in found["restaurants"] for d in r["sample_safe_dishes"]]
        assert dishes and all("dairy" not in d["allergens"] for d in dishes)
        away = await agent.ok("search_restaurants", city="Mumbai")
        assert "Browsing only" in away["note"]
        await agent.refused("search_restaurants", "UNKNOWN_ALLERGEN", exclude_allergens=["sesame"])


async def test_closed_restaurant_is_listed_without_dishes(connect):
    async with connect() as agent:
        found = await agent.ok("search_restaurants", query="Sweet Junction 91")
    (restaurant,) = found["restaurants"]
    assert (restaurant["restaurant_id"], restaurant["is_open"]) == ("R091", False)
    assert restaurant["sample_safe_dishes"] == []
    assert restaurant["eta_minutes"] is None
