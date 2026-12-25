from typing import Annotated

from fastapi import APIRouter, Query

from app.api.deps import SessionDep, UserDep
from app.schemas.catalog import MenuFilters, MenuResponse, SearchFilters, SearchResponse
from app.services import catalog_service

router = APIRouter(prefix="/api/restaurants", tags=["catalog"])


@router.get("")
async def search_restaurants(
    filters: Annotated[SearchFilters, Query()], user: UserDep, session: SessionDep
) -> SearchResponse:
    return await catalog_service.search_restaurants(session, user, filters)


@router.get("/{restaurant_id}/menu")
async def get_menu(
    restaurant_id: str,
    filters: Annotated[MenuFilters, Query()],
    user: UserDep,
    session: SessionDep,
) -> MenuResponse:
    return await catalog_service.get_menu(session, user, restaurant_id, filters)
