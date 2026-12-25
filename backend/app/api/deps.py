"""Shared FastAPI dependencies."""

from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.db.models import User
from app.services import auth_service
from app.simulator.hub import OrderHub

_bearer = HTTPBearer(auto_error=False)


async def get_session(request: Request) -> AsyncIterator[AsyncSession]:
    async with request.app.state.sessions() as session:
        yield session


def get_app_settings(request: Request) -> Settings:
    return request.app.state.settings


def get_hub(request: Request) -> OrderHub:
    return request.app.state.hub


def get_token(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> str:
    if credentials is None:
        raise HTTPException(401, "Not signed in", {"WWW-Authenticate": "Bearer"})
    return credentials.credentials


async def get_current_user(request: Request, token: Annotated[str, Depends(get_token)]) -> User:
    # A short session of its own, so a long live-tracking stream never holds a connection.
    async with request.app.state.sessions() as session:
        row = await auth_service.find_token(session, token)
        if row is None:
            raise HTTPException(401, "Invalid or expired token", {"WWW-Authenticate": "Bearer"})
        user = await auth_service.get_user(session, row.user_id)
    request.state.user_id = user.id  # lets the error handler audit refusals
    return user


SessionDep = Annotated[AsyncSession, Depends(get_session)]
SettingsDep = Annotated[Settings, Depends(get_app_settings)]
HubDep = Annotated[OrderHub, Depends(get_hub)]
TokenDep = Annotated[str, Depends(get_token)]
UserDep = Annotated[User, Depends(get_current_user)]
