from fastapi import APIRouter, HTTPException
from sqlalchemy import exists, select

from app.api.deps import SessionDep
from app.db.models import Dish

router = APIRouter(tags=["ops"])


@router.api_route("/health", methods=["GET", "HEAD"])  # uptime monitors often send HEAD
async def health() -> dict[str, str]:
    """The process is up."""
    return {"status": "ok"}


@router.get("/ready")
async def ready(session: SessionDep) -> dict[str, str]:
    """The database is reachable, migrated and seeded."""
    if not await session.scalar(select(exists().where(Dish.id == "D0001"))):
        raise HTTPException(503, "Catalogue is not seeded")
    return {"status": "ready"}
