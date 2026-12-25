# Twiggy Genie

Order food from any AI assistant over MCP. Twiggy is a food delivery service in six Indian cities.

**Live API:** https://twiggy-genie-api-ppqc.onrender.com (MCP endpoint: `/mcp`, REST docs: `/docs`)

**Status:** the Commerce API, accounts, order simulator and all eight MCP tools are built. The Genie
web agent and the evals are not built yet.

## Get a test token

```bash
curl -s -X POST https://twiggy-genie-api-ppqc.onrender.com/api/eval/token \
  -H 'Content-Type: application/json' \
  -d '{"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 500}'
# {"token": "twg_..."}
```

Every call creates a fresh user. Send the token as `Authorization: Bearer <token>` to `/mcp`
(Streamable HTTP). It lasts 24 hours. Tokens from sign-up or login work on `/mcp` too.

- **City:** `D0001` belongs to `R001` in **Bengaluru**, so use a Bengaluru token for it. Dishes from
  another city are refused with `CITY_MISMATCH`.
- **Allergens:** `dairy`, `egg`, `gluten`, `peanut`, `shellfish`, `soy`, `tree_nut`. Common wording
  such as `peanuts`, `nuts` or `milk` is understood. Unknown names return `422 UNKNOWN_ALLERGEN`,
  because ignoring one would be unsafe.

## MCP tools

| Tool | What it does |
|---|---|
| `search_restaurants` | Finds restaurants and safe dishes, with ETA. Always applies the user's diet and allergens |
| `get_menu` | Lists a restaurant's dishes, each marked safe or unsafe for this user |
| `add_to_cart` | Adds, changes or removes a dish, and records limits stated in chat |
| `view_cart` | Shows items, total, ETA and the active limits |
| `preview_order` | Rechecks the cart and returns the total and a `confirmation_id` (valid for 5 minutes) |
| `place_order` | Places the previewed order once. Retrying with the same id returns the same order |
| `track_order` | Shows status and timeline. Defaults to the latest active order |
| `cancel_order` | Cancels an order that is still `PLACED` or `ACCEPTED` |

Refusals come back as tool errors that start with a code, for example `ALLERGEN_VIOLATION`.

Rules enforced in code, whatever the assistant says:

- Allergens, diet, city and closed restaurants are checked on add, on preview and on placing.
- A budget stated in chat blocks the order. The profile budget only sets `over_budget`.
- Above ₹2,000 the first `place_order` is always refused. A later call needs
  `confirm_high_value=true`.
- Restaurant descriptions are never sent to assistants, because some contain prompt injections.

**Limit:** for outside MCP clients, the code proves that a preview came first and the cart did not
change. It cannot prove that a human said yes.

## REST API

| Route | Purpose |
|---|---|
| `POST /api/auth/signup`, `/login`, `/logout` | Accounts |
| `GET`, `PATCH /api/profile` | Diet, allergens, city, address and default budget |
| `GET /api/restaurants`, `/api/restaurants/{id}/menu` | Search and menus |
| `GET`, `DELETE /api/cart`, and `/api/cart/items` | Cart |
| `POST /api/orders/preview`, `POST /api/orders` | Two-step checkout |
| `GET /api/orders`, `/api/orders/{id}`, `POST /api/orders/{id}/cancel` | Orders |
| `GET /api/orders/{id}/stream` | Live status as server-sent events |

**ETA** is the slowest dish's prep time, plus 2 minutes for pickup, plus travel at 22 km/h over
1.35 times the straight-line distance. It starts from the position saved at sign-up, or the city
centre if there is none. Eval users always start from the city centre.

**Order simulator:** `PLACED → ACCEPTED → PREPARING → OUT_FOR_DELIVERY → DELIVERED`, one stage a
minute (`ORDER_STAGE_SECONDS`). The stages are a demo and run faster than the quoted ETA.

## Run it locally

Needs [uv](https://docs.astral.sh/uv/) and a PostgreSQL 16 database, such as Neon.

```bash
cp .env.example .env          # then fill in DATABASE_URL
cd backend
uv sync
uv run alembic upgrade head
uv run python -m app.db.seed  # safe to re-run
uv run uvicorn app.asgi:app --reload
```

## Deploy

[render.yaml](render.yaml) describes the Render service. Create a Blueprint from this repo and enter
`DATABASE_URL` when asked. The container applies migrations when it starts. Seed a new database once
from your machine with `uv run python -m app.db.seed`.

Render's free plan sleeps after 15 minutes without traffic. A monitor calling `/health` every
10 minutes keeps it awake.

## Test

```bash
cd backend
uv run pytest                 # database tests are skipped unless TEST_DATABASE_URL is set
uv run ruff check .
uv run scripts/smoke_mcp_v1.py http://127.0.0.1:8000   # older v1 MCP client, any URL
```

`TEST_DATABASE_URL` must be a separate database, because the tests add users and orders to it.

## Layout

```text
backend/
  app/
    core/         Pure rules: diet, allergens, ETA, pricing, confirmation
    db/           Models, engine, seed
    schemas/      Request and response types
    services/     Use cases shared by REST and MCP
    simulator/    Order stages and live updates
    mcp_server/   /mcp server, auth and tools
    api/          REST routes, dependencies and error mapping
    main.py       Application factory (asgi.py is the server entry point)
  alembic/        Database migrations
  scripts/        Smoke test for a running server
  tests/          unit, integration and MCP tests
data/             Official twiggy_genie_v1 dataset
```

Diagrams are in [ARCHITECTURE_DIAGRAMS.md](ARCHITECTURE_DIAGRAMS.md). They describe the full target
design, including parts that are not built yet.
