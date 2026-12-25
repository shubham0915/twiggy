"""Run migrations with the app's own engine and models."""

import asyncio

from sqlalchemy import Connection

from alembic import context
from app.config import get_settings
from app.db.models import Base
from app.db.session import create_engine


def run(connection: Connection) -> None:
    context.configure(connection=connection, target_metadata=Base.metadata)
    with context.begin_transaction():
        context.run_migrations()


async def main() -> None:
    engine = create_engine(get_settings().database_url.get_secret_value())
    try:
        async with engine.connect() as connection:
            await connection.run_sync(run)
    finally:
        await engine.dispose()


if context.is_offline_mode():
    raise SystemExit("Offline migrations are not supported; set DATABASE_URL.")
asyncio.run(main())
