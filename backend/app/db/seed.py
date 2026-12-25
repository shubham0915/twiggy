"""Load the dataset. Safe to re-run: rows are upserted by their original ids.

Usage: python -m app.db.seed
"""

import asyncio
import json
from pathlib import Path

from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db.models import Base, Dish, Restaurant
from app.db.session import create_engine, create_session_factory

BATCH_SIZE = 500


async def _upsert(session: AsyncSession, model: type[Base], rows: list[dict]) -> None:
    for start in range(0, len(rows), BATCH_SIZE):
        statement = insert(model).values(rows[start : start + BATCH_SIZE])
        changes = {key: statement.excluded[key] for key in rows[0] if key != "id"}
        await session.execute(statement.on_conflict_do_update(index_elements=["id"], set_=changes))


async def seed(session: AsyncSession, data_dir: Path) -> tuple[int, int]:
    restaurants = json.loads((data_dir / "restaurants.json").read_text())
    dishes = json.loads((data_dir / "dishes.json").read_text())
    await _upsert(session, Restaurant, restaurants)
    await _upsert(session, Dish, dishes)
    await session.commit()
    return len(restaurants), len(dishes)


async def main() -> None:
    settings = get_settings()
    engine = create_engine(settings.database_url.get_secret_value())
    try:
        async with create_session_factory(engine)() as session:
            restaurants, dishes = await seed(session, settings.data_dir)
        print(f"Seeded {restaurants} restaurants and {dishes} dishes")
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
