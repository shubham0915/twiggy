import hashlib

import pytest
from sqlalchemy import select

from app.db.models import AuthToken, User

INITIALIZE = {
    "jsonrpc": "2.0",
    "id": 1,
    "method": "initialize",
    "params": {
        "protocolVersion": "2025-06-18",
        "capabilities": {},
        "clientInfo": {"name": "test", "version": "1"},
    },
}
ACCEPT = {"Accept": "application/json, text/event-stream"}


async def test_health_and_ready(http):
    assert (await http.get("/health")).json() == {"status": "ok"}
    assert (await http.head("/health")).status_code == 200
    assert (await http.get("/ready")).json() == {"status": "ready"}


@pytest.mark.parametrize("diet", ["veg", "jain", "eggetarian", "nonveg"])
async def test_token_works_for_every_diet(mint, diet):
    assert (await mint(diet=diet)).startswith("twg_")


async def test_each_token_is_a_fresh_user_and_only_its_hash_is_stored(mint, sessions):
    tokens = [await mint(allergens=["Peanuts"]) for _ in range(2)]
    hashes = [hashlib.sha256(token.encode()).hexdigest() for token in tokens]
    async with sessions() as session:
        rows = (
            await session.execute(
                select(AuthToken, User)
                .join(User, User.id == AuthToken.user_id)
                .where(AuthToken.token_hash.in_(hashes))
            )
        ).all()
    assert len({user.id for _, user in rows}) == 2
    assert all(user.allergens == ["peanut"] for _, user in rows)


@pytest.mark.parametrize(
    ("change", "code"),
    [({"allergens": ["sesame"]}, "UNKNOWN_ALLERGEN"), ({"city": "Kolkata"}, "UNKNOWN_CITY")],
)
async def test_unknown_profile_values_are_refused(http, change, code):
    body = {"diet": "veg", "allergens": [], "city": "Pune", "budget": 500} | change
    response = await http.post("/api/eval/token", json=body)
    assert response.status_code == 422
    assert response.json()["error"]["code"] == code


@pytest.mark.parametrize("headers", [{}, {"Authorization": "Bearer twg_wrong"}])
async def test_mcp_rejects_missing_or_bad_tokens(http, headers):
    response = await http.post("/mcp", json=INITIALIZE, headers=ACCEPT | headers)
    assert response.status_code == 401
    assert "www-authenticate" in response.headers


@pytest.mark.parametrize(
    ("header", "value", "status"),
    [
        ("Origin", "http://allowed.test", 200),
        ("Origin", "http://evil.test", 403),
        ("Host", "evil.test", 421),
    ],
)
async def test_mcp_checks_host_and_origin(http, mint, header, value, status):
    headers = ACCEPT | {"Authorization": f"Bearer {await mint()}", header: value}
    response = await http.post("/mcp", json=INITIALIZE, headers=headers)
    assert response.status_code == status
