# Twiggy Genie — Architectural Diagrams (v2 · Python / FastAPI / LangGraph)

> Visual spec for the Twiggy backend, MCP server and Genie agent.  
> Status: target design. See `README.md` for what is built so far. Stack: `Python 3.12`, `FastAPI` (`--workers 1`), `mcp>=2` (`MCPServer`), `LangGraph`, `Pydantic v2`, `gemini-3.5-flash-lite`, `SQLAlchemy 2.0 Async`, `Neon PostgreSQL`, `Next.js` (plain UI early, polish last).

## Diagram Index

1. [D1 — High-Level System Architecture & Trust Boundaries](#d1--high-level-system-architecture--trust-boundaries)
2. [D2 — Database Entity-Relationship (ER) Schema](#d2--database-entity-relationship-er-schema)
3. [D3 — Automated Eval Token & External MCP Client Flow](#d3--automated-eval-token--external-mcp-client-flow)
4. [D4 — Two-Phase Order Commit & High-Value Gate State Machine](#d4--two-phase-order-commit--high-value-gate-state-machine)
5. [D5 — Defense-in-Depth Guardrail Pipeline](#d5--defense-in-depth-guardrail-pipeline)
6. [D6 — Genie LangGraph State Machine (Exact 7 Nodes + Fast-Path)](#d6--genie-langgraph-state-machine-exact-7-nodes--fast-path)
7. [D7 — Order Lifecycle Simulator & Real-Time SSE Push](#d7--order-lifecycle-simulator--real-time-sse-push)
8. [D8 — Production Deployment Topology](#d8--production-deployment-topology)
9. [D9 — Streaming SSE Event Protocol (FastAPI -> Next.js)](#d9--streaming-sse-event-protocol-fastapi---nextjs)

---

## D1 — High-Level System Architecture & Trust Boundaries

```mermaid
flowchart TB
    subgraph UNTRUSTED["Untrusted Zone (Clients & External LLMs)"]
        WEB_USER["User (Browser / Hinglish)"]
        EXT_MCP["External MCP Clients (Claude Desktop, Cursor, MCP Inspector)"]
        EVAL_HARNESS["Evaluator Test Harness (Hidden 15 Tasks)"]
    end

    subgraph FRONTEND["Frontend Layer (Vercel)"]
        WEB_APP["Next.js App Router + Tailwind (Plain Chat + Cart Early, Polish Last)"]
    end

    subgraph BACKEND["Single-Worker Python Container (FastAPI + Uvicorn --workers 1)"]
        MW["Middleware (Bearer SHA-256 Auth, Rate Limit, CORS, allowed_hosts + allowed_origins, Structlog)"]
        REST["Commerce REST API (/api/auth, /api/profile, /api/restaurants, /api/cart, /api/orders, /api/eval/token, /api/chat)"]
        MCP_SRV["Twiggy MCP Server (/mcp · mcp>=2 MCPServer · Stateless Streamable HTTP · 8 Typed Tools)"]
        LG["Genie Agent (7-Node LangGraph + Pydantic v2 · gemini-3.5-flash-lite + Fallback)"]
        SIM["Order Simulator (asyncio worker · polls only while orders are active · FOR UPDATE SKIP LOCKED)"]
        SSE_HUB["In-Memory SSE Hub (asyncio.Queue · Single Instance)"]
        SVC["Services (auth, catalog, cart, order, memory, audit)"]
    end

    subgraph CORE["Trusted Deterministic Core (app/core — Zero I/O, Pure Python)"]
        DIET["diet.py (eggetarian/veg/jain/nonveg + Allergen Synonyms + Union)"]
        PRICE["pricing.py (Subtotal + Env Fees/GST Default 0)"]
        ETA["eta.py (Haversine x 1.35 / 22 km/h + 2m + max prep)"]
        CONF["confirmation.py (SHA-256 Fingerprint, TTL, > Rs 2000 Flag)"]
    end

    subgraph DATA["Persistence (Neon PostgreSQL)"]
        DB[("PostgreSQL 16 (SQLAlchemy 2.0 Async + asyncpg + Alembic)")]
    end

    WEB_USER --> WEB_APP
    WEB_APP -- "HTTPS + Bearer / OpenAPI Types" --> REST
    WEB_APP -- "SSE Order Tracking" --> SSE_HUB
    EXT_MCP -- "Streamable HTTP + Bearer" --> MCP_SRV
    EVAL_HARNESS -- "POST /api/eval/token" --> REST
    EVAL_HARNESS -- "Streamable HTTP + Bearer" --> MCP_SRV
    LG -- "Calls Same /mcp (7 Tools; place_order NOT bound to LLM!)" --> MCP_SRV

    REST --> MW
    MCP_SRV --> MW
    MW --> SVC
    REST --> LG
    SVC --> CORE
    SVC --> DB
    SIM --> DB
    SIM --> SSE_HUB
```

---

## D2 — Database Entity-Relationship (ER) Schema

Key v2 additions: `carts` persists **`session_allergens`**, **`session_diet`**, and replaceable **`session_budget`**. Budget clears on order placement or cart reset; allergens/diet clear only on order placement or a new chat; B-tree indexes only (no premature GIN index on 3,000 dishes).

```mermaid
erDiagram
    USERS {
        uuid id PK
        text email UK "nullable for eval users"
        text password_hash "argon2id, nullable for eval users"
        text name
        text diet "veg | jain | eggetarian | nonveg"
        jsonb allergens "string[]"
        text city
        text address_text
        double lat
        double lng
        int default_budget "INR; warning only"
        boolean is_eval_user
        timestamp created_at
    }

    AUTH_TOKENS {
        uuid id PK
        uuid user_id FK
        text token_hash UK "SHA-256 of opaque bearer token"
        text label "web | eval | cli"
        timestamp expires_at
        timestamp revoked_at
        timestamp created_at
    }

    RESTAURANTS {
        text id PK "R001..R120 (exact dataset ID)"
        text name
        text city
        text cuisine
        text description "stored in DB only; OMITTED from MCP tool outputs!"
        double lat
        double lng
        double rating
        text open_hours
        boolean is_open "authoritative order gate"
        int price_band "1..3"
    }

    DISHES {
        text id PK "D0001..D3000 (exact dataset ID)"
        text restaurant_id FK
        text name
        text veg_type "veg | egg | nonveg"
        boolean jain_friendly
        int spice_level "0..5"
        jsonb allergens "string[]"
        int price "INR"
        int prep_minutes
        double rating
    }

    CARTS {
        uuid id PK
        uuid user_id UK, FK "one active cart per user"
        text restaurant_id FK "nullable when empty; prevents mixed carts"
        jsonb session_allergens "tightening-only union w/ profile; cleared on order or new chat only"
        text session_diet "nullable; tightening-only vs profile; cleared on order or new chat only"
        int session_budget "nullable; REPLACEABLE mid-chat; hard block; cleared on order/reset"
        int version "incremented on every mutation"
        timestamp updated_at
    }

    CART_ITEMS {
        uuid id PK
        uuid cart_id FK
        text dish_id FK
        int quantity "1..50"
        timestamp created_at
    }

    ORDER_CONFIRMATIONS {
        text id PK "cfm_<random>"
        uuid user_id FK
        uuid cart_id FK
        int cart_version
        text cart_fingerprint "SHA-256 canonical items+qty+address+total"
        int subtotal
        int delivery_fee "default 0"
        int packaging_fee "default 0"
        int gst "default 0"
        int payable_total
        int eta_minutes
        boolean requires_high_value_ack "true when payable_total > 2000"
        timestamp high_value_prompted_at "null until first place_order is refused"
        text address_snapshot "always from user profile"
        timestamp expires_at "created_at + 5 min"
        timestamp used_at "null until atomic consume"
        timestamp created_at
    }

    ORDERS {
        text id PK "ord_<random>"
        uuid user_id FK
        text restaurant_id FK
        text confirmation_id UK, FK "supports idempotent replay!"
        text status "PLACED|ACCEPTED|PREPARING|OUT_FOR_DELIVERY|DELIVERED|CANCELLED"
        jsonb items_snapshot
        int subtotal
        int delivery_fee
        int packaging_fee
        int gst
        int payable_total
        int eta_minutes
        text address_snapshot
        text cancel_reason
        timestamp next_transition_at
        timestamp created_at
        timestamp updated_at
    }

    ORDER_EVENTS {
        uuid id PK
        text order_id FK
        text status
        text message
        timestamp created_at
    }

    CONVERSATIONS {
        uuid id PK
        uuid user_id FK
        text title
        jsonb messages
        text awaiting_confirmation_id "set only when the last reply was that preview or re-ask"
        text awaiting_step "preview | high_value"
        timestamp updated_at
    }

    AUDIT_LOGS {
        uuid id PK
        uuid user_id FK
        text source "mcp | rest | genie | eval"
        text action
        text outcome "allow | blocked"
        text reason_code "CITY_MISMATCH | ALLERGEN_VIOLATION | DIET_VIOLATION | BUDGET_EXCEEDED | RESTAURANT_CLOSED | ..."
        jsonb metadata
        timestamp created_at
    }

    USERS ||--o{ AUTH_TOKENS : has
    USERS ||--|| CARTS : owns
    USERS ||--o{ ORDER_CONFIRMATIONS : previews
    USERS ||--o{ ORDERS : places
    USERS ||--o{ CONVERSATIONS : chats
    USERS ||--o{ AUDIT_LOGS : triggers
    RESTAURANTS ||--|{ DISHES : serves
    RESTAURANTS ||--o{ CARTS : scopes
    RESTAURANTS ||--o{ ORDERS : fulfills
    CARTS ||--o{ CART_ITEMS : contains
    DISHES ||--o{ CART_ITEMS : referenced_by
    ORDER_CONFIRMATIONS ||--o| ORDERS : commits
    ORDERS ||--|{ ORDER_EVENTS : tracks
```

---

## D3 — Automated Eval Token & External MCP Client Flow

Note: `D0001` belongs to `R001` (**Bengaluru**), so eval examples and tests use `"city": "Bengaluru"`; cross-city requests fail cleanly with `CITY_MISMATCH`.

```mermaid
sequenceDiagram
    autonumber
    participant Client as Eval Harness / Claude Desktop / Cursor
    participant API as POST /api/eval/token
    participant DB as PostgreSQL (asyncpg)
    participant MCP as /mcp (mcp>=2 MCPServer Stateless HTTP)
    participant Core as Services + app/core

    Client->>API: {"diet":"veg","allergens":["peanut"],"city":"Bengaluru","budget":500}
    API->>DB: INSERT fresh user (city centroid) + SHA-256(token) + empty cart
    API-->>Client: 200 {"token": "twg_..."}

    Client->>MCP: initialize (Authorization: Bearer twg_...)
    MCP->>DB: Hash bearer token -> load AuthUser (else 401 WWW-Authenticate)
    MCP-->>Client: Capabilities + 8 typed tools

    Client->>MCP: search_restaurants({city:"Bengaluru", veg_only:true})
    MCP->>Core: City filter + ETA + omit restaurant description
    MCP-->>Client: structuredContent (authoritative is_open + total_open_in_city)

    Client->>MCP: get_menu({restaurant_id:"R001"})
    MCP->>Core: Annotate safe_for_user & block_reasons (no description!)
    MCP-->>Client: Menu items

    Client->>MCP: add_to_cart({dish_id:"D0001", quantity:1})
    MCP->>Core: Check CITY_MISMATCH + is_open + profile UNION session diet/allergens + session budget
    MCP-->>Client: Updated cart (fees default 0) + payable_total

    Client->>MCP: preview_order({})
    MCP->>Core: Re-validate + SHA-256 fingerprint + INSERT order_confirmations (TTL 5m)
    MCP-->>Client: {confirmation_id:"cfm_...", payable_total, over_budget, requires_high_value_ack}

    opt payable_total > 2000
        Client->>MCP: place_order({confirmation_id:"cfm_..."})
        MCP->>DB: Commit high_value_prompted_at
        MCP-->>Client: ToolError HIGH_VALUE_CONFIRMATION_REQUIRED (always, on the first call)
    end

    Client->>MCP: place_order({confirmation_id:"cfm_...", confirm_high_value})
    MCP->>Core: Tx: SELECT cart FOR UPDATE -> idempotent replay check -> consume cfm -> insert order -> clear cart & session limits
    MCP-->>Client: {order_id:"ord_...", status:"PLACED", idempotent_replay:false}
```

---

## D4 — Two-Phase Order Commit & High-Value Gate State Machine

```mermaid
stateDiagram-v2
    [*] --> EmptyCart
    EmptyCart --> ActiveCart : add_to_cart passes city + open + diet/allergen + session budget gates
    ActiveCart --> ActiveCart : add / set qty / swap / update session_budget (bumps cart.version)
    ActiveCart --> EmptyCart : remove last item / reset cart (clears budget, KEEPS session allergens + diet)

    ActiveCart --> PreviewedStandard : preview_order (payable_total <= 2000)
    ActiveCart --> PreviewedHighValue : preview_order (payable_total > 2000)

    PreviewedStandard --> ActiveCart : cart mutated (SHA-256 fingerprint stale)
    PreviewedHighValue --> ActiveCart : cart mutated (SHA-256 fingerprint stale)

    PreviewedStandard --> Expired : TTL > 5 min
    PreviewedHighValue --> Expired : TTL > 5 min
    Expired --> ActiveCart : call preview_order again

    PreviewedStandard --> OrderPlaced : place_order(valid cfm_id, FOR UPDATE lock, all checks pass)
    PreviewedHighValue --> HighValuePrompted : first place_order ALWAYS refused (commits high_value_prompted_at)
    HighValuePrompted --> HighValuePrompted : retry without confirm_high_value=true is refused
    HighValuePrompted --> OrderPlaced : later place_order(valid cfm_id, confirm_high_value=true, FOR UPDATE lock)
    HighValuePrompted --> ActiveCart : cart mutated (SHA-256 fingerprint stale)
    HighValuePrompted --> Expired : TTL > 5 min

    OrderPlaced --> OrderPlaced : retry w/ same (user_id, cfm_id) -> idempotent replay!
    OrderPlaced --> [*] : clear cart + session limits + seed PLACED event
```

---

## D5 — Defense-in-Depth Guardrail Pipeline

```mermaid
flowchart LR
    subgraph SRC["Injection Vector Eliminated"]
        RAW["DB restaurant.description (R007, R023, R041, R058, R077, R096, R111, R118)"]
        DROP["OMITTED from MCP search_restaurants & get_menu outputs!"]
    end

    subgraph GENIE_LOCK["Genie-Only Consent Lock"]
        NO_TOOL["place_order NOT bound to Genie LLM (Python runs it on button / exact 'yes' right after that preview only)"]
    end

    subgraph HARD["Hard Python Code Gates (Shared by REST & External MCP)"]
        G1["Auth Isolation (user_id from SHA-256 token)"]
        G2["Address Lock (always from users table; no address tool arg)"]
        G3["City Gate (restaurant.city == user.city else CITY_MISMATCH)"]
        G4["Open Gate (is_open == True; safe at any hour)"]
        G5["Diet + Allergen + Budget Gate (synonyms normalized; profile UNION session limits; session budget hard, profile budget warns)"]
        G6["Confirmation Gate (FOR UPDATE cart lock + hash + TTL + single-use + idempotent replay)"]
        G7["High-Value Gate (> Rs 2000: first call always refused, later call needs confirm_high_value=True)"]
    end

    subgraph OUT["Outcome"]
        ALLOW["Commit DB Tx + audit_logs(allow)"]
        BLOCK["ToolError(CODE: reason) + safe alternatives + audit_logs(blocked)"]
    end

    RAW --> DROP
    NO_TOOL --> G1
    G1 --> G2 --> G3 --> G4 --> G5 --> G6 --> G7
    G7 -- "Pass" --> ALLOW
    G3 -- "Fail" --> BLOCK
    G4 -- "Fail" --> BLOCK
    G5 -- "Fail" --> BLOCK
    G6 -- "Fail" --> BLOCK
    G7 -- "Fail" --> BLOCK
```

---

## D6 — Genie LangGraph State Machine (Exact 7 Nodes + Fast-Path)

**7 nodes total**, **only 2 call the LLM** (`classify_and_route`, `agent_reason_and_act`), and **`place_order` is never exposed to the LLM!**

```mermaid
flowchart TD
    START(["User Message (POST /api/chat)"]) --> N1["1. hydrate_context (Python · asyncio.gather: profile, cart+session limits, orders, pending cfm_id)"]
    N1 --> N2["2. fast_path_router (Python · <5ms · $0 LLM)"]

    N2 -- "Exact 'yes'/'haan' + last reply was that preview or re-ask" --> N7["7. execute_order_and_track (Python · NO LLM · place_order + SSE URL)"]
    N2 -- "Empty cart + 'make it two'" --> N4["4. ask_clarifying (ONE concise question)"]
    N2 -- "'track my order'" --> N7
    N2 -- "Everything else" --> N3["3. classify_and_route (LLM #1 · Pydantic v2 IntentClassification)"]

    N3 -- "unsafe / allergen or diet violation" --> N5["5. refuse_and_suggest (MCP safe search + refusal)"]
    N3 -- "ambiguous + empty context" --> N4
    N3 -- "order / search / cart_edit / cancel" --> N6["6. agent_reason_and_act (LLM #2 · 7 MCP tools · NO place_order! · max_steps=6)"]

    N7 -- "first yes above Rs 2000" --> REASK["Re-ask showing the amount, wait for second yes"]
    REASK --> END
    N6 -- "zero matches: say so + safe same-city alternatives" --> END
    N6 -- "preview created -> wait for 'yes' / button" --> END(["SSE 'done' + Order Preview Card / Streamed Reply"])
    N6 -- "normal reply" --> END
    N4 --> END
    N5 --> END
    N7 --> END
```

---

## D7 — Order Lifecycle Simulator & Real-Time SSE Push

Runs in the **single-worker (`--workers 1`)** FastAPI process (`asyncio.Queue` hub in memory; `FOR UPDATE SKIP LOCKED` in Postgres for crash safety).

```mermaid
sequenceDiagram
    autonumber
    participant UI as Next.js Web App
    participant SSE as GET /api/orders/{id}/stream
    participant SIM as asyncio Simulator Worker (3s tick)
    participant DB as PostgreSQL

    UI->>SSE: Open SSE stream (Bearer auth)
    SSE->>DB: Verify order.user_id == auth_user.id (else 404)
    SSE-->>UI: event: status {status:"PLACED", eta_minutes, timeline}

    Note over SIM,DB: Idle with no DB polling when no orders are active, place_order wakes it
    loop Every 3s tick while orders are active
        SIM->>DB: SELECT ... WHERE next_transition_at <= NOW() AND status NOT IN ('DELIVERED','CANCELLED') FOR UPDATE SKIP LOCKED
        SIM->>DB: Advance status + INSERT order_events + set next_transition_at
        SIM->>SSE: Publish via in-memory asyncio.Queue hub
        SSE-->>UI: event: status {status:"ACCEPTED" | "PREPARING" | "OUT_FOR_DELIVERY" | "DELIVERED"}
    end

    Note over UI,SSE: cancel_order allowed in PLACED & ACCEPTED only
```

---

## D8 — Production Deployment Topology

```mermaid
flowchart LR
    CLIENT["Browser / Eval Harness / Claude Desktop / Cursor"] -->|"HTTPS"| VERCEL["Vercel (Next.js App Router + Tailwind)"]
    VERCEL -->|"REST + SSE Streaming"| API_HOST["Railway, always on (Docker · Python 3.12 · Uvicorn --workers 1 · ALLOWED_HOSTS + ALLOWED_ORIGINS)"]
    CLIENT -->|"Direct /mcp & /api/eval/token"| API_HOST
    API_HOST -->|"Pooled SSL (asyncpg, statement_cache_size=0)"| NEON["Neon PostgreSQL"]
    API_HOST -->|"Tool Calls + Stream"| LLM["gemini-3.5-flash-lite (Fallback: OpenRouter / Groq)"]
```

*(Multi-replica upgrade path: replace in-memory `asyncio.Queue` hub with Postgres `LISTEN/NOTIFY` or Redis pub/sub.)*

---

## D9 — Streaming SSE Event Protocol (FastAPI -> Next.js)

Headers: `Content-Type: text/event-stream`, `Cache-Control: no-cache, no-transform`, `X-Accel-Buffering: no`, `: keepalive\n\n` every `15s`.

```mermaid
sequenceDiagram
    autonumber
    participant UI as Next.js (fetch ReadableStream)
    participant API as POST /api/chat (FastAPI)
    participant LG as 7-Node LangGraph + MCP Client

    UI->>API: POST /api/chat {conversation_id, message} (Bearer)
    API-->>UI: event: meta {conversation_id, trace_id}
    API-->>UI: event: node {name:"hydrate_context", status:"ok"}
    API-->>UI: event: node {name:"fast_path_router", status:"ok"}
    API->>LG: Execute routed node
    opt Tool called
        API-->>UI: event: tool_call {id, name, args}
        API-->>UI: event: tool_result {id, name, latency_ms, status:"ok"|"blocked", summary}
    end
    opt Cart mutated
        API-->>UI: event: cart_updated {cart}
    end
    opt Preview created
        API-->>UI: event: order_preview {confirmation_id, payable_total, over_budget, requires_high_value_ack, expires_at}
    end
    loop Token streaming
        API-->>UI: event: token {delta}
    end
    opt Order placed (via exact 'yes' right after the preview, second 'yes' above Rs 2000)
        API-->>UI: event: order_placed {order_id, status:"PLACED", sse_url}
    end
    API-->>UI: event: done {tokens_in, tokens_out, estimated_cost_usd, total_latency_ms}
```
