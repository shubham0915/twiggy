"""Runs the real app over HTTP against TEST_DATABASE_URL (a disposable Postgres).

Tests only add users and orders; they never drop or truncate anything.
"""

import asyncio
import os
import socket
import subprocess
import sys
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from uuid import uuid4

import httpx2
import pytest
import uvicorn
from dotenv import dotenv_values
from mcp.client.client import Client
from mcp.client.streamable_http import streamable_http_client
from sqlalchemy import update

from app.config import REPO_ROOT, Settings
from app.db.models import Order
from app.db.session import create_engine, create_session_factory
from app.main import create_app

BACKEND = REPO_ROOT / "backend"


@pytest.fixture(scope="session")
def database_url() -> str:
    env = {**dotenv_values(REPO_ROOT / ".env"), **os.environ}
    url = env.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("TEST_DATABASE_URL is not set, so database tests did not run")
    if url == env.get("DATABASE_URL"):
        pytest.exit("TEST_DATABASE_URL must not be the same database as DATABASE_URL", 1)
    for command in (["alembic", "upgrade", "head"], ["app.db.seed"]):
        subprocess.run(  # noqa: S603
            [sys.executable, "-m", *command],
            cwd=BACKEND,
            env={**os.environ, "DATABASE_URL": url},
            check=True,
        )
    return url


@pytest.fixture(scope="session")
async def sessions(database_url):
    engine = create_engine(database_url)
    yield create_session_factory(engine)
    await engine.dispose()


@pytest.fixture(scope="session")
def unused_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


@pytest.fixture(scope="session")
def app(database_url, unused_port):
    settings = Settings(
        _env_file=None,
        database_url=database_url,
        public_base_url=f"http://127.0.0.1:{unused_port}",
        allowed_hosts=[],
        allowed_origins=["http://allowed.test"],
        # Long enough that orders only move when a test asks for it.
        order_stage_seconds=3600,
    )
    return create_app(settings)


@pytest.fixture(scope="session")
async def base_url(app, unused_port) -> AsyncIterator[str]:
    server = uvicorn.Server(
        uvicorn.Config(app, port=unused_port, log_level="warning", lifespan="on")
    )
    task = asyncio.create_task(server.serve())
    while not server.started:
        if task.done():
            task.result()
        await asyncio.sleep(0.02)
    yield f"http://127.0.0.1:{unused_port}"
    server.should_exit = True
    await task


@pytest.fixture(scope="session")
async def http(base_url) -> AsyncIterator[httpx2.AsyncClient]:
    async with httpx2.AsyncClient(base_url=base_url, timeout=30) as client:
        yield client


@pytest.fixture
def mint(http) -> Callable[..., Awaitable[str]]:
    async def _mint(diet="veg", allergens=(), city="Bengaluru", budget=500) -> str:
        body = {"diet": diet, "allergens": list(allergens), "city": city, "budget": budget}
        response = await http.post("/api/eval/token", json=body)
        assert response.status_code == 200, response.text
        return response.json()["token"]

    return _mint


class Agent:
    """A user talking to /mcp through the official client."""

    def __init__(self, client: Client) -> None:
        self.client = client

    async def ok(self, tool: str, **arguments) -> dict:
        result = await self.client.call_tool(tool, arguments)
        assert not result.is_error, result.content
        return result.structured_content

    async def refused(self, tool: str, code: str, **arguments) -> str:
        result = await self.client.call_tool(tool, arguments)
        assert result.is_error, f"Expected {code}, got {result.structured_content}"
        text = result.content[0].text
        assert code in text
        return text


@pytest.fixture
def connect(base_url, mint):
    """`async with connect(diet=..., ...) as agent:` creates a fresh user, or reuses `token`."""

    @asynccontextmanager
    async def _connect(token: str | None = None, **profile) -> AsyncIterator[Agent]:
        token = token or await mint(**profile)
        async with httpx2.AsyncClient(
            headers={"Authorization": f"Bearer {token}"}, timeout=30
        ) as http_client:
            transport = streamable_http_client(f"{base_url}/mcp", http_client=http_client)
            async with Client(transport) as client:
                yield Agent(client)

    return _connect


@pytest.fixture
def make_due(app, sessions):
    """Make one order's next stage due now, and wake the simulator."""

    async def _make_due(order_id: str) -> None:
        async with sessions() as session:
            await session.execute(
                update(Order)
                .where(Order.id == order_id)
                .values(next_transition_at=datetime.now(UTC))
            )
            await session.commit()
        app.state.hub.schedule_changed.set()

    return _make_due


@pytest.fixture
def signup(http):
    """Create an account and return (auth headers, email)."""

    async def _signup(**changes) -> tuple[dict[str, str], str]:
        body = {
            "email": f"{uuid4().hex}@example.com",
            "password": "correct horse",
            "name": "Asha",
            "diet": "veg",
            "allergens": [],
            "city": "Bengaluru",
            "address": "12 MG Road",
        } | changes
        response = await http.post("/api/auth/signup", json=body)
        assert response.status_code == 201, response.text
        return {"Authorization": f"Bearer {response.json()['token']}"}, body["email"]

    return _signup
