"""Application factory. The server entry point is app/asgi.py."""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.errors import register_error_handlers
from app.api.routes import auth, cart, catalog, ops, orders
from app.api.routes import eval as eval_routes
from app.config import Settings, get_settings
from app.core.throttle import FailureThrottle
from app.db.session import create_engine, create_session_factory
from app.logging import RequestIdMiddleware, configure_logging
from app.mcp_server.server import build_mcp
from app.simulator.hub import OrderHub
from app.simulator.worker import OrderSimulator


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    configure_logging()
    engine = create_engine(settings.database_url.get_secret_value())
    sessions = create_session_factory(engine)
    hub = OrderHub()
    simulator = OrderSimulator(sessions, hub, settings.order_stage_seconds)
    mcp_server, mcp_app = build_mcp(sessions, settings, hub)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        simulation = asyncio.create_task(simulator.run())
        try:
            async with mcp_server.session_manager.run():
                yield
        finally:
            simulation.cancel()
            with suppress(asyncio.CancelledError):
                await simulation
            await engine.dispose()

    app = FastAPI(title="Twiggy Commerce API", version="0.1.0", lifespan=lifespan)
    app.state.settings = settings
    app.state.sessions = sessions
    app.state.hub = hub
    app.state.login_throttle = FailureThrottle(limit=10, window_seconds=60)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.allowed_origins,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["Mcp-Session-Id", "X-Request-Id"],
    )
    app.add_middleware(RequestIdMiddleware)
    register_error_handlers(app)
    for routes in (ops, eval_routes, auth, catalog, cart, orders):
        app.include_router(routes.router)
    # Last, because the MCP app is mounted at the root and serves /mcp itself.
    app.mount("/", mcp_app)
    return app
