import pytest


async def test_signup_login_logout(http, signup):
    headers, email = await signup(allergens=["Peanuts"], default_budget=400)
    profile = (await http.get("/api/profile", headers=headers)).json()
    assert (profile["email"], profile["allergens"]) == (email, ["peanut"])

    credentials = {"email": email.upper(), "password": "correct horse"}
    login = await http.post("/api/auth/login", json=credentials)
    assert login.status_code == 200
    assert "password" not in login.text

    assert (await http.post("/api/auth/logout", headers=headers)).status_code == 204
    assert (await http.get("/api/profile", headers=headers)).status_code == 401
    # Logging out one device leaves the other signed in.
    other = {"Authorization": f"Bearer {login.json()['token']}"}
    assert (await http.get("/api/profile", headers=other)).status_code == 200


async def test_wrong_password_and_unknown_email_look_the_same(http, signup):
    _, email = await signup()
    responses = [
        await http.post("/api/auth/login", json={"email": address, "password": "nope nope"})
        for address in (email, f"missing-{email}")
    ]
    assert [r.status_code for r in responses] == [401, 401]
    assert responses[0].json() == responses[1].json()


async def test_repeated_failures_are_throttled(http, signup):
    _, email = await signup()
    for _ in range(10):
        await http.post("/api/auth/login", json={"email": email, "password": "nope nope"})
    blocked = await http.post("/api/auth/login", json={"email": email, "password": "correct horse"})
    assert blocked.status_code == 429


@pytest.mark.parametrize(
    ("changes", "status"),
    [
        ({"password": "hunter2"}, 422),
        ({"email": "not-an-email"}, 422),
        ({"diet": "keto"}, 422),
        ({"city": "Kolkata"}, 422),
        ({"allergens": ["sesame"]}, 422),
        ({"lat": 28.6, "lng": 77.2}, 422),
        ({"lat": 12.97}, 422),
    ],
)
async def test_bad_signups(http, changes, status):
    body = {
        "email": "bad@example.com",
        "password": "correct horse",
        "name": "Asha",
        "diet": "veg",
        "city": "Bengaluru",
        "address": "12 MG Road",
    } | changes
    response = await http.post("/api/auth/signup", json=body)
    assert response.status_code == status
    assert body["password"] not in response.text


async def test_duplicate_email(http, signup):
    _, email = await signup()
    body = {
        "email": email,
        "password": "another pass",
        "name": "B",
        "diet": "veg",
        "city": "Pune",
        "address": "Somewhere",
    }
    response = await http.post("/api/auth/signup", json=body)
    assert (response.status_code, response.json()["error"]["code"]) == (409, "EMAIL_TAKEN")


async def test_profile_update_changes_only_what_is_sent(http, signup):
    headers, _ = await signup(default_budget=400)
    after = (await http.patch("/api/profile", json={"diet": "jain"}, headers=headers)).json()
    assert (after["diet"], after["default_budget"], after["address"]) == ("jain", 400, "12 MG Road")
    after = (
        await http.patch("/api/profile", json={"default_budget": None}, headers=headers)
    ).json()
    assert after["default_budget"] is None
    after = (await http.patch("/api/profile", json={"city": "Pune"}, headers=headers)).json()
    assert (after["city"], after["address"]) == ("Pune", "City centre, Pune")


@pytest.mark.parametrize(
    "path",
    ["/api/profile", "/api/restaurants", "/api/restaurants/R001/menu", "/api/cart", "/api/orders"],
)
async def test_every_private_route_needs_a_token(http, path):
    assert (await http.get(path)).status_code == 401
