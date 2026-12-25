from fastapi import APIRouter

from app.api.deps import SessionDep, SettingsDep, UserDep
from app.schemas.cart import AddItemRequest, CartResponse, SetQuantityRequest
from app.services import cart_service

router = APIRouter(prefix="/api/cart", tags=["cart"])


@router.get("")
async def view_cart(user: UserDep, session: SessionDep, settings: SettingsDep) -> CartResponse:
    return await cart_service.view_cart(session, user, settings.fees)


@router.delete("")
async def clear_cart(user: UserDep, session: SessionDep, settings: SettingsDep) -> CartResponse:
    return await cart_service.clear_cart(session, user, settings.fees)


@router.post("/items")
async def add_to_cart(
    body: AddItemRequest, user: UserDep, session: SessionDep, settings: SettingsDep
) -> CartResponse:
    return await cart_service.add_to_cart(session, user, settings.fees, **body.model_dump())


@router.patch("/items/{dish_id}")
async def set_quantity(
    dish_id: str,
    body: SetQuantityRequest,
    user: UserDep,
    session: SessionDep,
    settings: SettingsDep,
) -> CartResponse:
    return await cart_service.add_to_cart(
        session, user, settings.fees, dish_id=dish_id, quantity=body.quantity, mode="set"
    )


@router.delete("/items/{dish_id}")
async def remove_item(
    dish_id: str, user: UserDep, session: SessionDep, settings: SettingsDep
) -> CartResponse:
    return await cart_service.add_to_cart(
        session, user, settings.fees, dish_id=dish_id, quantity=0, mode="set"
    )
