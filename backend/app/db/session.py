"""Async engine and sessions, safe behind a transaction pooler such as Neon's."""

import ssl
from typing import Any
from uuid import uuid4

from sqlalchemy.engine import URL, make_url
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

SessionFactory = async_sessionmaker[AsyncSession]


def asyncpg_url(raw: str) -> tuple[URL, bool]:
    """Turn a provider's libpq-style URL into an asyncpg one, plus whether to use TLS.

    asyncpg rejects libpq options such as `sslmode` and `channel_binding`.
    """
    url = make_url(raw).set(drivername="postgresql+asyncpg")
    sslmode = url.query.get("sslmode", "disable")
    url = url.difference_update_query(["sslmode", "channel_binding"])
    return url, sslmode in {"require", "verify-ca", "verify-full"}


def create_engine(raw_url: str) -> AsyncEngine:
    url, use_tls = asyncpg_url(raw_url)
    # Poolers share server connections, so prepared statements cannot be cached or share names.
    connect_args: dict[str, Any] = {
        "statement_cache_size": 0,
        "prepared_statement_cache_size": 0,
        "prepared_statement_name_func": lambda: f"__asyncpg_{uuid4()}__",
    }
    if use_tls:
        connect_args["ssl"] = ssl.create_default_context()
    return create_async_engine(url, pool_pre_ping=True, connect_args=connect_args)


def create_session_factory(engine: AsyncEngine) -> SessionFactory:
    return async_sessionmaker(engine, expire_on_commit=False)
